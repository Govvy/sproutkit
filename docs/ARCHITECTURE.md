# SproutKit — Architecture

## 1. Purpose

SproutKit is a production-oriented multi-tenant starter: a FastAPI + SQLAlchemy
backend and a Refine.dev (React) frontend, covering the cross-cutting concerns
every SaaS product needs — auth, workspaces, RBAC, invitations, API keys,
notifications, an event bus, scheduled jobs and a WebSocket realtime layer —
as a coherent, tested reference implementation you can build a product on.

## 2. High-level topology

```
apps/api        FastAPI service: auth, workspaces, members, roles, invitations,
                API keys, notifications, scheduled jobs, outbound webhooks,
                WS realtime.
apps/web        Refine.dev SPA (React + shadcn/ui on Radix and Tailwind).
infra/          docker-compose, Dockerfiles, Helm chart, Terraform.
```

In development everything runs from the terminal (`uvicorn`, `vite dev`);
the API embeds PostgreSQL (pgserver) and NATS runs as a plain docker
container (`make nats-up`, `scripts/nats.sh`). In production the API scales
horizontally behind an ingress; NATS JetStream is the event backbone.

## 3. Domain model

The template's tables, in three groups. Each line is labelled with the column
that makes the link, which is on the child table. A circle at the parent end
means the column can be empty.

Only the links marked `(FK)` are foreign keys in the database. The others are
plain id columns that the code keeps consistent: deleting a workspace, for
example, deletes its rows through `apps/api/src/db/cascade.py`. The diagrams show
the main links, not every id column: `created_by_user_id`, for one, is left out.

`apps/api/tests/test_architecture_doc.py` compares these diagrams, and the event
tables in section 6, with the code.

**Identity and access**

```mermaid
erDiagram
    users ||--o| user_profiles : "user_id (FK)"
    users ||--o| user_totp_credentials : "user_id (FK)"
    users ||--o{ oauth_accounts : "user_id (FK)"
    users ||--o{ refresh_tokens : user_id
    users ||--o{ auth_tokens : user_id
    users ||--o{ workspace_members : user_id
    workspaces ||--o{ workspace_members : workspace_id
    roles ||--o{ workspace_members : role_id
    workspaces ||--o{ roles : workspace_id
    workspaces ||--o{ invitations : workspace_id
    roles ||--o{ invitations : role_id
    workspaces ||--o{ api_keys : workspace_id
    workspaces ||--o{ stored_secrets : workspace_id
```

**Conversations, notifications and files**

```mermaid
erDiagram
    workspaces ||--o{ conversations : workspace_id
    conversations ||--o{ conversation_participants : conversation_id
    users |o--o{ conversation_participants : user_id
    conversations ||--o{ messages : conversation_id
    users |o--o{ messages : sender_user_id
    workspaces ||--o{ notifications : workspace_id
    users ||--o{ notifications : user_id
    users ||--o{ notification_preferences : user_id
    workspaces ||--o{ stored_files : workspace_id
```

A stored file can name what it belongs to, such as a message, in `owner_type`
and `owner_id`.

**Jobs, webhooks and audit**

```mermaid
erDiagram
    workspaces |o--o{ job_definitions : workspace_id
    job_definitions ||--o{ job_runs : definition_id
    job_runs ||--o{ job_logs : run_id
    workspaces ||--o{ webhook_subscriptions : workspace_id
    webhook_subscriptions ||--o{ webhook_deliveries : subscription_id
    workspaces |o--o{ audit_log_entries : workspace_id
    users |o--o{ audit_log_entries : actor_user_id
```

- **Workspace** — the tenancy boundary. Every workspace-scoped request carries
  `X-Workspace-ID`; all resources (members, roles, invitations, API keys, job
  definitions) hang off it. `default_locale` (nullable, one of
  `SUPPORTED_LOCALES` in `apps/api/src/core/locales.py`) is the workspace's
  default language, set through `PATCH /workspaces/{id}` (`workspace:update`).
- **Role / WorkspaceMember** — first-class roles hold a permission set
  (`<resource>:<action>` strings); members map users to a role in a workspace.
  Default system roles: `owner` (everything), `admin`, `editor`, `viewer`.
- **Invitation** — email-based invites with a token, status
  (`pending|accepted|declined|revoked|expired`) and expiry; accepting creates
  the membership (and the user if unregistered).
