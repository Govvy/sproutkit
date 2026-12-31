# Outbound webhooks

Subscribe a workspace to domain events over HTTP. Each matching event fans
out into one `WebhookDelivery` per subscription; deliveries retry with
backoff until success or exhaustion, and the log is visible in the UI.

Webhooks are optional. To take them out of your project, see
[Removing webhooks](#removing-webhooks).

## Quick start

1. `POST /api/v1/webhooks/subscriptions` with `{url, events}` — the response
   includes the signing `secret` **once** (store it, it is never shown again).
2. Verify each delivery (below) and return any 2xx.
3. Watch the delivery log in the webhooks page; retry failed rows with
   `POST /api/v1/webhooks/deliveries/{id}/redeliver`.

`GET /api/v1/webhooks/subscriptions/{id}` reads one subscription
(url, events, active — never the secret).

`GET /api/v1/webhooks/events` lists subscribable event names
(`workspace.created`, `invitation.created`, `member.invited`,
`member.joined`, `member.role_changed` (an ownership transfer emits one
`member.role_changed` event per user whose role actually changed, against a
single `workspace.ownership_transferred` audit record), `member.removed`,
`apikey.created`, `apikey.updated`, `apikey.revoked`, `audit.entry.created`,
`conversation.message.created`). An empty `events` list means all events.

## Delivery format

`POST {url}` with `Content-Type: application/json` and headers:

| Header | Value |
| --- | --- |
| `X-Webhook-Event` | public event name, e.g. `member.joined` |
| `X-Webhook-Delivery` | delivery id — dedupe key (retries reuse it) |
| `X-Webhook-Timestamp` | ISO-8601 send time |
| `X-Webhook-Signature` | `sha256=<hex>` HMAC (below) |

Body envelope:

```json
{
  "event": "member.joined",
  "event_id": "01J…",
  "occurred_at": "2026-09-14T12:00:00+00:00",
  "workspace_id": "3fa…",
  "correlation_id": "9c2…",
  "data": { "workspace_id": "3fa…", "user_id": "9c2…", "...": "original event payload" }
}
```

`correlation_id` groups deliveries from one operation: an ownership transfer
publishes one `member.role_changed` event per user whose role actually changed
(promotion + demotion), sharing one id against a single
`workspace.ownership_transferred` audit record. It is `null` for standalone events.

Timestamps are ISO-8601 with a UTC offset. In `apikey.created`, `data.expires_at`
is one of these, or `null` for a key that never expires. Parse them instead of
comparing strings.

Delivery is **at-least-once and unordered** across retries — dedupe on
`X-Webhook-Delivery` / `event_id` before acting on the payload. Pair related
deliveries on `correlation_id`, not `occurred_at` proximity.

## Verifying signatures

`signature = "sha256=" + hex(HMAC_SHA256(secret, timestamp + "." + raw_body))`
where `timestamp` is the `X-Webhook-Timestamp` value verbatim and `raw_body`
is the exact request bytes. Compare with a constant-time equality check.

```python
import hashlib, hmac

def verify(secret: str, timestamp: str, raw_body: bytes, signature: str) -> bool:
    expected = "sha256=" + hmac.new(
        secret.encode(), timestamp.encode() + b"." + raw_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature)
```

Timestamps are send times, not nonces — accept normal clock skew between the
header and your server clock when enforcing freshness.

## Retries

Any 2xx is success. Anything else (non-2xx, timeout after 10s, connection
error) retries with backoff after attempt N of 1m, 5m, 30m, 2h, 12h; the 6th
attempt is the last and a failure there marks the delivery `exhausted`.
Failed attempts record `response_status` / `error` on the delivery row.
If the API stops during an attempt, the delivery is sent again about five
minutes later, so the receiver can see it twice.
`POST …/deliveries/{id}/redeliver` resets a failed/exhausted delivery to
`pending` (with a best-effort immediate attempt).

`POST …/subscriptions/{id}/rotate-secret` returns a replacement secret;
deliveries already in flight keep the old signature, new attempts use the new
one, so rotate during a quiet window or tolerate one overlap.

## Limits

- HTTPS required in production; loopback/private targets are rejected
  (SSRF guard). Payloads over 256 KiB fail the attempt without sending.
- Subscriptions are workspace-scoped (`X-Workspace-ID`); cross-workspace ids
  return 404 so callers cannot probe other workspaces.
- Permissions: `webhook:read` (list subscriptions/deliveries),
  `webhook:create` / `webhook:update` / `webhook:delete` (subscribe, update /
  rotate / redeliver, unsubscribe) — all held by the `admin` role (owners
  hold `*`).

## Removing webhooks

This section removes webhooks from a project seeded from the template:
code, tests, docs and the two tables. It was written and followed end to end
on a scratch branch from `dev` at `6087c0e9`; the steps were repeated at
`2e259b1c`: 11 files deleted, 38 edited and one project migration added. If
your seed is older or newer, line positions differ, but the names below still
find each spot.

The removal deletes this file. Keep a copy open until you finish.

Step 1 prepares a database, steps 2 to 6 change code, step 7 adds the
migration and step 8 checks the result. Paths are relative to the
repository root.

What changes for users:

- The webhooks page, its menu entry and `/api/v1/webhooks/*` are gone.
- Subscribers stop receiving deliveries. Pending deliveries are dropped.
- The workspace JSON export no longer has a `webhook_subscriptions` key.
- Custom roles and API keys lose their `webhook:*` grants.

### 1. Prepare a scratch database

`make db-new-project` (step 7) diffs a live database against the models,
so that database must be migrated while the webhook model still exists.
Use a scratch embedded Postgres so your dev data is untouched.
`DATABASE_URL` and `USE_SQLITE` take priority over it, also when they come
from a `.env` file, so override both. From the repository root:

```bash
export DATABASE_URL= USE_SQLITE=0
export EMBEDDED_DB_DIR="$(mktemp -d)"
(cd apps/api && uv run python -c \
  'from src.settings import settings; print(settings.resolved_database_url)')
```

It must print an address that starts with
`postgresql+asyncpg://postgres:@/postgres?host=`. If it prints anything else,
stop: the steps below would change that database. Then migrate the scratch database:

```bash
(cd apps/api && uv run alembic upgrade heads)
```

Keep this shell open until the end of step 8. `make db-check` also uses a
configured `DATABASE_URL` unless this shell overrides it.

### 2. Delete these files

```bash
git rm \
  apps/api/src/api/routes/webhooks.py \
  apps/api/src/events/webhook_events.py \
  apps/api/src/models/webhook.py \
  apps/api/src/services/webhook_dispatcher.py \
  apps/api/src/services/webhooks.py \
  apps/api/tests/test_webhooks.py \
  apps/web/e2e/webhooks.spec.ts \
  apps/web/src/pages/WebhookCreatePage.tsx \
  apps/web/src/pages/WebhooksPage.tsx \
  apps/web/src/pages/webhooks-hooks.ts \
  docs/WEBHOOKS.md
```

### 3. Edit the API

- `apps/api/src/main.py`: remove `webhooks` from the `src.api.routes`
  import, the `WebhookDispatcher` import, and
  `app.include_router(webhooks.router, prefix=API)`. In `lifespan`, remove
  the three lines that create, store and start the dispatcher, and
  `await dispatcher.stop()`.
- `apps/api/src/workflows/__init__.py`: delete `_fan_out_webhooks`,
  `_with_webhooks` and `_hooked = _with_webhooks`. Register each handler
  directly: `registry.register(Subjects.X, on_x)` instead of
  `_hooked(on_x)` (11 lines). Remove `import functools`, which is then
  unused. In `on_invitation_created`, reword the comment that calls
  `invitation.created` a public webhook event; the token still stays out
  of the payload. Handler names do not change, so the durable NATS
  consumers keep their names.
- `apps/api/src/services/search_export.py`: in `export_json`, remove the
  `WebhookSubscription` import, the `subs` query and the
  `webhook_subscriptions` key of the bundle. Drop "webhook signing
  secrets" from the comment above `api_keys`.
- `apps/api/src/db/cascade.py`: remove the model import and the
  `WebhookDelivery` and `WebhookSubscription` entries of
  `WORKSPACE_CASCADE`.
- `apps/api/src/models/__init__.py`: remove the import and the two names
  in `__all__`.
- `apps/api/src/core/permissions.py`: remove the four `WEBHOOK_*`
  constants and their four `PERMISSION_DEFINITIONS` entries.
- `apps/api/src/schemas/api.py`: remove `WebhookSubscriptionCreate` and
  `WebhookSubscriptionUpdate`.
- `apps/api/src/core/metrics.py`: remove `observe_webhook_delivery`.
- `apps/api/src/api/errors.py`: remove `webhooks.py` from the list of
  services in the module docstring.

Re-wrap the comments and docstrings you shortened; `ruff check` rejects lines
over 100 characters.

### 4. Edit the API tests

- `apps/api/tests/test_iso_timestamps.py`: in
  `test_job_and_webhook_families_carry_an_offset`, delete the subscription
  `POST`, the `WebhookDelivery` insert and the two `/api/v1/webhooks/...`
  URLs, and rename it `test_job_family_carries_an_offset`. Remove the
  `WebhookDelivery` import; `ruff check --fix` removes the `Subjects`
  import, which becomes unused.
- `apps/api/tests/test_list_default_order.py`: delete
  `test_webhook_subscriptions_unsorted_defaults_to_created_at_desc` and its
  import. In the module docstring, "the other six routes" becomes "five".
- `apps/api/tests/test_crud.py`: the two filter value tables use
  `WebhookDelivery.response_status` as their integer column. Use
  `ApiKey.usage_quota` instead (query `usage_quota=ok`) and import `ApiKey`
  from `src.models.api_key`.
- `apps/api/tests/test_route_contract.py`: remove the
  `/api/v1/webhooks/deliveries/{delivery_id}/redeliver` entry from
  `ACTION_ALLOWLIST`.
- `apps/api/tests/test_roles.py`: remove the four `webhook:*` entries from
  the expected owner permissions. In
  `test_every_workspace_route_declares_permission_guard`, lower the three
  route counts by the 11 webhook routes (at `2e259b1c`: 138 to 127, and 67
  to 56 twice). The assertion message shows the number to use.
- `apps/api/tests/test_uuid_ids.py`: remove the four `/api/v1/webhooks/...`
  cases and `services/webhooks.py` from the comment above them.
- `apps/api/tests/test_workspace_delete_cascade.py`: remove the model
  imports, the `subscriptions` and `deliveries` counts in `_counts`, and
  the subscription and delivery rows in `_seed_workspace`.
- `apps/api/tests/test_workspace_search_export.py`: remove
  `"webhook_subscriptions"` from the expected bundle keys and the
  assertion on it, and "webhook secrets" from the comment.
- `apps/api/tests/test_api_key_security.py` and
  `apps/api/tests/test_service_events.py`: comments only. Drop
  "webhook" from them.

### 5. Edit the web app

- `apps/web/src/App.tsx`: remove the two page imports, the `webhooks`
  resource and the `webhooks/create` and `webhooks` routes.
- `apps/web/src/app-routes.test.ts`: remove `"webhooks"` from the expected
  create resources.
- `apps/web/src/providers/accessControlProvider.ts`: remove the
  `webhooks` entry.
- `apps/web/src/providers/resourcePaths.ts`: remove the `webhooks` entry
  in `RESOURCES` and the comments that use it as the example.
- `apps/web/src/providers/resourcePaths.test.ts`: remove the `webhooks`
  assertion, the comment that names it, and `"webhooks"` from the
  read-by-id loop.
- `apps/web/src/types.ts`: remove `WebhookSubscription`,
  `WebhookSubscriptionCreated`, `WebhookDeliveryStatus` and
  `WebhookDelivery`. They sit in two blocks, either side of the search
  types.
- `apps/web/src/components/WorkspaceExportCard.tsx`: remove "webhook
  subscriptions" and "webhook signing secrets" from the description users
  see.
- `apps/web/e2e/copy-button.spec.ts`: remove `SUBSCRIPTION`,
  `deniedWebhookDialog` and the two webhook-secret tests. Reword the
  header comment, which covers only the API-key button now.
- `apps/web/e2e/workspace-create-cta.spec.ts`: remove `/webhooks` and
  `/webhooks/create` from the URL list.

### 6. Edit the docs

- `docs/ARCHITECTURE.md`: "outbound webhooks" in the §2 topology block;
  the two webhook rows of the §3 diagram and the
  `WebhookSubscription / WebhookDelivery` bullet; the "Outbound webhooks"
  bullet in §6; "(see `docs/WEBHOOKS.md`)" in the workflow table.
- `docs/OPERATIONS.md`: "webhook deliveries" in Client IP attribution,
  and the `webhook_deliveries_total` row under Metrics.
- `docs/API_ERRORS.md`: the ten `webhook_*` rows.
- `docs/architecture/CONVENTIONS.md`: "webhook delivery" in CONV-EVT-01,
  "redeliver" in the CONV-API-03 check, and the webhook entries in the
  CONV-FE-01, CONV-FE-02 and CONV-FE-03 checks. Re-run those three greps
  and paste what they print now.
- `.agents/areas/README.md`, `.agents/areas/api-events.md`,
  `.agents/areas/api-domain.md` and `.agents/areas/docs-agents.md`: the
  agent area maps. Remove the webhook services, model and
  `docs/WEBHOOKS.md` from the path lists, "webhooks" from the purposes,
  the `webhooks.py` entry point and the webhook retry convention in
  `api-events.md`, and "the dispatch loop" from its pitfall.
- `.agents/review_pr.md`: the "Outbound requests" line, which names only
  the webhook services. `.agents/deep_review.md`: "webhooks" in the
  example list of the async/event layer.

### 7. Add the drop migration

Template migration `0008` creates the tables and stays in the template
chain. Never edit it. Drop the tables in a project migration instead.

In the shell from step 1 (in a new shell, run step 1 again, check included):

```bash
make db-new-project m="drop webhooks"
```

This writes `apps/api/alembic/project_versions/<timestamp>_drop_webhooks.py`,
chained on your `project` head; the timestamp is yours. Autogenerate
renders the drops and a Postgres-only `downgrade()`. Then edit it by hand:

- `upgrade()`, in this order: strip every permission that starts with
  `webhook:` from `roles.permissions` and `api_keys.permissions`; delete
  the `stored_secrets` rows whose `kind` is `webhook_signing_secret`;
  drop the three `webhook_deliveries` indexes and the table, then the
  `webhook_subscriptions` index and table. A role update refuses unknown
  permissions, so a custom role that still held a `webhook:*` grant
  would fail to save with its full list; on a key it would only be a
  stale grant. There are no foreign keys between the two tables;
  deliveries go first because they point at subscriptions.
- `downgrade()`: recreate both tables and their four indexes as `0008`
  does, with its dialect switch for the id type (`UUID` on Postgres,
  `String(36)` on SQLite). It recreates them empty. Rows, grants and
  secrets are not restored.

Read the permissions as `0008` does: they may come back as a JSON string,
and you write them back with `json.dumps`. If your `SecretStore` is not the
database store, delete the signing secrets (`webhooks:<id>:signing_secret`)
in your vault instead.

Check the migration both ways on Postgres and SQLite. With two heads,
name revisions explicitly; `-1` is ambiguous:

```bash
(cd apps/api \
  && uv run alembic upgrade heads \
  && uv run alembic downgrade <revision before the drop> \
  && uv run alembic upgrade heads)
```

For SQLite, run `export DATABASE_URL="sqlite+aiosqlite:///$EMBEDDED_DB_DIR/drop.db"`,
repeat the three commands, then run `export DATABASE_URL=` again.

### 8. Check

Each must pass. Run `ruff format src tests` in `apps/api` first if the
format check reports blank lines that the deletions left.

In a new terminal, run step 1 again, check included, before these commands:
`make db-check` runs `alembic upgrade heads` against the selected database.

```bash
make db-check
make conventions-check
(cd apps/api && uv run --extra dev ruff check src tests \
  && uv run --extra dev ruff format --check src tests \
  && uv run --extra dev pytest)
(cd apps/web && npm test && npm run build && npx playwright test)
```

Then look for what is left:

```bash
git grep --untracked -l -i webhook -- . ':!specs' ':!docs/product' ':!CHANGELOG.md'
```

The excluded paths are the template's own records, not your app:
`specs/` holds per-issue plans, `docs/product/` the template's product
rules, and `CHANGELOG.md` its release history. Leave them alone; template
updates rewrite them.

It should list these three files and nothing else:

- `apps/api/alembic/versions/0008_webhooks.py`: the template migration
  that creates the tables.
- `apps/api/alembic/project_versions/<timestamp>_drop_webhooks.py`: your
  drop migration.
- `docs/UPGRADING.md`: one line in the §6 NATS row, about rolling back to
  an older build, which still had webhooks.

### Later template updates

You take updates with `make upstream-pull TAG=vX.Y.Z` (`docs/UPGRADING.md`
§2). Webhook code is template-owned, so releases keep changing it.

- A release that changes a file you deleted stops the merge with a
  modify/delete conflict, for example
  `CONFLICT (modify/delete): docs/WEBHOOKS.md deleted in HEAD and modified in vX.Y.Z`.
  Keep the file deleted: `git rm <path>`.
- Do this before the "take the template side" command in UPGRADING §2.
  That command runs `git checkout --theirs` on every conflicted file
  outside `TEMPLATE_PATHS`, which brings a deleted file back.
- A release that changes lines near your edits can conflict as usual.
  Keep your side for the removed lines.
- New references can merge without a conflict: a new file, a test or a
  doc line. After every update, run the `git grep` above and remove
  anything new, then run step 8.
- A template migration that alters `webhook_subscriptions` or
  `webhook_deliveries` would fail on your database, because the tables
  are gone. Check the `db` release notes for those tables before you
  merge. If one appears, that release needs a manual step; do not run
  `make api-migrate` on production until you have one.
