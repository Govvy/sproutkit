# Plan: Designate support users reachable without member:read (#2005)

**Spec**: `specs/2005-support-user-designation/spec.md` (Clarified, AC-1..AC-11, FR-001..FR-020)
**Areas**: `area:api-http` (`.agents/areas/api-http.md`), `area:api-domain` (`.agents/areas/api-domain.md`) — both read; area context not missing.
**Conventions touched**: CONV-API-01 (additive under `/api/v1`), CONV-API-02 (list array + `X-Total-Count`; fixed-order deviation below), CONV-API-03 (POST action routes), CONV-API-04 (error codes + `docs/API_ERRORS.md`), CONV-AUTH-01 (every new route has a permission dep), CONV-AUTH-03 (key-list checks only in `api/deps.py`), CONV-DATA-02/03 (model + 14-digit migration), CONV-DATA-05 (rules in services), CONV-EVT-01 (audit via `publish_audit`).

## Approach and decisions

### 1. Storage flag

Add one column to `WorkspaceMember` (`apps/api/src/models/workspace.py:164-185`, fields today only `id/workspace_id/user_id/role_id/status`; already registered in `apps/api/src/models/__init__.py:30,57`, no registration change):

```python
is_support_user: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
```

Placed after `status` (line 185). House precedent in the same file: `is_active`/`is_superuser` (`models/workspace.py:29,32`) and `Role.system` (`:127`) are all `Boolean, default=..., nullable=False` with no model-level `server_default`; migrations add it (`alembic/versions/0009_notification_preferences.py:34` uses `server_default=sa.false()`). New memberships start undesignated through the Python default: every `WorkspaceMember(...)` constructor (`services/workspaces.py:214,269,1105`, `seed.py:330`) omits the field, so no call-site edits. The flag dies with the row (`remove_member` deletes it, `services/workspaces.py:625`), is role-independent (no role code reads/writes it), and survives suspend/reactivate (those touch only `status`, `:733,761`). No category/purpose field (AC-11).

Migration (template branch; current template head `20261212200417`, `down_revision 20261207235055`; project head `20261120132303` untouched):

```bash
cd apps/api && uv run alembic upgrade heads   # AGENTS.md / docs/MIGRATIONS.md:12 — migrate first, autogenerate diffs the live DB
make db-new m="support user designation"        # Makefile:157-163; 14-digit UTC rev id, template versions/
```

Then review the generated file by eye (mandatory: `docs/MIGRATIONS.md:23-27`, and `scripts/db-check.sh:29-31` notes `compare_server_default` is off): exactly one `op.add_column("workspace_members", sa.Column("is_support_user", sa.Boolean(), nullable=False, server_default=sa.false()))` in upgrade, `op.drop_column` in downgrade; hand-add `server_default=sa.false()` if autogenerate omits it, so existing rows backfill to undesignated instead of failing NOT NULL on populated tables. `make db-check` (`Makefile:145-146`, `scripts/db-check.sh` stages: template+project heads, autogenerate-empty on scratch PG, SQLite constraint names) must pass.

### 2. Designate / remove administration

New action routes in `apps/api/src/api/routes/members.py` following the suspend/reactivate precedent (`POST /{membership_id}/suspend` `:131`, `/reactivate` `:157`, both `require_permission(MEMBER_UPDATE)`, 200 `{"id": ..., "status": ...}`):

- `POST /api/v1/members/{membership_id}/designate-support` — `status_code=200`, returns `{"id": membership_id, "is_support_user": true}`
- `POST /api/v1/members/{membership_id}/undesignate-support` — `status_code=200`, returns `{"id": membership_id, "is_support_user": false}`

POST actions (not POST+DELETE sub-resource) because CONV-API-03's check today requires every `@router.delete` to declare 204, while FR-009 requires both operations to return the resulting state in a body; explicit `status_code=200` also keeps the CONV-API-03 POST grep clean. No request body (precedent). Error mapping copies suspend's handler (`WorkspaceForbidden`→403, `WorkspaceConflict`→409, `WorkspaceError`→404).

One service method in `WorkspaceService` (`apps/api/src/services/workspaces.py`), next to `suspend_member`/`reactivate_member`:

```python
async def set_support_designation(self, workspace_id, member_id, designated: bool, *, actor: User, ip_address=None) -> WorkspaceMember
```

Rules inside, in order:

