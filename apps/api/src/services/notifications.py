from __future__ import annotations

import asyncio
import logging
import weakref
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, TypedDict

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.events.bus import SOURCE_EVENT_KEY, EventBus
from src.events.publisher import publish_audit
from src.events.subjects import Subjects
from src.models.core import Notification, NotificationPreference
from src.services.serializers import notification_to_dict

logger = logging.getLogger(__name__)


DIGEST_TYPE = "*"
DIGEST_EXCLUDED_TYPES = ("conversation_message",)
NO_IMMEDIATE_EMAIL_TYPES: frozenset[str] = frozenset({"conversation_message"})
# Digest emails sent at once. One at a time, a few hundred slow sends outlast
# the job's timeout.
DIGEST_BATCH = 5
CHANNELS = ("in-app", "email", "off")
DEFAULT_CHANNEL = "in-app"
# Preferences may only be written for a registered type, so nobody can fill a
# member's table with rows nothing ever reads. The registry is live: listing
# and preference validation consult it at call time, so a type registered
# later in the process becomes listed and writable with no other change.
NOTIFICATION_TYPES: dict[str, str] = {}


def register_notification_type(key: str, label: str) -> str:
    existing = NOTIFICATION_TYPES.get(key)
    if existing is not None:
        if existing != label:
            raise ValueError(f"notification type {key} already registered")
        return key
    NOTIFICATION_TYPES[key] = label
    return key


register_notification_type("workspace_invitation", "Workspace invitations")
register_notification_type("member_joined", "New members")
register_notification_type("member_role_changed", "Role changes")
register_notification_type("member_removed", "Removed members")
register_notification_type("conversation_message", "Conversation message")


def unsubscribe_url_for(token: str, type: str, frontend_url: str) -> str:
    base = (frontend_url or "").rstrip("/")
    return f"{base}/api/v1/notifications/unsubscribe?token={token}&type={type}"


def preferences_response(prefs) -> dict:
    """Wire shape for `GET|PUT /preferences` and its target-scoped twin, so both
    routes answer identically. It lives here because it needs `DIGEST_TYPE`, and
    `services.serializers` already imports this module."""
    return {
        "channels": {p.type: p.channel for p in prefs if p.type != DIGEST_TYPE},
        "digest_enabled": next((p.digest_enabled for p in prefs if p.type == DIGEST_TYPE), False),
    }


class NotificationSpec(TypedDict):
    """Input for a notification to persist via `create_many`."""

    user_id: str
    workspace_id: str
    type: str
    title: str
    body: str | None
    metadata: dict[str, Any] | None


# Striped in-process locks for concurrent duplicate delivery (single-process
# scope): same idempotency key always maps to the same stripe, held across
# existence-check -> create -> email send per recipient. Stripes are keyed by
# running loop (an asyncio.Lock binds to the loop of its first contended use,
# so a second loop in the same process must not reuse another loop's locks);
# the weak keys let a finished loop's stripes be collected.
_DELIVERY_STRIPES: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, list[asyncio.Lock]] = (
    weakref.WeakKeyDictionary()
)


def _stripe_for(key: tuple[str, str, str, str]) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    stripes = _DELIVERY_STRIPES.get(loop)
    if stripes is None:
        stripes = [asyncio.Lock() for _ in range(128)]
        _DELIVERY_STRIPES[loop] = stripes
    return stripes[hash(key) % len(stripes)]


