# Plan: stored_files table, migration, and file lifecycle helpers

**Issue**: #1848 **Spec**: `specs/1848-stored-files-lifecycle/spec.md` (Status: Clarified)
**Conventions touched**: CONV-DATA-01, CONV-DATA-02, CONV-DATA-03, CONV-DATA-04,
CONV-DATA-05, CONV-DATA-07, CONV-EVT-01, CONV-EVT-02. No deviation. Not touched:
CONV-CFG-02 (no new setting), API/permission conventions (no HTTP surface, no new
permission string — FR-013).
**Area context**: present. `area:api-domain` (`.agents/areas/api-domain.md`: `models/**`,
`db/**`, `services/**`, `alembic/**`, `scripts/db-check.sh`) read, plus `api-http` for the
membership/permission boundary that stays with the later endpoint layer. The
`apps/api/src/storage/**` package is still not owned in `.agents/areas/README.md`
(noted at triage/spec); this plan adds no file there, so nothing depends on fixing that.

## Approach

Add one model, one generated template migration, and one service class. Nothing else.

**Model** — new `apps/api/src/models/stored_file.py`, class `StoredFile(Base, TimestampMixin)`
(singular file name follows `api_key.py`/`secret.py`/`user_profile.py`):

| Field | Type | Null | Notes |
|---|---|---|---|
| `id` | `StringUUID()` PK, `default=lambda: str(uuid.uuid4())` | no | FR-001; precedent every model in `models/workspace.py`, `core.py` |
| `workspace_id` | `StringUUID()`, `index=True` | **no** | FR-001 anchor. Plain column, **no `ForeignKey`** — see FK behaviour below |
| `key` | `String(1024)`, `unique=True` | no | FR-003 global uniqueness (`uq_stored_files_key` by naming convention). 1024 = `DEFAULT_MAX_KEY_LENGTH` (`storage/base.py:23`) and `settings.storage_max_key_length` default (`settings.py:93`) |
| `status` | `String(20)`, `default="pending"` | no | FR-001/FR-007; only `pending`/`ready`, DB-enforced (below) |
| `size` | `BigInteger` | yes | FR-002; `None` while pending, adapter value when ready; 0 is a valid ready size |
| `content_type` | `String(255)` | yes | FR-002; `None` while pending |
| `sha256` | `String(64)` | yes | FR-002 hex digest; `None` while pending. No `etag` column (FR-002) |
| `owner_type` | `String(100)` | yes | FR-004; `String(100)` matches `AuditLogEntry.resource_type`. Both-or-neither with `owner_id` |
| `owner_id` | `StringUUID()` | yes | FR-004; id-shaped, so `StringUUID` (CONV-DATA-01) |
| `created_by_user_id` | `StringUUID()` | yes | FR-004; `None` for jobs/scripts. Name follows `Conversation.created_by_user_id` / `WebhookSubscription.created_by_user_id` |
| `created_at`, `updated_at` | from `TimestampMixin` | no | FR-005; `server_default=func.now()`, `updated_at` `onupdate=func.now()` (`db/base.py`) | 

Indexes/constraints (`__table_args__`, bare check suffixes per `docs/MIGRATIONS.md`
"Dialect branches" — the `ck_%(table_name)s_` prefix comes from the naming convention
in `db/base.py`, so the declared name is the bare suffix):

- `CheckConstraint("status IN ('pending', 'ready')", name="status")` → lands as
  `ck_stored_files_status`. Precedent: `WorkspaceMember` status check
  (`models/workspace.py:171`), `RefreshToken` revoke_reason (`:78`).
- `CheckConstraint("(owner_type IS NULL AND owner_id IS NULL) OR (owner_type IS NOT NULL AND owner_id IS NOT NULL)", name="owner_ref")` → `ck_stored_files_owner_ref` (FR-004 at DB level, not only in the service).
- `CheckConstraint` ready-metadata invariant, name `ready_metadata` → `ck_stored_files_ready_metadata`:
  `(status = 'pending' AND size IS NULL AND content_type IS NULL AND sha256 IS NULL) OR (status = 'ready' AND size IS NOT NULL AND content_type IS NOT NULL AND sha256 IS NOT NULL)` (FR-002).