1. `await self._require_active_member(workspace_id, actor)` (`:518-524`; active actor, raises `WorkspaceForbidden` code `not_a_member`). Deliberately **not** `_require_manager` (`:697-706`): suspend/reactivate manager-check on top of their route dep, but FR-006/AC-1 gate designation on holding `member:update` itself — a custom role granted `member:update` must succeed, a manager-only check would refuse it with the wrong code. Flagged as a divergence risk below.
2. Target: `member is None or member.workspace_id != workspace_id` → `WorkspaceError("member not found in workspace", code="member_not_found")` → 404 (FR-008; same shape as `set_member_role:555-556`).
3. Designate only: `member.status` not in `ACTIVE_MEMBERSHIP_STATUSES` → `WorkspaceConflict(..., code="member_not_designatable")` → 409 (FR-005). Removal is allowed in any status.
4. Idempotent no-op (FR-009): if `member.is_support_user == designated`, return unchanged — no commit needed, **no audit** (FR-019).
5. Otherwise set the flag, commit, then `publish_audit` (precedent `member.suspended :735-744`): `resource_type="member"`, `resource_id=member.id`, `action="member.support_designated"` or `"member.support_undesignated"`, `actor_user_id=actor.id`, `details={"user_id": member.user_id, "is_support_user": designated}`. Audit only — no domain event/notification (suspend precedent; spec Out of Scope).