class NotificationService:
    def __init__(self, session: AsyncSession, bus: EventBus | None = None) -> None:
        self._session = session
        self._bus = bus

    async def create(
        self,
        *,
        user_id: str,
        workspace_id: str,
        type: str,
        title: str,
        body: str | None = None,
        metadata: dict | None = None,
        correlation_id: str | None = None,
        source_event_id: str | None = None,
    ) -> Notification:
        """Persist one notification and fan it out.

        `source_event_id` makes the insert idempotent: the bus is at-least-once,
        so a redelivered event returns the notification the first delivery
        created instead of a second row for the same recipient. The key is
        reserved — `metadata[source_event_id]` is overwritten when it is set.
        """
        if not workspace_id:
            raise ValueError("notifications require a workspace_id")
        spec: NotificationSpec = {
            "user_id": user_id,
            "workspace_id": workspace_id,
            "type": type,
            "title": title,
            "body": body,
            "metadata": metadata,
        }
        if source_event_id and (
            existing := await self._find_by_source_event([spec], source_event_id)
        ):
            return existing[0]
        n = Notification(
            user_id=user_id,
            workspace_id=workspace_id,
            type=type,
            title=title,
            body=body,
            payload=self._payload(metadata, source_event_id),
        )
        self._session.add(n)
        await self._session.commit()
        if self._bus is not None:
            # Transient: realtime fan-out to live sessions. No durable
            # consumer exists and nothing needs these replayed, so the NATS
            # backend publishes over core NATS (no JetStream persistence).
            await self._bus.publish(
                Subjects.NOTIFICATIONS_CREATED,
                notification_to_dict(n),
                correlation_id=correlation_id,
                transient=True,
            )
        return n

    async def create_many(
        self,
        specs: Sequence[NotificationSpec],
        *,
        correlation_id: str | None = None,
        source_event_id: str | None = None,
    ) -> list[Notification]:
        """Persist many notifications in a single transaction and fan them out.

        All rows share one commit; the realtime publishes are issued
        concurrently after it, so callers never pay per-notification
        round-trips.
        `source_event_id` drops the recipients this event already notified
        (see `create`).

        Returns the rows it created, so the count is below `len(specs)`
        whenever a recipient was already notified; the drop is logged here
        rather than reported through the return value, the way
        `AuditService.record` reports a suppressed audit entry.
        """
        pending = list(specs)
        for spec in pending:
            if not spec["workspace_id"]:
                raise ValueError("notifications require a workspace_id")
        if source_event_id:
            already = {
                (n.user_id, n.workspace_id, n.type)
                for n in await self._find_by_source_event(pending, source_event_id)
            }
            pending = [
                s for s in pending if (s["user_id"], s["workspace_id"], s["type"]) not in already
            ]
            if len(pending) != len(specs):
                logger.info(
                    "notification fan-out for source event %s dropped %d of %d "
                    "already-notified recipients (correlation %s)",
                    source_event_id,
                    len(specs) - len(pending),
                    len(specs),
                    correlation_id or "-",
                )
        rows: list[Notification] = []
        for spec in pending:
            rows.append(
                Notification(
                    user_id=spec["user_id"],
                    workspace_id=spec["workspace_id"],
                    type=spec["type"],
                    title=spec["title"],
                    body=spec.get("body"),
                    payload=self._payload(spec.get("metadata"), source_event_id),
                )
            )
        if not rows:
            return []
        self._session.add_all(rows)
        await self._session.commit()
        if self._bus is not None:
            # Transient: realtime fan-out to live sessions (see `create`).
            await asyncio.gather(
                *(
                    self._bus.publish(
                        Subjects.NOTIFICATIONS_CREATED,
                        notification_to_dict(n),
                        correlation_id=correlation_id,
                        transient=True,
                    )
                    for n in rows
                )
            )
        return rows

    async def _audit_email_failure(
        self,
        notification,
        *,
        correlation_id: str | None,
        source_event_id: str | None,
        user_id: str,
        n_type: str,
        email: str | None,
        reason: str,
    ) -> None:
        logger.error(
            "notification email failed for %s (notification %s, reason=%s)",
            email or f"user {user_id}",
            notification.id,
            reason,
        )
        await publish_audit(
            self._bus,
            correlation_id=correlation_id,
            source_event_id=source_event_id,
            workspace_id=notification.workspace_id,
            resource_type="notification",
            resource_id=notification.id,
            action="notification.email_failed",
            details={"user_id": user_id, "type": n_type, "email": email, "reason": reason},
        )

    async def deliver_requested(self, payload: dict, *, correlation_id: str | None = None) -> None:
        """Deliver one `notifications.requested` payload, per recipient.

        Workspace comes from the top-level field. Idempotency is keyed by
        (source_event_id, user, workspace, type) via the stored payload key;
        a stripe lock per key serialises concurrent duplicates within this
        process across check -> create -> email.
        """
        workspace_id = payload.get("workspace_id")
        n_type = payload.get("type")
        title = payload.get("title")
        source_event_id = payload.get("source_event_id")
        raw_ids = payload.get("user_ids")
        if not workspace_id or not n_type or not title or not source_event_id:
            logger.warning(
                "notifications.requested missing required fields (correlation %s)",
                correlation_id or "-",
            )
            return
        if not isinstance(raw_ids, list) or not raw_ids:
            return
        user_ids = list(
            dict.fromkeys(uid for uid in raw_ids if isinstance(uid, str) and uid.strip())
        )
        if not user_ids:
            return
        body = payload.get("body")
        metadata = payload.get("metadata")
        for user_id in user_ids:
            stripe = _stripe_for((source_event_id, user_id, workspace_id, n_type))
            try:
                async with stripe:
                    await self._deliver_one(
                        user_id=user_id,
                        workspace_id=workspace_id,
                        n_type=n_type,
                        title=title,
                        body=body,
                        metadata=metadata,
                        source_event_id=source_event_id,
                        correlation_id=correlation_id,
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                # A flush/commit failure poisons the shared session; roll back
                # only this recipient's uncommitted work before continuing.
                try:
                    await self._session.rollback()
                except Exception:
                    logger.exception("rollback failed after delivery failure for %s", user_id)
                logger.exception(
                    "notifications.requested delivery failed for user %s (correlation %s)",
                    user_id,
                    correlation_id or "-",
                )

    async def _deliver_one(
        self,
        *,
        user_id: str,
        workspace_id: str,
        n_type: str,
        title: str,
        body,
        metadata,
        source_event_id: str,
        correlation_id: str | None,
    ) -> None:
        from src.models.workspace import User

        channel = await self.resolve_channel(user_id, n_type)
        if channel == "off":
            return
        spec: NotificationSpec = {
            "user_id": user_id,
            "workspace_id": workspace_id,
            "type": n_type,
            "title": title,
            "body": body,
            "metadata": metadata,
        }
        existing = await self._find_by_source_event([spec], source_event_id)
        if existing:
            # Already delivered: no second row/fan-out/email. Only the
            # no_recipient/no_email audit may repeat (audit store dedupes).
            if channel == "email" and n_type not in NO_IMMEDIATE_EMAIL_TYPES:
                recipient = await self._session.get(User, user_id)
                if recipient is None or not recipient.email:
                    await self._audit_email_failure(
                        existing[0],
                        correlation_id=correlation_id,
                        source_event_id=source_event_id,
                        user_id=user_id,
                        n_type=n_type,
                        email=recipient.email if recipient else None,
                        reason="no_recipient" if recipient is None else "no_email",
                    )
            return
        notification = await self.create(
            user_id=user_id,
            workspace_id=workspace_id,
            type=n_type,
            title=title,
            body=body,
            metadata=metadata,
            correlation_id=correlation_id,
            source_event_id=source_event_id,
        )
        if channel != "email" or n_type in NO_IMMEDIATE_EMAIL_TYPES:
            return
        from src.email.factory import send_email
        from src.email.templates import notification_email
        from src.settings import settings

        recipient = await self._session.get(User, user_id)
        if recipient is None or not recipient.email:
            await self._audit_email_failure(
                notification,
                correlation_id=correlation_id,
                source_event_id=source_event_id,
                user_id=user_id,
                n_type=n_type,
                email=recipient.email if recipient else None,
                reason="no_recipient" if recipient is None else "no_email",
            )
            return
        token = await self.token_for(user_id, n_type)
        try:
            sent = await send_email(
                notification_email(
                    recipient.email,
                    title=notification.title,
                    body=notification.body,
                    workspace_name=(notification.payload or {}).get("workspace_name", ""),
                    unsubscribe_url=unsubscribe_url_for(token or "", n_type, settings.frontend_url),
                )
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            sent = False
        if sent:
            return
        await self._audit_email_failure(
            notification,
            correlation_id=correlation_id,
            source_event_id=source_event_id,
            user_id=user_id,
            n_type=n_type,
            email=recipient.email,
            reason="send_failed",
        )

    async def send_daily_digests(self) -> int:
        """Aggregate digest email per opted-in user; returns successful sends.

        Scheduled-job entry point (called directly with the job session; it
        publishes no `notifications.requested` request and creates no
        notification row — see D-13). Recipient/item selection, exclusion,
        limit, content and counting mirror the pre-migration job handler.
        """
        from src.email.base import EmailMessage
        from src.email.factory import send_email
        from src.email.templates import digest_email
        from src.models.workspace import User
        from src.settings import settings

        async def send(batch: list[EmailMessage]) -> int:
            return sum(await asyncio.gather(*(send_email(message) for message in batch)))

        sent = 0
        batch: list[EmailMessage] = []
        # Random order, so a run that does time out skips different users each
        # day instead of always the same ones.
        opted = (
            (
                await self._session.execute(
                    select(NotificationPreference.user_id)
                    .where(
                        NotificationPreference.type == DIGEST_TYPE,
                        NotificationPreference.digest_enabled.is_(True),
                    )
                    .order_by(func.random())
                )
            )
            .scalars()
            .all()
        )
        for user_id in opted:
            user = await self._session.get(User, user_id)
            if user is None or not user.is_active or not user.email:
                continue
            unread = (
                (
                    await self._session.execute(
                        select(Notification)
                        .where(
                            Notification.user_id == user_id,
                            Notification.acknowledged_at.is_(None),
                            Notification.type.not_in(DIGEST_EXCLUDED_TYPES),
                        )
                        .order_by(Notification.created_at.desc())
                        .limit(50)
                    )
                )
                .scalars()
                .all()
            )
            if not unread:
                continue
            items = [{"title": n.title, "body": n.body} for n in unread]
            token = await self.token_for(user_id, DIGEST_TYPE)
            unsub = unsubscribe_url_for(token or "", "all", settings.frontend_url)
            batch.append(digest_email(user.email, items=items, unsubscribe_url=unsub))
            if len(batch) == DIGEST_BATCH:
                sent += await send(batch)
                batch = []
        return sent + await send(batch)

    async def list_for_user(
        self,
        user_id: str,
        *,
        workspace_id: str,
        acknowledged: bool | None = None,
    ) -> list[Notification]:
        """Notifications for one user in one workspace, newest first.

        `workspace_id` is required so the scope cannot be widened by
        omitting it, the same way `ApiKeyService` re-applies its owner
        predicate instead of trusting the caller.
        """
        stmt = select(Notification).where(
            Notification.user_id == user_id,
            Notification.workspace_id == workspace_id,
        )
        if acknowledged is not None:
            if acknowledged:
                stmt = stmt.where(Notification.acknowledged_at.is_not(None))
            else:
                stmt = stmt.where(Notification.acknowledged_at.is_(None))
        stmt = stmt.order_by(Notification.created_at.desc())
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def acknowledge(
        self,
        user_id: str,
        notification_id: str,
        *,
        workspace_id: str | None = None,
        ip_address: str | None = None,
    ) -> Notification | None:
        n = await self._get_for_user(user_id, notification_id, workspace_id)
        if n is None:
            return None
        n.acknowledged_at = datetime.now(UTC)
        await self._session.commit()
        await publish_audit(
            self._bus,
            workspace_id=n.workspace_id,
            resource_type="notification",
            resource_id=n.id,
            action="notification.acknowledged",
            actor_user_id=user_id,
            ip_address=ip_address,
        )
        return n

    async def unacknowledge(
        self,
        user_id: str,
        notification_id: str,
        *,
        workspace_id: str | None = None,
        ip_address: str | None = None,
    ) -> Notification | None:
        n = await self._get_for_user(user_id, notification_id, workspace_id)
        if n is None:
            return None
        n.acknowledged_at = None
        await self._session.commit()
        await publish_audit(
            self._bus,
            workspace_id=n.workspace_id,
            resource_type="notification",
            resource_id=n.id,
            action="notification.unacknowledged",
            actor_user_id=user_id,
            ip_address=ip_address,
        )
        return n

    async def acknowledge_all(
        self,
        user_id: str,
        *,
        workspace_id: str,
        ip_address: str | None = None,
    ) -> int:
        """Acknowledge all unread notifications in one UPDATE, excluding
        conversation_message pointers (surfaced via conversation unread counts).
        Returns the number acknowledged."""
        result = await self._session.execute(
            update(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.workspace_id == workspace_id,
                Notification.acknowledged_at.is_(None),
                Notification.type != "conversation_message",
            )
            .values(acknowledged_at=datetime.now(UTC))
        )
        count = int(result.rowcount or 0)
        if count:
            await self._session.commit()
            await publish_audit(
                self._bus,
                workspace_id=workspace_id,
                resource_type="notification",
                resource_id="all",
                action="notifications.acknowledged",
                actor_user_id=user_id,
                details={"count": count},
                ip_address=ip_address,
            )
        return count

    async def acknowledge_for_conversation(
        self,
        user_id: str,
        workspace_id: str,
        conversation_id: str,
    ) -> int:
        """Acknowledge all unread conversation_message notifications for a
        conversation in one UPDATE, with a single aggregated audit event."""
        stmt = select(Notification.id, Notification.payload).where(
            Notification.user_id == user_id,
            Notification.workspace_id == workspace_id,
            Notification.type == "conversation_message",
            Notification.acknowledged_at.is_(None),
        )
        result = await self._session.execute(stmt)
        ids = [
            notification_id
            for notification_id, payload in result.all()
            if (payload or {}).get("conversation_id") == conversation_id
        ]
        if not ids:
            return 0
        await self._session.execute(
            update(Notification)
            .where(Notification.id.in_(ids))
            .values(acknowledged_at=datetime.now(UTC))
        )
        await self._session.commit()
        await publish_audit(
            self._bus,
            workspace_id=workspace_id,
            resource_type="conversation",
            resource_id=conversation_id,
            action="notifications.acknowledged",
            actor_user_id=user_id,
            details={"count": len(ids)},
        )
        return len(ids)

    async def get_preferences(self, user_id: str) -> list[NotificationPreference]:
        result = await self._session.execute(
            select(NotificationPreference).where(NotificationPreference.user_id == user_id)
        )
        return list(result.scalars().all())

    async def resolve_channel(self, user_id: str, type: str) -> str:
        """Channel for (user, type); missing row means `in-app`."""
        result = await self._session.execute(
            select(NotificationPreference.channel).where(
                NotificationPreference.user_id == user_id,
                NotificationPreference.type == type,
            )
        )
        return result.scalar_one_or_none() or DEFAULT_CHANNEL

    async def upsert_channels(
        self, user_id: str, channels: dict[str, str]
    ) -> list[NotificationPreference]:
        """Bulk upsert of per-type channels; generates tokens on email opt-in.
        Raises ValueError on an unknown type or channel."""
        rows: list[NotificationPreference] = []
        for type, channel in channels.items():
            if type not in NOTIFICATION_TYPES:
                raise ValueError(f"unknown type {type!r}")
            if channel not in CHANNELS:
                raise ValueError(f"invalid channel {channel!r}")
            result = await self._session.execute(
                select(NotificationPreference).where(
                    NotificationPreference.user_id == user_id,
                    NotificationPreference.type == type,
                )
            )
            pref = result.scalar_one_or_none()
            if pref is None:
                pref = NotificationPreference(user_id=user_id, type=type, channel=channel)
                self._session.add(pref)
            else:
                pref.channel = channel
            if channel == "email":
                pref.ensure_token()
            rows.append(pref)
        await self._session.commit()
        return rows

    async def set_digest(self, user_id: str, enabled: bool) -> NotificationPreference:
        """Get-or-create the sentinel digest row and flip its flag."""
        result = await self._session.execute(
            select(NotificationPreference).where(
                NotificationPreference.user_id == user_id,
                NotificationPreference.type == DIGEST_TYPE,
            )
        )
        pref = result.scalar_one_or_none()
        if pref is None:
            pref = NotificationPreference(user_id=user_id, type=DIGEST_TYPE)
            self._session.add(pref)
        pref.digest_enabled = enabled
        await self._session.commit()
        return pref

    async def digest_enabled(self, user_id: str) -> bool:
        result = await self._session.execute(
            select(NotificationPreference.digest_enabled).where(
                NotificationPreference.user_id == user_id,
                NotificationPreference.type == DIGEST_TYPE,
            )
        )
        return bool(result.scalar_one_or_none())

    async def token_for(self, user_id: str, type: str) -> str | None:
        """Unsubscribe token for (user, type), generating it lazily."""
        result = await self._session.execute(
            select(NotificationPreference).where(
                NotificationPreference.user_id == user_id,
                NotificationPreference.type == type,
            )
        )
        pref = result.scalar_one_or_none()
        if pref is None:
            pref = NotificationPreference(user_id=user_id, type=type)
            self._session.add(pref)
        token = pref.ensure_token()
        await self._session.commit()
        return token

    async def unsubscribe(self, token: str, type: str) -> bool:  # noqa: A002 (shadows builtin, matches domain)
        """Flip email rows for the token owner to `in-app` (no auth).

        Any valid per-row token of a user authorizes that user's rows: the
        token proves ownership of the recipient mailbox. `all` flips every
        email row and clears the digest flag; otherwise only that type.
        Returns False when the token matches nothing (caller → 404).
        """
        result = await self._session.execute(
            select(NotificationPreference).where(NotificationPreference.unsubscribe_token == token)
        )
        anchor = result.scalars().first()
        if anchor is None:
            return False
        owner = anchor.user_id
        stmt = (
            select(NotificationPreference)
            .where(NotificationPreference.user_id == owner)
            .where(
                NotificationPreference.channel == "email"
                if type == "all"
                else (NotificationPreference.type == type)
            )
        )
        rows = list((await self._session.execute(stmt)).scalars().all())
        for pref in rows:
            pref.channel = DEFAULT_CHANNEL
        if type == "all":
            digest = (
                await self._session.execute(
                    select(NotificationPreference).where(
                        NotificationPreference.user_id == owner,
                        NotificationPreference.type == DIGEST_TYPE,
                    )
                )
            ).scalar_one_or_none()
            if digest is not None:
                digest.digest_enabled = False
        await self._session.commit()
        return True

    async def unread_count(self, user_id: str, *, workspace_id: str) -> int:
        """Count unread notifications, excluding conversation_message pointers
        (they are surfaced through the conversation unread counts instead)."""
        stmt = (
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.workspace_id == workspace_id,
                Notification.acknowledged_at.is_(None),
                Notification.type != "conversation_message",
            )
        )
        result = await self._session.execute(stmt)
        return int(result.scalar_one())

    async def _get_for_user(
        self,
        user_id: str,
        notification_id: str,
        workspace_id: str | None = None,
    ) -> Notification | None:
        stmt = select(Notification).where(
            Notification.id == notification_id, Notification.user_id == user_id
        )
        if workspace_id is not None:
            stmt = stmt.where(Notification.workspace_id == workspace_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    def _payload(metadata: dict | None, source_event_id: str | None) -> dict:
        payload = dict(metadata or {})
        if source_event_id:
            payload[SOURCE_EVENT_KEY] = source_event_id
        return payload

    async def _find_by_source_event(
        self, specs: Sequence[NotificationSpec], source_event_id: str
    ) -> list[Notification]:
        """Rows this source event already created for the given (user, workspace, type)."""
        keys = {(s["user_id"], s["workspace_id"], s["type"]) for s in specs}
        if not keys:
            return []
        user_ids, workspace_ids, types = zip(*keys, strict=True)
        # One predicate, then match the exact triples in Python: an OR of
        # per-spec ANDs grows with the recipient count and hits SQLite's
        # expression depth limit on a large conversation fan-out.
        result = await self._session.execute(
            select(Notification).where(
                Notification.payload[SOURCE_EVENT_KEY].as_string() == source_event_id,
                Notification.user_id.in_(user_ids),
                Notification.workspace_id.in_(workspace_ids),
                Notification.type.in_(types),
            )
        )
        return [n for n in result.scalars() if (n.user_id, n.workspace_id, n.type) in keys]