- `Index("ix_stored_files_workspace_owner", "workspace_id", "owner_type", "owner_id")` — owner lookup/delete within a workspace (FR-008/FR-010/FR-015). Explicit composite names follow `Message` (`models/conversation.py:56`).
- `Index("ix_stored_files_status_created_at", "status", "created_at")` — the pending-age query (FR-012/FR-015).
- `workspace_id` single-column index via `index=True`; `key` uniqueness via `unique=True`. No index on `created_by_user_id` (no query reads it; precedent `WebhookSubscription.created_by_user_id`).

Status values as a `StrEnum` in the model file (`StoredFileStatus`, from
`src.db.base.StrEnum`, precedent `MemberStatus` in `models/workspace.py:130`), column
default `StoredFileStatus.PENDING.value`.

Registration in `apps/api/src/models/__init__.py` (import + `__all__` entry, CONV-DATA-01):
`alembic/env.py:17` (`from src import models`) and `tests/conftest.py:35` both import
that package, so autogenerate and `create_all` then see the table with no other wiring.

**Service placement** — new `apps/api/src/services/stored_files.py`, class
`StoredFileService`, because CONV-DATA-05 puts database access and business rules in
`services/`, every peer service is a flat module there (`workspaces.py`,
`conversations.py`, `api_keys.py`, …), and `apps/api/src/storage/` is adapter-only
(`base.py`/`factory.py`/`local.py`/`memory.py`/`s3.py` — no DB code, and no DB
precedent to follow there). Constructor mirrors peers:
`StoredFileService(session: AsyncSession, bus: EventBus | None = None, storage: StorageAdapter | None = None)`,
with `storage` defaulting to `build_storage()` (`storage/factory.py:29`, documented
"Works with no request context") so jobs/scripts can construct it bare and tests inject
`MemoryStorageAdapter` (`storage/memory.py:20`). Errors mirror `ApiKeyError` /
`WorkspaceError` (`src.core.errors.CodedError`): `StoredFileError` base,
`StoredFileNotFound`, `StoredFileConflict` (duplicate key), with per-raise codes
`stored_file_key_invalid`, `stored_file_owner_incomplete`, `stored_file_object_missing`,
`stored_file_workspace_not_found`.

Helper surface (names/signatures are this plan's choice per the spec clarifications;
each maps to FRs):