Self-designation by an admin who is a member: **allowed** (spec has no prohibition; suspend's self-ban `:720-721` is suspend-specific). Permission refusal without `member:update` happens at the route dep before the handler: `require_permission` (`api/deps.py:370-418`) judges session callers by role `permissions`/`*` and API keys by the key's own list, raising 403 `permission_missing` (FR-007/FR-020). Defaults verified in `core/permissions.py`: `MEMBER_UPDATE` (`:17`) is in owner (`*`, `:149-150`) and admin (all template permissions except `workspace:delete`, `:151-157`), and in neither editor (`:158-171`) nor viewer (`:172-184`). No new permission is registered.

### 3. Designated-only listing

`GET /api/v1/members/support-users` in `routes/members.py`, gated by `Depends(require_permission(MESSAGE_CREATE))`. That single dep satisfies FR-010/011/020 exactly: session callers need `message:create` (or `*`) on their role, API keys need it on the key list, `member:read` alone does not satisfy it, and the dep's `get_membership` check refuses non-active callers with 403 `not_a_member` before any data returns. (`members` router prefix is `/members` at `routes/members.py:34`, mounted under `/api/v1` at `main.py:223,229`; no `GET /members/{id}` route exists, so `support-users` cannot collide.)

Handler follows the `list_members` route precedent (`:71-100`): one joined select (`WorkspaceMember` ⨝ `User` ⨝ `Role` ⨯ `UserProfile`) filtered to `workspace_id`, `is_support_user IS TRUE`, `status IN ACTIVE_MEMBERSHIP_STATUSES` (import it from `models.workspace`; today `:21` imports `Role, User, WorkspaceMember`). Each row is projected through the existing `_member_dict` (`:45-68`, so display name derivation — profile-derived `format_display_name` — is byte-identical to the member list) and then reduced to exactly `{"id", "display_name", "avatar_url"}` (FR-013; `user_to_dict`, `services/serializers.py:31-40`, already uses those key names). Entries are sorted in Python by `(display_name or "", id)` — FR-014's stable order on the *shown* name; SQL ordering by `User.display_name` could disagree where a profile name overrides it. Empty result is `[]`. Response also sets `X-Total-Count` (CONV-API-02, `list_members:99` precedent) but parses no query (no `parse_query`/`apply_query`): FR-014 fixes the order server-side, so there is nothing client-sortable; this mirrors the known-deviation conversations list (`CONVENTIONS.md` Known deviations, CONV-API-02). No pagination — designated set is small and the spec defines the whole returned set.

### 4. Conversation-initiation enforcement (service layer, route-computed flag)

Evidence for placement: `create_conversation` has exactly one caller — the route (`grep -rn "create_conversation" apps/api/src` → route handler `:156` only; direct service callers in tests: none). The route already depends on `principal=Depends(resolve_auth_principal)` (`routes/conversations.py:149`) and `require_key_permission(MESSAGE_CREATE)` (`:150`, API keys only — session `message:create` enforcement is unchanged per spec Assumptions). But the service receives only `creator: User`, so it cannot judge an API key's list by itself (FR-020); and no service-layer permission-resolution helper exists today (`services/conversations.py` never reads `permissions`; `workspaces.py` gates by role name instead). Putting the rule in the route handler instead would force the route to re-run the active-member validation before the designation check to preserve FR-015's refusal order.

Decision — split along the existing seams:

1. **Route computes one bool.** Add `principal_has_permission(db, principal, workspace_id, permission) -> bool` in `apps/api/src/api/deps.py` immediately after `require_permission` (`:370-418`), mirroring its two branches (API key: `"*" in api_key.permissions or permission in api_key.permissions`; session: active membership's role `permissions`/`*`, `False` if no active membership). It lives in `deps.py` because CONV-AUTH-03's check forbids `api_key.permissions` references outside `deps.py` (except the two allowlisted `jobs.py` routes). The conversation route calls it with `MEMBER_READ` (new import at `routes/conversations.py:18`) and passes the result into the service. Key workspace-scope/membership/`message:create` were already enforced by the existing `require_key_permission` dep before the handler runs.
2. **Service enforces.** `ConversationService.create_conversation` (`services/conversations.py:412-421`, all keyword-only) gains a **required** keyword `creator_has_member_read: bool` (required, not defaulted: single caller, and a future caller must decide explicitly rather than fail open). Inside, after the existing checks and before any creation:

```python
await self._ensure_membership(workspace_id, creator.id)          # :461 -> 403 not_a_member
await self._require_active_members(workspace_id, others)          # :463 -> 400 conversation_participant_not_member
if not creator_has_member_read:                                   # NEW, before Conversation(...) at :487
    designated = <user_ids of others with is_support_user and active>
    if set(others) - designated:
        raise ConversationForbidden("missing permission: member:read", code="permission_missing")
```

`ConversationForbidden` maps to 403 at the route (`routes/conversations.py:164-165`) and `api_error` preserves `exc.code` (`api/errors.py:84-88`), giving exactly FR-016's 403 `permission_missing`. Order consequences, all intended: unknown/non-active participant id keeps today's 400 (FR-015 "decided before"), never a 404 and never the 403; mixed lists fail whole with no partial creation; the check sits before `Conversation` insert/flush (`:487-495`), participants, first message, commit (`:537`) and post-commit events (`:573+`), so refusal has zero side effects. Creator-in-list is already stripped from `others` (`:437-447`), matching the spec edge case. Holders of `member:read` skip the query entirely (FR-017 unchanged). There is **no return-existing-conversation path** to adjust: creation always inserts a new `Conversation` (`:487-537`, no existing-conversation lookup) — the spec's Assumption/FR-018 wording is verified true in code. Refused creations produce no designation audit (the raise is before any audit publish; FR-019).

### 5. Member serializer addition (for #2006)

In `_member_dict` (`routes/members.py:59-67`) add `"is_support_user": bool(member.is_support_user)` to the `data.update({...})` dict — always present on `GET /members` entries (AC-6), snake_case like `membership_id`/`joined_at` beside it. This route-local serializer is the only member-list shape; `services/serializers.py:user_to_dict` is user-level and unchanged. `services/search_export.py:383-395` builds a separate export member shape — confirmed, deliberately unchanged (no AC covers export). `apps/web/src/types.ts` `Member` (`:158ff`) is **not** edited here: web consumption is sibling #2006/#2007 (spec Out of Scope); it will add `is_support_user` there.

## Files to change (all confirmed with ls/grep/read)

| File | Change |
|---|---|
| `apps/api/src/models/workspace.py` | `WorkspaceMember.is_support_user` column after `status` (`:183-185`) |
| `apps/api/alembic/versions/<14-digit>_support_user_designation.py` | Generated migration (add column `server_default=sa.false()`, downgrade drops it) |
| `apps/api/src/services/workspaces.py` | `WorkspaceService.set_support_designation(...)` after `reactivate_member` (`:773`); audit via existing `publish_audit` import (`:21`) |
| `apps/api/src/api/routes/members.py` | `_member_dict` gains `is_support_user`; two POST action routes; `GET /support-users`; imports `ACTIVE_MEMBERSHIP_STATUSES`, `MESSAGE_CREATE` |
| `apps/api/src/api/deps.py` | `principal_has_permission(...)` helper after `require_permission` (`:420`) |
| `apps/api/src/api/routes/conversations.py` | POST `""` handler computes `creator_has_member_read`, passes it to the service; import `MEMBER_READ` |
| `apps/api/src/services/conversations.py` | `create_conversation(..., creator_has_member_read: bool)` required kwarg; designation check after `:463` |
| `docs/API_ERRORS.md` | Row for `member_not_designatable` beside `member_not_suspendable` (`:119`) — required by `tests/test_error_codes.py:172-197` (every code literal must be documented, CONV-API-04) |
| `apps/api/tests/test_support_users.py` | New test file (below) |

Confirmed no-change: `core/permissions.py` (no new permission), `models/__init__.py` (already registered), all `WorkspaceMember(...)` constructors (default covers), `schemas/api.py` (no new request/response schema; `ConversationCreate:269-272` unchanged), `seed.py`, `set_member_role`/`suspend_member`/`reactivate_member`/`remove_member` (flag untouched by construction), `PATCH /conversations/{id}/participants` + `set_participants` (out of scope, see Risks), `GET /api-keys/effective-permissions` (`routes/api_keys.py:95`, role-based, unaffected by the serializer addition), web app.

## Data and contract changes

- **Persisted**: one `BOOLEAN NOT NULL DEFAULT false` (migration `server_default=sa.false()`) column `workspace_members.is_support_user`. Existing rows backfill undesignated. No new table, no backfill of designations.
- **New endpoints** (all under `/api/v1`, CONV-API-01):
  - `POST /members/{membership_id}/designate-support` (`member:update`) → 200 `{"id", "is_support_user": true}`; 403 `permission_missing`; 404 `member_not_found`; 409 `member_not_designatable` (target not active).
  - `POST /members/{membership_id}/undesignate-support` (`member:update`) → 200 `{"id", "is_support_user": false}`; same 403/404. Removal allowed in any status.
  - `GET /members/support-users` (`message:create` via `require_permission`) → 200 JSON array of `{"id", "display_name", "avatar_url"}` only, ordered by display name then user id, `X-Total-Count` header; 403 `permission_missing` (no `message:create`) / `not_a_member` (not an active member).
- **Changed**: `GET /members` entries gain additive `is_support_user` (always present). `POST /conversations` for a creator without `member:read` (session role or key list) now refuses 403 `permission_missing` when any other participant is not a designated active member; all other behaviour identical.
- **Error codes**: reused `permission_missing` (`docs/API_ERRORS.md:150`), `member_not_found` (`:118`), `not_a_member`, `conversation_participant_not_member`; one new code `member_not_designatable` (409), documented in the same change.
- **Audit**: new actions `member.support_designated` / `member.support_undesignated` (actual changes only). No new events, notifications, config, env vars, or dependencies.

## Test plan

New file `apps/api/tests/test_support_users.py`, HTTP-first via `app_client` (`tests/conftest.py:188-191`) using confirmed factories: `register_user` (`conftest.py:194`), `create_workspace` (`:252`), `ws_headers` (`:262`), the `_add_member` invite-and-accept pattern (`tests/test_members.py:9-25`, `tests/test_conversations.py:24-40`), custom roles via `POST /api/v1/roles` + invite by role id (`tests/test_storage_files.py:277-294` — needed because no system role lacks `member:read` while holding `message:create`: editor/viewer hold both, admin/owner hold `member:update`), direct status flips via `SessionFactory` (`tests/test_workspaces.py:655-663` `_set_member_status` pattern), API keys via `_create_key`/`_key_headers` (`tests/test_api_key_security.py:63-73`), audit via `RecordingBus` (`tests/bus_doubles.py:23,62-65`) for deterministic payload/no-audit assertions plus `wait_for_audit_action` (`conftest.py:378`) for the HTTP/API-key actor case.

Scenario matrix (roles: owner, admin, editor=reader, custom `message:create`-only caller, custom `member:read`-only caller, custom `member:update` caller; targets: designated/none × active/invited/suspended):

- **AC-1**: admin and owner designate/remove an active member (200 + bodies); custom-role `member:update` holder (non-admin) also succeeds; designation scoped per workspace (same user designated in ws A is undesignated in ws B listing/list); new invitee starts `is_support_user: false`; role change keeps the flag both ways; designate-twice and remove-when-undesignated are 200 no-ops returning the same state.
- **AC-2**: editor (no `member:update`) POSTs both routes → 403 `code == "permission_missing"`, flag unchanged in `GET /members`.
- **AC-3**: custom `message:create`-only caller lists → only designated **active** members, exact key set `{id, display_name, avatar_url}` (no email/role/status), order by display name then id (seed names to force a tie), suspended/invited designated excluded, empty `[]` when none; `member:read`-only custom caller → 403; non-member/suspended caller → 403 with no member data.
- **AC-4**: `message:create`-only caller creates conversation with designated participant → 201, participant set correct, creator herself listed in `participant_user_ids` does not count as other.
- **AC-5**: same caller → non-designated active target: 403 `permission_missing` and conversation count unchanged (`GET /conversations` total); mixed `[designated, non-designated]` → 403, nothing created; unknown id and invited/suspended id → existing 400 `conversation_participant_not_member` (pins FR-015 order — active validation first).
- **AC-6**: editor (holds `member:read`) lists all members as before, each entry now with correct `is_support_user`; editor creates conversation with a non-designated active member → 201 as before.
- **AC-7**: participant without `member:read` in an existing conversation can still `GET` it and `POST` a message after the other participant is undesignated; invited/suspended target → designate 409 and conversation-participant 400 (existing path).
- **AC-8**: designate → suspend target (via `POST /members/{id}/suspend`): absent from listing, undesignation while suspended succeeds, reactivate → listed again with flag retained if not removed; remove member (`DELETE /members/{id}`) + rejoin via fresh invite → starts undesignated.
- **AC-9**: service-direct with `RecordingBus`: designate emits exactly one `member.support_designated` audit with workspace/actor/resource membership/`details.user_id`+`is_support_user`; removal emits `member.support_undesignated`; repeat no-ops, non-active designate (409) and cross-workspace target (404) emit nothing; HTTP listing and refused initiation emit no designation audit.
- **AC-10**: API key with `member:update` designates/removes (audit actor = key owner, asserted on the persisted `AuditLogEntry` row); key without it → 403 even though owner could; key with `message:create` only lists and initiates-to-designated, refused to non-designated; key with `member:read` only → listing 403, initiation to anyone 201; owner-role never consulted (key minted by owner with narrow list still refused).
- **AC-11**: designate/undesignate/listing responses contain no category/purpose key (exact key-set assertions above double-cover this).

**Smoke test**: the new tests run the real ASGI app (`LifespanManager`, `conftest.py:176-191`); plus import check `cd apps/api && uv run python -c "from src.main import app"`. Quality gate (Polish): `make api-lint` (`Makefile:198-199`), targeted pytest then `make api-test` (`Makefile:195-196`; CI form `cd apps/api && uv run pytest -q --tb=short -p no:cacheprovider`, `.github/workflows/ci.yml` api-test job), `make db-check` (`Makefile:145-146`, ci.yml `db-check` job `:96-107`), and `tests/test_error_codes.py` for the new code row.

## Risks

- **Participant-add residual (spec-accepted)**: `PATCH /conversations/{id}/participants` (`routes/conversations.py:231-240`, `require_permission(MESSAGE_UPDATE)`) → `set_participants` (`services/conversations.py:823-854`) only checks active membership. A participant holding `message:update` without `member:read` (custom role) can add a non-designated user to an *existing* conversation, bypassing initiation restriction in spirit. Spec Out of Scope explicitly keeps this path's rules, so: no task, named here only. Revisit if #2007's Support section assumes otherwise.
- **`_require_manager` divergence**: suspend/reactivate/`set_member_role` additionally require owner/admin role names in the service layer. This plan follows FR-006's permission-only wording instead; if the reviewer wants manager parity, AC-1's custom-role test is the pin to revisit — but that would contradict "a user holding `member:update` can designate".
- **CONV-API-02 deviation** (listing): no `parse_query`/`apply_query`, fixed server order per FR-014 — same shape as the conversations-list known deviation. `X-Total-Count` is set so simple-rest consumers still work.
- **Session `message:create` asymmetry (pre-existing, spec-accepted)**: conversation creation checks `message:create` for API keys only (`require_key_permission`); a session caller without `message:create` can still create (now subject to the designation rule), while the new listing requires session `message:create`. Spec Assumptions state this is unchanged; not widened here.
- **Migration on populated DBs**: forgetting `server_default=sa.false()` fails against existing rows (NOT NULL add). Mitigated by the explicit review step + `make db-check`; note `db-check` does not compare server defaults (`scripts/db-check.sh:29-31`), so the eyeball check is load-bearing.
- **Display-name sort collation**: Python string sort is codepoint order, which can differ from DB collation for accented names; acceptable — spec requires stable, and the shown name is the sort key.

## Rollback

1. **Code**: revert the PR (or the individual commits). Old code ignores the column; `GET /members` simply stops returning `is_support_user` (additive field, safe for clients).
2. **Schema**: `cd apps/api && uv run alembic downgrade -1` on the template branch (downgrade drops `is_support_user`) — or downgrade to `20261212200417`. Data loss on rollback: all designation flags are cleared; re-applying the migration restores the column defaulting to undesignated, so an admin must re-designate. No other data is touched.
3. **Verify after rollback**: `make db-check` (heads + autogenerate-empty) and `make api-test`.
