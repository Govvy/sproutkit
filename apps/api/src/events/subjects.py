from enum import StrEnum


class EventBusDriver(StrEnum):
    INPROCESS = "inprocess"
    NATS = "nats"


OWNERSHIP_TRANSFER_REASON = "ownership_transfer"


class Subjects:
    """NATS-style subject namespaces for domain events.

    Contract:
    - Durable subjects (default) are persisted to the JetStream stream and
      each handler registered on one is processed by exactly one replica via
      a load-balanced durable consumer. Every durable subject MUST have at
      least one durable workflow subscribed, otherwise messages accumulate in
      the stream until they expire.
    - Transient subjects are published over core NATS only (no persistence).
      They exist for realtime fan-out (every replica receives the event) or
      for events that nothing consumes yet. Durable subscriptions on a
      transient subject are rejected by the NATS bus.
    """

    NOTIFICATIONS = "notifications"
    NOTIFICATIONS_CREATED = "notifications.created"
    NOTIFICATIONS_REQUESTED = "notifications.requested"

    CONVERSATIONS = "conversations"
    CONVERSATION_MESSAGE_CREATED = "conversations.message.created"
    CONVERSATION_MESSAGE_LIVE = "conversations.message.live"
    CONVERSATION_RENAMED = "conversations.renamed"

    WORKSPACES = "workspaces"
    WORKSPACE_CREATED = "workspaces.created"
    WORKSPACE_INVITATION_CREATED = "workspaces.invitation.created"
    WORKSPACE_MEMBER_INVITED = "workspaces.member.invited"
    WORKSPACE_MEMBER_JOINED = "workspaces.member.joined"
    WORKSPACE_MEMBER_ROLE_CHANGED = "workspaces.member.role_changed"
    WORKSPACE_MEMBER_REMOVED = "workspaces.member.removed"

    APIKEYS = "apikeys"
    APIKEY_CREATED = "apikeys.created"
    APIKEY_REVOKED = "apikeys.revoked"
    APIKEY_UPDATED = "apikeys.updated"

    AUDIT = "audit"
    AUDIT_ENTRY_CREATED = "audit.entry.created"

    JOBS = "jobs"
    JOBS_EXECUTE = "jobs.execute"


# Subjects published over core NATS (realtime fan-out / publish-only).
# TODO(events): when a durable consumer is added for one of these, move the
# subject into the durable set and switch its publisher to transient=False.
TRANSIENT_SUBJECTS: set[str] = {
    Subjects.NOTIFICATIONS_CREATED,
    Subjects.CONVERSATION_MESSAGE_LIVE,
    Subjects.CONVERSATION_RENAMED,
}


ALL = [
    Subjects.NOTIFICATIONS_REQUESTED,
    Subjects.NOTIFICATIONS_CREATED,
    Subjects.CONVERSATION_MESSAGE_CREATED,
    Subjects.CONVERSATION_MESSAGE_LIVE,
    Subjects.CONVERSATION_RENAMED,
    Subjects.WORKSPACE_CREATED,
    Subjects.WORKSPACE_INVITATION_CREATED,
    Subjects.WORKSPACE_MEMBER_INVITED,
    Subjects.WORKSPACE_MEMBER_JOINED,
    Subjects.WORKSPACE_MEMBER_ROLE_CHANGED,
    Subjects.WORKSPACE_MEMBER_REMOVED,
    Subjects.APIKEY_CREATED,
    Subjects.APIKEY_REVOKED,
    Subjects.APIKEY_UPDATED,
    Subjects.AUDIT_ENTRY_CREATED,
    Subjects.JOBS_EXECUTE,
]