| Method | FR | Behaviour |
|---|---|---|
| `register_file(*, workspace_id, key, owner_type=None, owner_id=None, actor_user_id=None) -> StoredFile` | FR-006 | Validate key via `storage.validate_key(key)` (`storage/base.py:134`; empty, leading `/`, NUL, `..`/empty/`.` component, `> max_key_length` → `ValueError`, wrapped as `stored_file_key_invalid`); reject half-present owner (either part `None` or empty string while the other is set) before any write; workspace must exist via `await self._session.get(Workspace, workspace_id)` (precedent `conversations.py:290`, `WorkspaceService.get_workspace` `workspaces.py:481`) else `stored_file_workspace_not_found`; pre-check key globally, then insert pending row (`size/content_type/sha256=None`, `created_by_user_id=actor_user_id`), commit. Duplicate-key `IntegrityError` on commit → rollback → `StoredFileConflict` (race-safe, see Risks). Audit below |
| `complete_file(*, workspace_id, file_id, actor_user_id=None) -> StoredFile` | FR-007 | Fetch scoped (below); absent/cross-workspace → `StoredFileNotFound`. Already `ready` → return unchanged, no write, no audit. Pending → `obj = await storage.head(record.key)` (`StorageAdapter.head`, `storage/base.py:210`; absent object raises `NotFound` `base.py:41` → `stored_file_object_missing`, record stays pending, no write; other `StorageError` propagates). Fill `size`/`content_type`/`sha256` from the `StoredObject` (`base.py:54` — `etag` deliberately dropped), `status="ready"`, via a conditional core update `... WHERE id=? AND workspace_id=? AND status='pending'` with `updated_at=now_utc()` in the values; rowcount 0 (deleted/completed concurrently) → rollback, re-fetch, fail as absent or return the now-ready row — never resurrects (spec edge case). Commit, then audit |
| `get_file(*, workspace_id, file_id) -> StoredFile \| None` | FR-008 | `select ... where id=? and workspace_id=?`; cross-workspace returns `None`, indistinguishable from absent (precedent `get_workspace` returning `None`) |
| `list_files(*, workspace_id, owner_type=None, owner_id=None, status=None) -> list[StoredFile]` | FR-008 | Always `workspace_id=?`; optional owner pair (both-or-neither, same validation) and `status` filters; order `created_at ASC, id ASC` for determinism |
| `delete_file(*, workspace_id, file_id, actor_user_id=None) -> None` | FR-009 | Fetch scoped; absent/cross-workspace → `StoredFileNotFound` (record and object untouched). `await storage.delete(key)` first (adapter contract: deleting an absent key succeeds, `base.py:218`, so pending/already-missing discards succeed); any `StorageError` propagates **before** any DB write, record remains (AC-6). Then delete row + commit, then audit |
| `delete_files_by_owner(*, workspace_id, owner_type, owner_id, actor_user_id=None) -> int` | FR-010 | Snapshot the workspace+owner matches (any status), then per file in order: adapter delete → row delete → commit → audit; return count. A failure partway propagates with earlier files already removed and the rest untouched (spec edge case). Other owners, unowned files, other workspaces never selected |
| `list_pending_created_before(*, before) -> list[StoredFile]` (internal) | FR-012 | No workspace argument: `status='pending' AND created_at < before` across all workspaces, order `created_at ASC, id ASC`. `before` normalised with `ensure_utc` (`src.core.dates`, precedent `api_keys.py` write normalisation). Strict `<`: "older than the instant" |
| `get_file_by_key(*, key) -> StoredFile \| None` (internal) | FR-012 | Global lookup by the unique key, no workspace filter. Internal only; never used by workspace-scoped paths |
| *(no new bulk-delete helper)* | FR-011 | Add `StoredFile` to `WORKSPACE_CASCADE` in `apps/api/src/db/cascade.py:31` (see below); `WorkspaceService.delete_workspace` (`services/workspaces.py:360`, loop at `:392`) already bulk-deletes `delete(model).where(model.workspace_id == workspace_id)` rows-only — objects are left as orphans for #1851, per spec |