- **ApiKey** — per-user machine credentials with assignable permissions
  (capped by the minting principal's own permissions). Only the raw key is
  returned once at creation.
- **WebhookSubscription / WebhookDelivery** — workspace-scoped outbound
  webhooks: a subscription is a callback URL + event filter (empty = all);
  each matching domain event fans out into one delivery row per
  subscription, HMAC-signed, retried with backoff (1m→5m→30m→2h→12h, 6
  attempts) until success or `exhausted`. The signing secret lives in the
  `SecretStore`, returned once at creation. See `docs/WEBHOOKS.md`.
- **UserProfile** — 1:1 with `User` (`user_id` PK FK CASCADE), 9 common columns (`first_name`, `last_name`, `bio`, `phone_number`, `timezone`, `locale`, `date_of_birth`, `website_url`, `location`) + schemaless `custom_data JSON DEFAULT {}` (Merge Patch, 50 keys / 16 KiB). Lazily auto-created on `GET /me/profile` or `GET /auth/me` (ON CONFLICT), cascade-deleted with `User`. Cross-user read is workspace-bounded (404 if not co-member nor superuser) with redacted projection (`phone_number`, `date_of_birth`, `_private*` stripped).
- **JobDefinition / JobRun** — DB-backed scheduled jobs (see §7).
- **Notification** — persisted per user/workspace, acknowledged via
  `PATCH /notifications/{id}`; pushed in realtime over WebSockets.
- **AuditLogEntry** — immutable audit trail for every user/system action
  (actor, IP, action, details), never updated; deleted only when the operator
  explicitly opts into `AUDIT_LOG_RETENTION_DAYS` (see docs/OPERATIONS.md).
  At most one entry per source event: the bus is at-least-once, so a
  redelivered event is not filed twice.
- **StoredSecret** — Fernet-encrypted values at rest (versioned key),
  namespaced per workspace, behind a `SecretStore` interface.

## 4. Multi-tenancy & RBAC

- JWT access token (15 min) carries `sub` (user id) + `sid` (session id, bound to the refresh-token row; see §5).
- Every workspace-scoped request sends `X-Workspace-ID: <uuid>`.
- Dependency `require_permission("member:read")` resolves the user's
  membership + role → permission set for that workspace and rejects with 403
  otherwise.
- Default roles seeded per workspace on creation:
  - `owner` — everything (`*`), cannot be removed
  - `admin` — manage members, roles, invitations, jobs
  - `editor` — read, manage API keys
  - `viewer` — read-only
- Role names are stripped on write (`POST /roles`, `PATCH /roles/{id}`).
  Lookups by name fold case but not padding, so a row written before the strip
  existed can hold a padded name that no lookup (auto-join, name-based role
  lookups) matches.
  Remediation: rename the row with `PATCH /roles/{id}` — the payload name is
  stripped and the row's own id is excluded from the duplicate check, so
  resubmitting the row's padded name rewrites it stripped. A row named `Owner`
  (any case) is the owner role and refuses every edit with 403.
- Global (deployment-wide) administration — e.g. global jobs — is gated on
  the bootstrap superuser (`SUPERADMIN_EMAIL`), which does **not** bypass
  workspace-scoped checks.

## 5. Auth flows

| Flow | Mechanism |
|---|---|
| Password (browser) | `POST /auth/login` (`use_cookies: true`) → access JWT in JSON + refresh in `HttpOnly; SameSite=Lax` cookie, `Secure` per `cookie_secure_for()` (`REFRESH_COOKIE_SECURE` if set, else https request, else plain http outside `development`/`test`); `POST /auth/refresh` reads the cookie (rotating, hashed opaque token in DB); `POST /auth/logout` revokes + clears the cookie |
| Password (non-browser) | `POST /auth/login` → access + refresh in JSON; `POST /auth/refresh` takes `{"refresh_token"}` as before |
| 2FA / OAuth (browser) | `POST /auth/2fa/login` / `POST /auth/oauth/token` with `use_cookies: true` set the same cookie and omit the JSON refresh; the OAuth one-time code handoff carries only the access token for cookie callers |
| API keys | `Authorization: Bearer <key>`; permissions resolved per workspace (untouched by the cookie flow) |
| Identity | `GET /auth/me` → current user + workspaces + permissions + embedded `profile` (auto-created, same shape as `GET /me/profile`). `permissions` is principal-dependent: a session user gets the union of the roles it holds in the listed workspaces, an API key only its own grant — in the top-level field and in each `workspaces[]` entry alike (the nested entries still name the creator's membership role) |

SSO provider config is the `OAUTH_PROVIDERS` JSON list (shapes in `apps/api/.env.example`): OIDC providers come from discovery (or an `issuer` value with discovery appended), non-OIDC (GitHub) lists explicit endpoint URLs; the optional `emails_url` key adds the private-email second lookup — pointed at `https://<host>/api/v3/user/emails` it covers GitHub Enterprise Server with no code. At startup each entry is validated; an invalid entry is not advertised and the reason is logged without secret values, and `GET /auth/config` advertises only valid providers (`id`, `display_name`). Callback failures are generic (`sign-in failed`, with `registration is disabled` as the distinct allowed message for the sign-up-disabled case); restriction and auto-link audits record the provider, reason category, and claimed email and subject, never allowlist values. Setup and configuration: [Microsoft Entra](auth/entra.md), [Google](auth/google.md), [GitHub](auth/github.md), [Okta](auth/okta.md), and the shared [SSO configuration reference](auth/configuration.md).

API key quota: a key with a `usage_quota` is capped per calendar month (UTC).
`X-API-Key-Quota` / `X-API-Key-Remaining` report the month's limit and the uses
left in it; the counter resets on the first request of a new month and
`X-API-Key-Window-Reset` says when. `usage_count` stays the lifetime total.
The rollover, the quota test and the increment are one `UPDATE` and
`authenticate` takes the row lock, so concurrent requests on one key cannot
over-grant the budget.

Browser session storage model: the refresh token is never JS-readable (HttpOnly cookie, path `/api/v1/auth`); the 15-min access JWT lives in frontend memory only (nothing persists, so boot attempts one silent `POST /auth/refresh` on every boot — via the shared `ensureSession()` single-flight used by both `authProvider.check()` and the dataProvider 401 retry — to restore the session after reload; no storage marker gates the attempt, and a missing refresh cookie yields an unauthenticated response that leads to sign-in). Cookie refresh/logout require the `X-Requested-With: XMLHttpRequest` header plus an allowlisted `Origin`/`Referer` (CSRF mitigation); non-browser JSON clients are unaffected. Future session endpoints (OAuth/2FA variants) must reuse `src/core/security/cookies.py` rather than reimplementing flags.

Session binding: every authenticated request costs one extra PK lookup
(`is_session_active`) to enforce immediate revocation; if that ever hurts,
use a short negative-cache on `(sid -> revoked)` with TTL, not a redesign.
Pre-deploy access tokens without `sid` are grandfathered (valid until
expiry, ≤15 min residual window).

Upgrading from a release without the quota window: for keys that have a
`usage_quota`, migration `0019` seeds `usage_window_count` from the lifetime
`usage_count` and `usage_window_start` from the start of the current month, so a
key that had already exhausted its old lifetime quota stays rejected until the
next month boundary. From that boundary on every key gets a fresh monthly
budget, so a key that had *not* exhausted its old lifetime cap is now renewable
rather than one-shot. A key without a quota keeps an empty window, which opens
on its first use.

## 6. Events & pub/sub

```
events/subjects.py     subject constants (workspaces.*, apikeys.*, audit.*, notifications.*, conversations.*, jobs.*)
events/bus.py          EventBus ABC: publish, subscribe(name=), start, stop
events/inprocess.py    InProcessEventBus  (dev: asyncio in-process)
events/nats.py         NatsEventBus       (prod: NATS JetStream, streams + durable consumers)
workflows/*.py         subscribers orchestrated by a small WorkflowRegistry
```

- Domain events (e.g. `WorkspaceMemberInvited`, `NotificationCreated`) are
  published with a `CorrelationId`.
- Domain services notify users only through `notifications.requested`
  (durable). Producers publish a request with the publisher helper
  (`request_notification`) after their own work commits; the single
  `notifications.requested` delivery handler resolves each recipient's
  channel preference, persists a `Notification` row (idempotent per
  recipient by originating `source_event_id`), and sends the immediate
  email where the channel is `email`. The stored row is then fanned out
  over the distinct transient `notifications.created` subject for realtime
  WebSocket push. Notifications persist until the user acknowledges them
  (`PATCH /notifications/{id}` → `acknowledged_at`). Exception: the scheduled daily digest
  job invokes `NotificationService.send_daily_digests` directly with the job session; it
  publishes no `notifications.requested` request and creates no notification row (D-13).
- **Job subjects** (`jobs.*`): `jobs.execute` (durable) — published when a
  scheduled job should run; consumed by the framework-level job scheduler.
- **Outbound webhooks**: every durable domain handler chains a fan-out
  (one pending `webhook_deliveries` row per matching subscription); a
  dispatcher loop CAS-claims due rows and POSTs them HMAC-signed, with
  backoff retry. See `docs/WEBHOOKS.md`.
- `NatsEventBus` uses JetStream:
  - One stream (`SPROUTKIT`, limits retention) with subjects `workspaces.>`,
    `apikeys.>`, `audit.>`, `jobs.>`, `conversations.>`
    plus `notifications.requested` (exact, so the transient
    `notifications.created` core fan-out is not captured) and every durable
    subject a workflow registers (for example an adopter's `demo.ping`). The
    subject set is reconciled on every start: stored subjects are kept, so
    replicas that register different subjects do not remove each other's.
    If two replicas start at the same moment with different sets, one update
    can be lost until that replica starts again.
  - Messages are kept for 7 days, acked or not. There is no count or size
    bound, so storage volume is the only other limit; operators size the
    NATS volume for 7 days of event traffic. Events that no replica consumes
    within 7 days expire.
  - Each handler is its own durable consumer, `st-<subject>--<handler name>`,
    **shared by name across replicas** (queue-group semantics). Several
    handlers on one subject each receive every event. A handler added to an
    existing stream receives only events published after it was added; on a
    stream created by the same start it receives everything from the start.
  - Handlers ack after success / nack on failure. A failed event is redelivered
    after a growing wait, from 1 second to 5 minutes. After 10 attempts, about
    19 minutes in all, it is not delivered to that handler again. Publishes
    issued before the bus connects are buffered and flushed on start.
  - Durable subscriptions on transient subjects are rejected (a durable
    consumer there would never receive anything and would silently accumulate).
  - A work-queue stream left from an older build makes `start()` fail with a
    pointer to `docs/UPGRADING.md` section 6; it is not converted.
  - **Realtime fan-out** (WS push) uses core NATS pub/sub instead: every API
    replica receives the event and pushes to its local WebSocket sessions, so
    the push reaches the user regardless of which replica holds their socket.
- Config flag: `EVENT_BUS_DRIVER=inprocess|nats`.

### Event contract (`src/events/subjects.py`)

Durable subjects (persisted; each handler receives every event once, load-balanced across replicas):

| Subject | Workflow |
| --- | --- |
| `workspaces.member.invited` | publish `notifications.requested` for the invitee |
| `workspaces.member.joined` | publish `notifications.requested` for the inviter + other active members |
| `workspaces.member.role_changed` | publish `notifications.requested` for the member whose role changed; an ownership transfer emits one event per user whose role actually changed (new owner promotion + previous owner demotion), against a single `workspace.ownership_transferred` audit record (see `docs/WEBHOOKS.md`) |
| `workspaces.member.removed` | publish `notifications.requested` for the removed member |
| `notifications.requested` | deliver the request per recipient (channel preference, row, immediate email); distinct from the transient `notifications.created` fan-out below |
| `workspaces.invitation.created` | email unregistered invitees; a failed send is audited (`invitation.email_failed`) |
| `workspaces.created` | create the new workspace's scheduled job definitions |
| `audit.entry.created` | persist an AuditLogEntry row |
| `apikeys.created` / `apikeys.updated` / `apikeys.revoked` | security/monitoring hook (TODO) |
| `conversations.message.created` | publish `notifications.requested` for the participants other than the sender |
| `jobs.execute` | run one scheduled job (see §7) |

Transient subjects (core NATS, realtime fan-out, no persistence):

| Subject | Workflow |
| --- | --- |
| `notifications.created` | push to the user's WebSocket sessions |
| `conversations.message.live` | push the new message to the participants' WebSocket sessions |
| `conversations.renamed` | push the new title to the participants' WebSocket sessions |

Every user/automatic action publishes an audit event (`audit.entry.created`):
`user.register/login/token_refresh/logout`, `workspace.created/updated/deleted`,
`member.role_changed/removed/left`, `invitation.created/resent/accepted/declined/revoked/email_failed`, `user.session_revoked/sessions_revoked/refresh_token_reuse`,
`role.created`, `apikey.created/revoked`, `notification.acknowledged/
unacknowledged`, `notification.email_failed`, `job.run_*`. The audit workflow persists them (committed) to
`audit_log_entries`. `notification.email_failed` carries `details.reason` = `no_recipient | no_email | send_failed`.

### Project realtime events (API to web)

A project delivers its own events to the browser over the same WebSocket.

API, in `apps/api/src/project/workflows.py`: subscribe with `fanout=True`, so
every replica pushes to the sockets it holds.

```python
def register_workflows(registry, bus, connection_manager=None, cipher=None) -> None:
    async def on_thing_updated(payload: dict, metadata) -> None:
        await connection_manager.push(
            user_id=payload["user_id"], event="thing.updated", payload=payload
        )

    registry.register("thing.updated", on_thing_updated, fanout=True)
```

Publish it from a route or service with
`await bus.publish("thing.updated", {"user_id": user.id, "id": thing_id}, transient=True)`.

Web, in project code under `apps/web/src/project/`: subscribe to
`events/<event name>`. The pushed payload is `event.payload.data`.

```ts
import { subscribeLive } from "../providers/liveProvider";

useEffect(
  () =>
    subscribeLive("events/thing.updated", (event) => {
      const thing = event.payload.data as { id: string };
      // update state or invalidate a query
    }),
  [],
);
```

Name events `<resource>.<action>`. The template's own names
(`notification.created`, `message.created`, `conversation.renamed`,
`connected`, `pong`) are handled by the template and never reach an `events/`
channel. Events sent while the socket is disconnected are not replayed, so
reload state from the API where a missed event matters.

## 7. Scheduled jobs

Framework-level scheduling with atomic execution, DB-backed definitions and
captured run history:

- **Registry** — services register specs (key, name, cron, params schema,
  scope, timeout, missed-run policy) with `job_registry`; rows are provisioned
  into `job_definitions` per scope (global specs get one row, workspace specs
  get one per workspace).
- **Definitions** — the DB row, not the code spec, is the source of truth:
  per-workspace schedule/params/enabled, `next_run_at` recomputed on
  enable/edit, `missed_policy` (`single` catch-up vs `ignore`).
- **Execution** — a scheduler publishes `jobs.execute`; the executor claims
  the run atomically, snapshots params (encrypted for password-type values),
  streams logging records and stdout/stderr into `job_logs`, and records
  status/duration/error on `job_runs`.
- **Built-ins** — `system.heartbeat` (global smoke test), a workspace demo
  job, and a global demo report; more jobs are registered in service code.

## 8. Refine compliance (API contract)

The backend follows `@refinedev/simple-rest` conventions so the frontend uses
zero-customization data access:

- `GET /{resource}?offset=0&limit=10&sort[]=f&order[]=asc&filter[k]=v` → list + `X-Total-Count`
- `GET /{resource}/{id}`
- `GET /{resource}?ids[]=a&ids[]=b` (getMany)
- `POST /{resource}` → 201 + entity
- `PATCH /{resource}/{id}` → 200 + entity
- `DELETE /{resource}/{id}` → 204

A shared `crud` helper turns Refine params into safe SQLAlchemy queries
(whitelisted sort/filter fields per resource). Every sorted list ends on the
row's primary key, in the direction of the last sort key, so the order is total
and `offset`/`limit` paging cannot drop or repeat a row when the sorted columns
tie. Ties resolve by `id`, not by insertion order — the ids are UUIDs. Routes
that pass neither `default_sort` nor a client sort still emit no `ORDER BY`.

## 9. Security

- bcrypt password hashing, Fernet-encrypted secrets (versioned keys)
- CORS allowlist from env (`allow_credentials` on); refresh-token rotation + revocation
- Browser refresh tokens in `HttpOnly; SameSite=Lax` cookies (JS cannot exfiltrate them); `Secure` is resolved per request by `cookie_secure_for()` — `REFRESH_COOKIE_SECURE` if set, else https, else plain http only when `ENVIRONMENT` is neither `development` nor `test`; CSRF covered by SameSite + `Origin`/`Referer` allowlist check + required `X-Requested-With` custom header on cookie-authenticated refresh/logout
- HttpOnly narrows theft to the live session — injected JS can still ride the session while the page is open, so CSP and output escaping remain the real XSS defense
- Permission checks server-side on every workspace-scoped route
- No secrets in responses; API-key raw values returned once at creation

## 10. Deployment

- **Dev**: `make dev` from the terminal, with embedded Postgres; `make nats-up` adds NATS
  in Docker (optional)
- **Container**: `infra/docker/` (multi-stage Dockerfiles)
- **Kubernetes**: `infra/helm/sproutkit` (api, web, postgres optional, nats optional, ingress, secrets)
- **Cloud**: `infra/terraform/aws` example — a VPC and an EKS cluster running the Helm
  chart, with Postgres and NATS inside the cluster (same chart used for GCP GKE /
  Azure AKS). For a managed database, set `postgres.enabled=false` in the chart
  values and point `DATABASE_URL` at it
- All services 12-factor: config via env, structured logs, `/healthz` + `/readyz`
