"""Notification preferences, immediate email fallback, digests, unsubscribe."""

from __future__ import annotations


async def _me(client, tokens) -> dict:
    resp = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _prefs(client, tokens) -> dict:
    resp = await client.get(
        "/api/v1/notifications/preferences",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_preference_defaults_to_inapp(app_client):
    from tests.conftest import register_user

    tokens = await register_user(app_client, "pref1@example.com")
    assert await _prefs(app_client, tokens) == {"channels": {}, "digest_enabled": False}


async def test_put_preferences_roundtrip_and_validation(app_client):
    from tests.conftest import register_user

    tokens = await register_user(app_client, "pref2@example.com")
    resp = await app_client.put(
        "/api/v1/notifications/preferences",
        json={"channels": {"member_role_changed": "email"}, "digest_enabled": True},
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "channels": {"member_role_changed": "email"},
        "digest_enabled": True,
    }
    bad = await app_client.put(
        "/api/v1/notifications/preferences",
        json={"channels": {"member_role_changed": "carrier-pigeon"}},
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert bad.status_code == 422, bad.text


async def test_email_channel_sends_and_off_suppresses_row(app_client, monkeypatch):
    from sqlalchemy import func, select

    import src.email.factory as factory
    from src.db.session import SessionFactory
    from src.models.core import Notification
    from src.services.notifications import NotificationService
    from tests.conftest import register_user

    sent: list = []

    async def _send(msg):
        sent.append(msg)
        return True

    monkeypatch.setattr(factory, "send_email", _send)

    email_user = await register_user(app_client, "pref3@example.com")
    off_user = await register_user(app_client, "pref4@example.com")
    sent.clear()  # drop registration verification emails
    email_me = await _me(app_client, email_user)
    off_me = await _me(app_client, off_user)

    async with SessionFactory() as session:
        await NotificationService(session).upsert_channels(
            email_me["id"], {"member_role_changed": "email"}
        )
        await NotificationService(session).upsert_channels(
            off_me["id"], {"member_role_changed": "off"}
        )

    async with SessionFactory() as session:
        service = NotificationService(session)
        await service.deliver_requested(
            {
                "workspace_id": "00000000-0000-0000-0000-000000000000",
                "user_ids": [email_me["id"]],
                "type": "member_role_changed",
                "title": "Your role changed",
                "body": "editor to viewer",
                "metadata": {},
                "source_event_id": "evt-pref-email",
            }
        )
        await service.deliver_requested(
            {
                "workspace_id": "00000000-0000-0000-0000-000000000000",
                "user_ids": [off_me["id"]],
                "type": "member_role_changed",
                "title": "Your role changed",
                "body": "editor to viewer",
                "metadata": {},
                "source_event_id": "evt-pref-off",
            }
        )

    async with SessionFactory() as session:
        counts = (
            await session.execute(
                select(Notification.user_id, func.count())
                .where(Notification.type == "member_role_changed")
                .group_by(Notification.user_id)
            )
        ).all()
    by_user = dict(counts)
    assert by_user.get(email_me["id"]) == 1
    assert off_me["id"] not in by_user
    assert len(sent) == 1
    assert sent[0].to == "pref3@example.com"
    assert "unsubscribe?token=" in sent[0].text_body


async def test_inapp_channel_persists_row_without_email(app_client, monkeypatch):
    from sqlalchemy import func, select

    import src.email.factory as factory
    from src.db.session import SessionFactory
    from src.models.core import Notification
    from tests.conftest import register_user

    sent: list = []

    async def _send(msg):
        sent.append(msg)
        return True

    monkeypatch.setattr(factory, "send_email", _send)

    user = await register_user(app_client, "pref-inapp@example.com")
    sent.clear()  # drop registration verification emails
    me = await _me(app_client, user)

    from src.services.notifications import NotificationService

    async with SessionFactory() as session:
        await NotificationService(session).deliver_requested(
            {
                "workspace_id": "00000000-0000-0000-0000-000000000000",
                "user_ids": [me["id"]],
                "type": "member_joined",
                "title": "A joined",
                "body": "a",
                "metadata": {},
                "source_event_id": "evt-pref-inapp",
            }
        )

    async with SessionFactory() as session:
        count = (
            await session.execute(
                select(func.count())
                .select_from(Notification)
                .where(
                    Notification.user_id == me["id"],
                    Notification.type == "member_joined",
                )
            )
        ).scalar_one()
    assert count == 1
    assert sent == []


async def test_digest_skipped_when_disabled(app_client, monkeypatch):
    import src.email.factory as factory
    from src.db.session import SessionFactory
    from src.jobs.builtin import notifications_daily_digest
    from src.jobs.registry import JobContext
    from src.models.core import Notification
    from tests.conftest import register_user

    sent: list = []

    async def _send(msg):
        sent.append(msg)
        return True

    monkeypatch.setattr(factory, "send_email", _send)

    user = await register_user(app_client, "pref-nodigest@example.com")
    sent.clear()  # drop registration verification emails
    me = await _me(app_client, user)

    async with SessionFactory() as session:
        session.add(
            Notification(
                user_id=me["id"],
                workspace_id="0" * 32,
                type="member_joined",
                title="A joined",
                body="a",
                payload={},
            )
        )
        await session.commit()

    await notifications_daily_digest(
        JobContext(
            run_id="r" * 32, job_key="notifications.daily_digest", workspace_id=None, params={}
        )
    )
    assert sent == []


async def test_digest_sends_unread_summary_when_enabled(app_client, monkeypatch):
    import src.email.factory as factory
    from src.db.session import SessionFactory
    from src.jobs.builtin import notifications_daily_digest
    from src.jobs.registry import JobContext
    from src.models.core import Notification
    from src.services.notifications import NotificationService
    from tests.conftest import register_user

    sent: list = []

    async def _send(msg):
        sent.append(msg)
        return True

    monkeypatch.setattr(factory, "send_email", _send)

    on_user = await register_user(app_client, "pref5@example.com")
    off_user = await register_user(app_client, "pref6@example.com")
    sent.clear()  # drop registration verification emails
    on_me = await _me(app_client, on_user)
    off_me = await _me(app_client, off_user)

    async with SessionFactory() as session:
        svc = NotificationService(session)
        await svc.upsert_channels(on_me["id"], {"member_joined": "in-app"})
        await svc.set_digest(on_me["id"], True)
        session.add_all(
            [
                Notification(
                    user_id=on_me["id"],
                    workspace_id="0" * 32,
                    type="member_joined",
                    title="A joined",
                    body="a",
                    payload={},
                ),
                Notification(
                    user_id=on_me["id"],
                    workspace_id="0" * 32,
                    type="member_joined",
                    title="B joined",
                    body="b",
                    payload={},
                ),
                Notification(
                    user_id=on_me["id"],
                    workspace_id="0" * 32,
                    type="conversation_message",
                    title="chat",
                    body="hi",
                    payload={},
                ),
                Notification(
                    user_id=off_me["id"],
                    workspace_id="0" * 32,
                    type="member_joined",
                    title="C joined",
                    body="c",
                    payload={},
                ),
            ]
        )
        await session.commit()

    await notifications_daily_digest(
        JobContext(
            run_id="r" * 32, job_key="notifications.daily_digest", workspace_id=None, params={}
        )
    )
    assert len(sent) == 1
    assert sent[0].to == "pref5@example.com"
    assert "A joined" in sent[0].text_body and "B joined" in sent[0].text_body
    assert "chat" not in sent[0].text_body


async def test_unsubscribe_token_disables_email(app_client):
    from sqlalchemy import select

    from src.db.session import SessionFactory
    from src.models.core import NotificationPreference
    from src.services.notifications import NotificationService
    from tests.conftest import register_user

    user = await register_user(app_client, "pref7@example.com")
    me = await _me(app_client, user)
    other = await register_user(app_client, "pref8@example.com")
    other_me = await _me(app_client, other)

    async with SessionFactory() as session:
        svc = NotificationService(session)
        await svc.upsert_channels(me["id"], {"member_joined": "email"})
        await svc.upsert_channels(other_me["id"], {"member_joined": "email"})
        token = await svc.token_for(me["id"], "member_joined")

    resp = await app_client.get(
        f"/api/v1/notifications/unsubscribe?token={token}&type=member_joined"
    )
    assert resp.status_code == 200, resp.text
    assert await _prefs(app_client, user) == {
        "channels": {"member_joined": "in-app"},
        "digest_enabled": False,
    }
    # Other user's rows untouched.
    async with SessionFactory() as session:
        row = (
            await session.execute(
                select(NotificationPreference).where(
                    NotificationPreference.user_id == other_me["id"],
                    NotificationPreference.type == "member_joined",
                )
            )
        ).scalar_one()
        assert row.channel == "email"

    bad = await app_client.get("/api/v1/notifications/unsubscribe?token=nope&type=all")
    assert bad.status_code == 404, bad.text


async def test_failed_notification_email_is_audited(app_client, monkeypatch):
    from sqlalchemy import select

    import src.email.factory as factory
    from src.db.session import SessionFactory
    from src.models.core import Notification
    from src.services.notifications import NotificationService
    from tests.bus_doubles import RecordingBus
    from tests.conftest import register_user

    ok = True
    attempts: list = []

    async def _send(msg):
        attempts.append(msg)
        return ok

    monkeypatch.setattr(factory, "send_email", _send)

    user = await register_user(app_client, "pref-failed@example.com")
    me = await _me(app_client, user)
    attempts.clear()  # drop registration verification email

    async with SessionFactory() as session:
        await NotificationService(session).upsert_channels(me["id"], {"member_joined": "email"})

    bus = RecordingBus()

    async def notify():
        async with SessionFactory() as session:
            await NotificationService(session, bus).deliver_requested(
                {
                    "workspace_id": "00000000-0000-0000-0000-000000000000",
                    "user_ids": [me["id"]],
                    "type": "member_joined",
                    "title": "A joined",
                    "body": "a",
                    "metadata": {},
                    "source_event_id": "evt-pref-failed",
                }
            )

    async def _row_ids():
        async with SessionFactory() as session:
            return list(
                (
                    await session.execute(
                        select(Notification.id).where(
                            Notification.user_id == me["id"],
                            Notification.type == "member_joined",
                        )
                    )
                )
                .scalars()
                .all()
            )

    ok = False
    await notify()
    (failed_id,) = await _row_ids()
    assert bus.actions() == ["notification.email_failed"]

    ok = True
    await notify()

    # AC-8: redelivery with the same source_event_id reuses the row and does
    # not re-attempt the email (previously a second call inserted a second
    # row and sent). The in-app row is kept; only the failed send is audited.
    assert len(await _row_ids()) == 1
    assert len(attempts) == 1
    assert bus.actions() == ["notification.email_failed"]
    payload = bus.audit()[0][0]
    assert payload["resource_type"] == "notification"
    assert payload["resource_id"] == failed_id
    assert payload["workspace_id"] == "00000000-0000-0000-0000-000000000000"
    assert payload["details"] == {
        "user_id": me["id"],
        "type": "member_joined",
        "email": "pref-failed@example.com",
        "reason": "send_failed",
    }


async def test_notification_email_without_recipient_is_audited(app_client, caplog):
    import logging

    from src.db.session import SessionFactory
    from src.services.notifications import NotificationService
    from tests.bus_doubles import RecordingBus
    from tests.conftest import register_user

    await register_user(app_client, "pref-gone@example.com")
    ghost_id = "f" * 32
    bus = RecordingBus()

    async with SessionFactory() as session:
        await NotificationService(session).upsert_channels(ghost_id, {"member_joined": "email"})

    with caplog.at_level(logging.ERROR):
        async with SessionFactory() as session:
            await NotificationService(session, bus).deliver_requested(
                {
                    "workspace_id": "00000000-0000-0000-0000-000000000000",
                    "user_ids": [ghost_id],
                    "type": "member_joined",
                    "title": "A joined",
                    "body": "a",
                    "metadata": {},
                    "source_event_id": "evt-pref-ghost",
                }
            )

    assert bus.actions() == ["notification.email_failed"]
    assert bus.audit()[0][0]["details"] == {
        "user_id": ghost_id,
        "type": "member_joined",
        "email": None,
        "reason": "no_recipient",
    }
    assert any("no_recipient" in r.getMessage() for r in caplog.records)


async def test_notification_email_without_address_is_audited(app_client, caplog):
    import logging

    from src.db.session import SessionFactory
    from src.models.workspace import User
    from src.services.notifications import NotificationService
    from tests.bus_doubles import RecordingBus
    from tests.conftest import register_user

    tokens = await register_user(app_client, "pref-noaddress@example.com")
    me = await _me(app_client, tokens)

    async with SessionFactory() as session:
        user = await session.get(User, me["id"])
        user.email = ""  # address cleared after signup; the column is NOT NULL
        await session.commit()
        await NotificationService(session).upsert_channels(me["id"], {"member_joined": "email"})

    bus = RecordingBus()
    with caplog.at_level(logging.ERROR):
        async with SessionFactory() as session:
            await NotificationService(session, bus).deliver_requested(
                {
                    "workspace_id": "00000000-0000-0000-0000-000000000000",
                    "user_ids": [me["id"]],
                    "type": "member_joined",
                    "title": "A joined",
                    "body": "a",
                    "metadata": {},
                    "source_event_id": "evt-pref-noaddr",
                }
            )

    assert bus.actions() == ["notification.email_failed"]
    assert bus.audit()[0][0]["details"] == {
        "user_id": me["id"],
        "type": "member_joined",
        "email": "",
        "reason": "no_email",
    }
    assert any("no_email" in r.getMessage() for r in caplog.records)


# --- Notification type registry (#2013, AC-1..AC-8) -------------------------

_EXPECTED_TYPES = [
    ("workspace_invitation", "Workspace invitations"),
    ("member_joined", "New members"),
    ("member_role_changed", "Role changes"),
    ("member_removed", "Removed members"),
    ("conversation_message", "Conversation message"),
]


def test_notification_type_registry_exact_five_at_startup():
    from src.services.notifications import NOTIFICATION_TYPES

    assert list(NOTIFICATION_TYPES.items()) == _EXPECTED_TYPES
    assert "*" not in NOTIFICATION_TYPES


def test_register_notification_type_idempotent_and_conflict(notification_types_snapshot):
    from src.services.notifications import NOTIFICATION_TYPES, register_notification_type

    assert register_notification_type("zz_throwaway_2013", "Throwaway") == "zz_throwaway_2013"
    assert register_notification_type("zz_throwaway_2013", "Throwaway") == "zz_throwaway_2013"
    assert list(NOTIFICATION_TYPES).count("zz_throwaway_2013") == 1
    assert list(NOTIFICATION_TYPES)[-1] == "zz_throwaway_2013"
    before = list(NOTIFICATION_TYPES.items())
    assert register_notification_type("member_joined", "New members") == "member_joined"
    assert list(NOTIFICATION_TYPES.items()) == before
    try:
        register_notification_type("member_joined", "Different label")
        raise AssertionError("conflicting registration must raise")
    except ValueError as exc:
        assert str(exc) == "notification type member_joined already registered"
    assert NOTIFICATION_TYPES["member_joined"] == "New members"
    assert list(NOTIFICATION_TYPES.items()) == before[:-1] + [before[-1]]


async def test_put_preferences_rejects_unknown_type_and_sentinel(app_client):
    from tests.conftest import register_user

    tokens = await register_user(app_client, "pref-unknown-type@example.com")
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    for bad_type in ("zz_nope_2013", "*"):
        resp = await app_client.put(
            "/api/v1/notifications/preferences",
            json={"channels": {bad_type: "email"}},
            headers=headers,
        )
        assert resp.status_code == 422, resp.text
        assert resp.json()["code"] == "notification_preference_invalid"
        assert resp.json()["detail"] == f"unknown type {bad_type!r}"


async def test_list_notification_types_session_and_no_auth(app_client):
    from tests.conftest import register_user

    tokens = await register_user(app_client, "pref-types@example.com")
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    resp = await app_client.get("/api/v1/notifications/types", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.headers["x-total-count"] == "5"
    entries = resp.json()
    assert entries == [{"key": key, "label": label} for key, label in _EXPECTED_TYPES]
    assert all(set(entry) == {"key", "label"} for entry in entries)
    paged = await app_client.get("/api/v1/notifications/types?limit=1", headers=headers)
    assert paged.status_code == 200, paged.text
    assert paged.json() == entries
    unauth = await app_client.get("/api/v1/notifications/types")
    assert unauth.status_code == 401, unauth.text
    assert unauth.json()["code"] == "credentials_missing"


async def test_list_notification_types_api_key_matrix(app_client):
    from tests.conftest import create_workspace, register_user, ws_headers

    owner = await register_user(app_client, "pref-types-key@example.com")
    ws = await create_workspace(app_client, owner)
    other = await create_workspace(app_client, owner, name="Other Corp")

    async def _mint(name: str, permissions: list[str]) -> dict:
        resp = await app_client.post(
            "/api/v1/api-keys",
            json={"name": name, "permissions": permissions},
            headers=ws_headers(owner, ws["id"]),
        )
        assert resp.status_code in (200, 201), resp.text
        return {"Authorization": f"Bearer {resp.json()['key']}"}

    read_key = await _mint("types-read", ["notification:read"])
    ok = await app_client.get(
        "/api/v1/notifications/types", headers={**read_key, "X-Workspace-ID": ws["id"]}
    )
    assert ok.status_code == 200, ok.text
    assert ok.headers["x-total-count"] == "5"
    assert ok.json() == [{"key": key, "label": label} for key, label in _EXPECTED_TYPES]

    no_header = await app_client.get("/api/v1/notifications/types", headers=read_key)
    assert no_header.status_code == 400, no_header.text
    assert no_header.json()["code"] == "workspace_header_required"

    foreign = await app_client.get(
        "/api/v1/notifications/types", headers={**read_key, "X-Workspace-ID": other["id"]}
    )
    assert foreign.status_code == 403, foreign.text
    assert foreign.json()["code"] == "api_key_wrong_workspace"

    member_key = await _mint("types-member", ["member:read"])
    denied = await app_client.get(
        "/api/v1/notifications/types", headers={**member_key, "X-Workspace-ID": ws["id"]}
    )
    assert denied.status_code == 403, denied.text
    assert denied.json()["code"] == "permission_missing"


async def test_live_registered_type_is_listed_and_writable(app_client, notification_types_snapshot):
    from src.services.notifications import NOTIFICATION_TYPES, register_notification_type
    from tests.conftest import register_user

    tokens = await register_user(app_client, "pref-live-type@example.com")
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert register_notification_type("zz_throwaway_2013", "Throwaway 2013") == "zz_throwaway_2013"
    resp = await app_client.get("/api/v1/notifications/types", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.headers["x-total-count"] == "6"
    assert resp.json()[-1] == {"key": "zz_throwaway_2013", "label": "Throwaway 2013"}
    put = await app_client.put(
        "/api/v1/notifications/preferences",
        json={"channels": {"zz_throwaway_2013": "email"}},
        headers=headers,
    )
    assert put.status_code == 200, put.text
    assert (await _prefs(app_client, tokens))["channels"]["zz_throwaway_2013"] == "email"
    try:
        register_notification_type("zz_throwaway_2013", "Other label")
        raise AssertionError("conflicting registration must raise")
    except ValueError as exc:
        assert str(exc) == "notification type zz_throwaway_2013 already registered"
    assert NOTIFICATION_TYPES["zz_throwaway_2013"] == "Throwaway 2013"


def test_notification_type_registry_restored_after_mutation_tests():
    from src.services.notifications import NOTIFICATION_TYPES

    assert list(NOTIFICATION_TYPES.items()) == _EXPECTED_TYPES
    assert "zz_throwaway_2013" not in NOTIFICATION_TYPES


def test_notification_type_registration_at_import_in_fresh_interpreter():
    import ast
    import subprocess
    import sys
    from pathlib import Path

    api_dir = Path(__file__).resolve().parents[1]
    code = (
        "from src.services.notifications import NOTIFICATION_TYPES, register_notification_type\n"
        "register_notification_type('zz_future_service_2013', 'Future service')\n"
        "print(list(NOTIFICATION_TYPES))\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=api_dir, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert ast.literal_eval(done.stdout.strip()) == [key for key, _ in _EXPECTED_TYPES] + [
        "zz_future_service_2013"
    ]