Workspace scoping is inside every scoped helper (`workspace_id=?` in the `WHERE`, plus
existence check on register). Membership/permission resolution helpers exist —
`WorkspaceService.get_membership` (`workspaces.py:484`), `_require_active_member`
(`:518`) — and are **deliberately not called**: FR-013 assigns membership/permission
checks to the later endpoint layer (#1849), and the helpers must stay callable with no
request/user context. Existence is not membership: register checks the workspace row
exists (FR-006) and nothing more. Malformed ids are not caught: `StringUUID` raises
`MalformedUUIDError` (`db/base.py:12`), which `api/errors.py:159` already classifies —
the existing identifier handling, no partial writes (validation precedes inserts).

**Audit** (FR-014, CONV-EVT-01/02): after each successful commit, and only when
`actor_user_id is not None`, call
`publish_audit(self._bus, workspace_id=..., resource_type="stored_file", resource_id=record.id, action=..., actor_user_id=..., details={"key": ..., "owner_type": ..., "owner_id": ...})`
(`src/events/publisher.py:62`; no-op when bus is `None`). Actions follow the
`<resource>.<past-tense>` precedent (`workspace.deleted`, `apikey.created`,
`user.register` in `tests/test_service_events.py`): `stored_file.registered`,
`stored_file.completed`, `stored_file.deleted` (delete-by-owner publishes one
`stored_file.deleted` per record, after that record's commit). No new `Subjects.*`
constant: `publish_audit` already publishes `Subjects.AUDIT_ENTRY_CREATED`
(`events/subjects.py:49`), which already has a workflow consumer (CONV-EVT-03 holds).
The same `actor_user_id` is the register creator (`created_by_user_id`): one
actor-supplied parameter covers FR-004 creator + FR-014 audit + AC-10's
"no actor → succeeds, creator absent". Repeat completion of a ready record is not a
mutation, so it publishes nothing.

**Workspace bulk delete** (FR-011): `src/db/cascade.py` is the documented registry —
"each new table with a non-nullable `workspace_id` column gets a WORKSPACE_CASCADE
entry here; `test_cascade_registry_covers_all_workspace_models` fails CI otherwise"
(`cascade.py:3`, test at `tests/test_workspace_delete_cascade.py:35`). Entries are
plain `StringUUID` columns deleted service-level in one transaction
(`delete_workspace` loop, then workspace row, one commit at `workspaces.py:455`);
audit rows are the sole exemption. Adding `StoredFile` to the tuple is the whole
change — `services/workspaces.py` itself is not edited, and no storage calls happen
on this path (rows only, orphans → #1851).

**Migration** (FR-015, CONV-DATA-02/03, `docs/MIGRATIONS.md` Daily workflow — models
first, live DB migrated to heads **before** autogenerate because the diff is against
the live database). Current heads confirmed by `alembic heads`: template
`20261207235055`, project `20261120132303` (exactly the two `db-check` check-1 wants).

```bash
make api-install                      # once, if the venv is absent (Makefile:136-137)
cd apps/api && uv run alembic upgrade heads   # migrate live DB to current heads FIRST
make db-new m="stored files"          # Makefile:157-163 → apps/api/alembic/versions/<14-digit>_stored_files.py, --head template@head
```

Then review the generated file before committing (`docs/MIGRATIONS.md:23`): exactly
one `create_table("stored_files", ...)` plus its indexes/checks, nothing else (no
accidental drops/renames); nullability per the table above; `server_default` present
where the model declares it (`created_at`/`updated_at` via `TimestampMixin`, status
default is Python-side); check-constraint names passed as bare suffixes so they land
as `ck_stored_files_*` on both dialects; `branch_labels` stays `None` on the linear
template chain (precedent `20261207235055_workspace_default_locale.py:16`,
`0009_notification_preferences.py:17` create-table shape). Downgrade drops indexes
then the table. Afterwards extend the check-constraint pin in `scripts/db-check.sh`
(check 3 `EXPECTED`, `:139`) with `"stored_files": {"ck_stored_files_status",
"ck_stored_files_owner_ref", "ck_stored_files_ready_metadata"}` — `docs/MIGRATIONS.md:119`
instructs extending that assert when a migration adds a check constraint.

## Files to change

| Path | Change |
|---|---|
| `apps/api/src/models/stored_file.py` (new) | `StoredFile` model + `StoredFileStatus` StrEnum, fields/indexes/checks per Approach |
| `apps/api/src/models/__init__.py` | Import `StoredFile`, add to `__all__` |
| `apps/api/src/db/cascade.py` | Import `StoredFile`; add to `WORKSPACE_CASCADE` tuple |
| `apps/api/src/services/stored_files.py` (new) | `StoredFileService` + `StoredFileError`/`StoredFileNotFound`/`StoredFileConflict`; helpers per FR table |
| `apps/api/alembic/versions/<YYYYMMDDHHMMSS>_stored_files.py` (new, generated) | One template migration from `make db-new`, reviewed (nullability/defaults/drops) |
| `scripts/db-check.sh` | Check-3 `EXPECTED` gains the three `ck_stored_files_*` names |
| `apps/api/tests/test_stored_files.py` (new) | Service tests per Test plan (memory adapter + `RecordingBus` + scratch SQLite) |

Explicitly not changed: `apps/api/src/storage/**` (adapter contract already sufficient:
`validate_key`, `head` → `StoredObject`, idempotent `delete`), `services/workspaces.py`
(cascade loop is generic), `settings.py`/`.env.example` (no new setting, FR-013),
routes/schemas/permissions (none exist for this layer; later issue #1849),
`tests/test_workspace_delete_cascade.py` (its registry test picks the new model up
automatically), `services/__init__.py` (empty; peers import by module path).

CONV-DATA-07 (high-impact importers checked): `models/__init__.py` is imported by
`alembic/env.py:17` and `tests/conftest.py:35` — both gain the table automatically;
`db/cascade.py` is imported by `services/workspaces.py:384` (unchanged loop);
`models/workspace.py` *model* is only read (`Workspace` class), not edited;
`db/session.py` and `settings.py` untouched. Adopter effect: one additive template
migration; no `.env` change.

## Data and contract changes

- **Schema**: new table `stored_files` as tabled above (id, workspace_id NOT NULL,
  key NOT NULL UNIQUE, status NOT NULL default `pending`, size/content_type/sha256
  NULL, owner_type/owner_id NULL pair, created_by_user_id NULL, timestamps NOT NULL).
  Indexes: `ix_stored_files_workspace_id` (auto), unique key, 
  `ix_stored_files_workspace_owner (workspace_id, owner_type, owner_id)`,
  `ix_stored_files_status_created_at (status, created_at)`. Checks:
  `ck_stored_files_status`, `ck_stored_files_owner_ref`, `ck_stored_files_ready_metadata`.
- **Uniqueness**: `key` globally unique across all workspaces (FR-003) — there is
  deliberately no `(workspace_id, key)` composite. One physical object, one record.
- **FK behaviour**: none. `workspace_id` (and `created_by_user_id`, `owner_id`) are
  plain `StringUUID` columns with no `ForeignKey`, matching every sibling
  workspace-scoped model (`Conversation`, `WebhookSubscription`, `Invitation`,
  `Notification`, …; the only FKs in `models/` are `ForeignKey("users.id",
  ondelete="CASCADE")` in `oauth.py`/`two_factor.py`/`user_profile.py`). Consequences:
  SQLite/Postgres store no cascade; "no row survives its workspace" is enforced by
  (a) `nullable=False`, (b) the register-time workspace-exists check, and (c) the
  `WORKSPACE_CASCADE` service-level bulk delete. A direct ORM insert bypassing the
  service could still orphan a row — accepted house convention, stated in Risks.
- **Public interfaces / API**: none added or changed. Service-layer only (FR-013):
  no endpoints, schemas, settings, permission strings, or `Subjects` additions.
  The two internal queries (pending-age, by-key) are service methods like the rest;
  nothing exposes them over HTTP in this issue.
- **Persisted data**: additive table only; no backfill (no stored objects exist yet,
  spec Out of Scope). Existing rows/tables untouched.
- **Dependencies**: none. `MemoryStorageAdapter`, `build_storage()`,
  `publish_audit`, `CodedError`, `ensure_utc`/`now_utc` all already exist.

## Test plan

Tests first (Phase 1), in `apps/api/tests/test_stored_files.py`, using the existing
infrastructure: autouse `_clean_db` scratch SQLite (`tests/conftest.py:161`, fresh
`Base.metadata.create_all` per test — the new table arrives via `models/__init__.py`),
`SessionFactory` sessions, `RecordingBus` (`tests/bus_doubles.py:23`, `.audit()` /
`.actions()` as in `test_service_events.py`), and `MemoryStorageAdapter` injected
into `StoredFileService`. Workspaces/users are seeded at service level (the
`test_service_events.py` pattern: `AuthService.register` → `WorkspaceService.create_workspace`,
no HTTP fixture needed; a second workspace likewise). Adapter failure is injected
with a tiny failing stub adapter (delete/head raising `StorageError`) — no
monkeypatching of internals beyond the adapter interface. Backdating `created_at`
for AC-9 follows `conftest.expire_invitation` (direct session update + commit).

Per AC:

- **AC-1** (migration): `make db-check` (below) — stages 1–3 cover heads, Postgres
  upgrade + autogenerate-empty, SQLite upgrade + pinned check names on both
  dialects. `db-check` only ever *upgrades*, so add an explicit scratch
  downgrade→upgrade run: on a scratch SQLite file and on `db-check`'s embedded
  Postgres (`EMBEDDED_DB_DIR`), `alembic upgrade template@head`, `alembic downgrade
  <down_revision from the generated file>`, `alembic upgrade template@head` — both
  clean. One template head afterwards is check 1 itself.
- **AC-2**: register happy path (pending, workspace, key, timestamps present,
  metadata `None`, owner pair + creator stored); failures create no row: nonexistent
  workspace, invalid keys (empty, `/lead`, `a/../b`, `a//b`, 1025 chars; 1024 accepted),
  duplicate key (same workspace and cross-workspace), half-present owner (each way).
- **AC-3**: put object via adapter → complete → ready with size/content_type/sha256
  equal to `adapter.head(key)` and `etag` nowhere on the record; zero-byte object →
  size 0 + empty-content digest; complete with no object → raises, row stays pending
  with metadata `None`; re-complete ready → succeeds, fields/timestamps unchanged;
  object overwritten between put and complete → completion records current head values.
- **AC-4**: file in workspace A; `get_file`/`list_files` via B return nothing;
  `complete_file`/`delete_file` via B raise not-found; B's listing of its own files
  excludes A's; A's record and adapter object verifiably unchanged after each attempt.
  List `status` and owner filters return only matches within the workspace.
- **AC-5**: delete ready file → adapter `head` raises `NotFound`, row gone; delete
  pending file (object never written) succeeds, row gone; delete ready file whose
  object was already removed via adapter succeeds, row gone.
- **AC-6**: stub adapter whose `delete` raises `StorageUnavailable` → error
  propagates out of `delete_file`, row still fetchable afterwards (retry then works
  once the stub stops failing).
- **AC-7**: two files owner (`message`, id1), one other owner, one unowned, one same
  owner-ref in workspace B → `delete_files_by_owner` removes exactly the two in A
  (objects + rows), returns 2, everything else intact. Plus the partial-failure edge:
  stub fails on the second file → first stays removed, second row/object untouched.
- **AC-8**: pending + ready + owned + unowned files in A, one file in B →
  `WorkspaceService.delete_workspace(A)` → no `stored_files` row for A (queried
  directly), B's row intact, A's objects still in the adapter (rows-only path).
  The pre-existing `test_cascade_registry_covers_all_workspace_models` additionally
  guards the registry entry.
- **AC-9**: pending rows backdated before/after the instant in two workspaces + a
  ready row backdated before it → `list_pending_created_before` returns exactly the
  older pending rows; `get_file_by_key` finds a row regardless of workspace and
  returns `None` for an unknown key.
- **AC-10**: with `RecordingBus` + `actor_user_id`: actions are exactly
  `["stored_file.registered"]`, then `["stored_file.completed"]`, then
  `["stored_file.deleted"]`, payloads carry `workspace_id`/`resource_type="stored_file"`/
  `actor_user_id`. With no actor: no audit events, register stores
  `created_by_user_id=None`, all three operations succeed. Edge cases folded in:
  concurrent duplicate registration (two sessions, same key → exactly one row,
  other raises conflict — sequential duplicate in AC-2 already covers the mapping;
  the concurrent form is attempted and kept only if deterministic on SQLite),
  complete-after-delete fails as absent, malformed workspace id raises
  `MalformedUUIDError` with no row written.

**Smoke test** (smallest documented real run): `make db-check` from the repo root
(`Makefile:145` → `scripts/db-check.sh`) — it migrates scratch embedded Postgres and
SQLite to both heads and asserts models == migrations; that is the real-run
verification for a schema change (no artifact to boot: no routes added). Quality
gate: `make db-check`, `make api-test` (`Makefile:195`, CI job `api-test`,
`ci.yml:32/90`), `make api-lint` (`Makefile:198`, CI `api-lint`, `ci.yml:19/30`),
plus the targeted `pytest tests/test_stored_files.py tests/test_workspace_delete_cascade.py`
during development.

## Risks

- **Global key uniqueness vs #1849**: the same content in two workspaces must be
  stored under two different keys (endpoint-layer namespacing per spec/edge cases);
  if #1849 does not namespace, the second workspace's registration fails as duplicate.
  Accepted by spec (FR-003) — stated here so #1849's plan inherits it.
- **Duplicate-register race**: pre-check alone races; correctness rests on the unique
  constraint + `IntegrityError` → rollback → `StoredFileConflict` mapping on commit.
  If rollback/mapping is missed, a raw `StatementError` leaks and the session is left
  in a failed transaction. Test must cover the sequential path at minimum.
- **Bulk workspace delete orphans objects**: by design (FR-011) — rows removed,
  objects left for the #1851 cleanup job. Until that job exists, deleted workspaces
  leak storage. Also `delete_workspace` commits once at the end, so stored-file rows
  and the workspace row are deleted atomically; no partial row state.
- **Adapter head metadata gaps**: `StoredObject` fields are always typed
  (`storage/base.py:54`), but the S3 driver's `head` can return `sha256=""` for an
  object written outside the adapter (no `sha256` object metadata and a non-hex/1-hex etag,
  `storage/s3.py:285`) and falls back to `application/octet-stream` content type
  (`s3.py:291`). Completion records exactly what `head` returns (spec: adapter is the
  source, etag never stored), so a ready row could carry an empty digest for
  externally-written objects; objects written through the adapter always carry the
  digest (`s3.py:373`). Not a spec contradiction — noted so build does not invent a
  "missing digest fails completion" rule the spec does not state.
- **No FK on `workspace_id`** (house convention): nonexistent-workspace protection is
  service-level only. Direct inserts (seed, scripts, future jobs bypassing the
  service) could create unreachable rows; the cascade registry still removes them
  with their workspace. Revisit only with a convention change, not here.
- **Key column width vs configurable max**: `String(1024)` matches the current
  `STORAGE_MAX_KEY_LENGTH` default (`.env.example:58`). An operator raising that
  setting above 1024 gets DB-level failures on long keys until a widening migration
  ships; `validate_key` alone would accept them. Accepted, documented here.
- **Complete-vs-delete race**: the conditional `UPDATE ... WHERE status='pending'`
  guard (with explicit `updated_at=now_utc()`, since core updates do not reliably
  fire the column `onupdate`) is what prevents resurrection; an ORM-flush-only
  implementation would reintroduce it. Covered by the complete-after-delete test.
- **Audit after commit**: per house pattern. A bus publish failure after commit
  propagates to the caller while the mutation stands (same exposure as every peer
  service); with no bus wired `publish_audit` is a no-op. Not changing that here.
- **Spec vs issue-body drift** (not a contradiction in the spec itself): the issue
  body's AC-2/AC-3 describe one-step creation and owner-reference authorization;
  the Clarified spec supersedes both with pending→ready and workspace-anchored
  scoping (spec comment maps body ACs to AC-1..AC-10). Build follows the spec.

## Rollback

- Code: revert the change set (model, service, cascade entry, tests, `db-check.sh`
  pin). The table is additive and nothing else reads it yet, so reverting code alone
  is safe even before downgrading.
- Schema: `alembic downgrade <down_revision>` (the generated file's `down_revision`,
  i.e. current template head `20261207235055` at plan time) drops `stored_files` and
  its indexes; no other table references it, no data migration to undo.
- If the PR has merged and adopters have migrated: ship a follow-up revert PR with
  the migration downgraded/removed per `docs/MIGRATIONS.md` merge-conflict procedure
  (repoint `down_revision`) rather than rewriting a published revision.
