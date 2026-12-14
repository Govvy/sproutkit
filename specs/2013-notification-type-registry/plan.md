# Plan — #2013 Register notification types once and list them from the API

Spec: `specs/2013-notification-type-registry/spec.md` (Status: Clarified, commit
`69923452` on `auto/2013`, HEAD confirmed equal to `origin/auto/2013`).
Requirements come from that spec (AC-1..AC-8, FR-001..FR-014 and its
Clarifications). Issue #2013 body AC-1..AC-5 are superseded by the spec's
AC-1..AC-8 where they differ (label strings, delivery gating, endpoint path
and auth are settled in the spec). Conventions touched:
`CONV-API-01` (additive route under `/api/v1`), `CONV-API-02` (bare JSON
array + `X-Total-Count` still set; no `parse_query`/`apply_query`, no pagination
— deviation recorded as DECISIONS D-11 + Known deviations row, tasks T016/T017;
see Risks), `CONV-API-04` (existing route error
shape `422` + code `notification_preference_invalid`, unchanged),
`CONV-AUTH-01`/`CONV-AUTH-03` (no `get_current_workspace_id` on the new
handler; API keys authorized only through `require_key_permission` in
`deps.py`).

## Approach

### Decisions

1. **Registry structure — a live insertion-ordered dict mirroring
   `register_permission`'s semantics.** In
   `apps/api/src/services/notifications.py`, next to the existing constants
   (`DIGEST_TYPE = "*"` :22, `DIGEST_EXCLUDED_TYPES` :23, `CHANNELS` :24,
   `DEFAULT_CHANNEL` :25), replace the `KNOWN_TYPES` tuple (:26-34) with:

   ```python
   NOTIFICATION_TYPES: dict[str, str] = {}

   def register_notification_type(key: str, label: str) -> str:
       existing = NOTIFICATION_TYPES.get(key)
       if existing is not None:
           if existing != label:
               raise ValueError(f"notification type {key} already registered")
           return key
       NOTIFICATION_TYPES[key] = label
       return key
   ```

   This mirrors `register_permission` (`apps/api/src/core/permissions.py:111-138`):
   a dict registry (`PERMISSION_DEFINITIONS: dict[str, dict[str, str]]` :65),
   same-value re-registration is a no-op returning the key (:131-134 opposing
   branch returns `permission`), a conflicting registration raises
   `ValueError(f"permission {permission} already registered")` (:133 — copied
   here as `notification type {key} already registered`), and appends preserve
   declaration order (:135-137; Python dicts preserve insertion order, and the
   no-op branch does not reassign, so position never moves, FR-004).
   Signature differs in shape only as the spec dictates: `(key, label)`
   positional (FR-001), where permissions take keyword `resource`/`action`.
   Return value is the key, as `register_permission` returns the permission.

   Two deliberate departures from the permissions precedent, both required by
   the spec (FR-002):
   - **No snapshot.** Permissions snapshot `TEMPLATE_PERMISSIONS`
     (`permissions.py:105`) before extensions register, so system roles never
     gain extension permissions. Here there is no snapshot copy: the listing
     and `upsert_channels` read `NOTIFICATION_TYPES` at call time, so a type
     registered later in the same process is listed and writable (AC-6).
   - **No parallel lists.** Permissions append to `ALL_PERMISSIONS` and
     `ALL_PERMISSIONS_INCLUDING_KEY_ONLY` (:136-137) because roles and key
     validation consult different views. Notification types have one view, so
     the single dict is the only structure; membership, label lookup and
     ordering all come from it.

2. **Registration call sites — five module-level calls at import time.**
   Immediately after the function, in the exact FR-006 order, each declared
   once through the registry:

   ```python
   register_notification_type("workspace_invitation", "Workspace invitations")
   register_notification_type("member_joined", "New members")
   register_notification_type("member_role_changed", "Role changes")
   register_notification_type("member_removed", "Removed members")
   register_notification_type("conversation_message", "Conversation message")
   ```

   The first four labels are verbatim from
   `apps/web/src/hooks/useNotificationPreferences.ts:22-39`
   (`NOTIFICATION_TYPE_META` titles at :24/:28/:32/:36).
   `conversation_message` is registered with an explicit call, not via
   `*DIGEST_EXCLUDED_TYPES` unpacking (the old tuple at :33), because a label
   is now required per type. `DIGEST_EXCLUDED_TYPES = ("conversation_message",)`
   (:23) stays unchanged as a separate constant: its only other use is the
   digest job's exclusion filter (`apps/api/src/jobs/builtin.py:152,180`),
   and the registry must not consult it (digest exclusion is not
   registration). `KNOWN_TYPES` is deleted; a repo-wide grep confirms its
   only references are the definition (:28), the `upsert_channels` check
   (:569) and two route comments (`routes/notifications.py:130`,
   `routes/profiles.py:206`), both updated to name the registry.

3. **Sole consultation on preference writes — one line in `upsert_channels`.**
   `NotificationService.upsert_channels` (`services/notifications.py:562-589`)
   changes exactly `if type not in KNOWN_TYPES:` (:569) to
   `if type not in NOTIFICATION_TYPES:`. Error behaviour is unchanged: type
   is checked before channel (:569-572), raising
   `ValueError(f"unknown type {type!r}")` then
   `ValueError(f"invalid channel {channel!r}")`. The `*` sentinel is
   rejected by the same branch as an unknown type (FR-010, AC-8). Both
   preference-write routes already funnel through this one operation and map
   `ValueError` to `422` with code `notification_preference_invalid`:
   `PUT /notifications/preferences` (`routes/notifications.py:117-138`, catch
   at :129-135) and the other-member twin
   `PUT /users/{user_id}/notification-preferences`
   (`routes/profiles.py:194-214`, catch at :205-211, `upsert_channels` call at
   :204). No route behaviour changes (FR-007, FR-008, FR-014).

4. **Delivery untouched.** The registry is not consulted by
   `deliver_requested` (:244-290, validates only non-empty
   workspace/type/title/source_event_id at :257), `_deliver_one` (:301-397,
   calls `resolve_channel` at :315), `create_many` (:143-167, checks only
   `workspace_id` at :166-167) or `resolve_channel` (:552-560, returns the
   stored channel or `in-app` with no type check). An unregistered type
   still delivers (FR-009, AC-5). Edit placement keeps this clean for
   sibling #2014, which touches the delivery rule: registry hunks sit in the
   constants block (:22-34), the only other service hunk is the one-line
   check at :569, and the delivery section (:244-397 plus
   `resolve_channel` :552-560) is not edited.

5. **Listing handler — same auth chain as `GET /preferences`, no workspace
   dependency, no DB.** Add to `apps/api/src/api/routes/notifications.py`
   (router prefix `/notifications` :31), directly after `get_preferences`
   (ends :114):

   ```python
   @router.get("/types")
   async def list_notification_types(
       response: Response,
       user=Depends(get_current_user),
       principal=Depends(resolve_auth_principal),
       _=Depends(require_key_permission(NOTIFICATION_READ)),
   ):
       entries = [{"key": key, "label": label} for key, label in NOTIFICATION_TYPES.items()]
       response.headers["X-Total-Count"] = str(len(entries))
       return entries
   ```

   Dependencies are identical to `GET /preferences` (:107-114):
   `get_current_user` (`deps.py:125-128` over `resolve_auth_principal`
   `deps.py:75-122`: 401 `credentials_missing`/`token_invalid` when
   unauthenticated) plus `require_key_permission(NOTIFICATION_READ)`
   (`deps.py:308-354`, `NOTIFICATION_READ = "notification:read"`
   `permissions.py:31`). Inherited API-key behaviour, pinned by tests:
   a session principal passes immediately (`deps.py:323-324`); an API-key
   principal must send `X-Workspace-ID` equal to the key's workspace (400
   `workspace_header_required` / 403 `api_key_wrong_workspace` / 403
   `not_a_member`) and hold `notification:read` or `*` on the key itself
   (403 `permission_missing`, :345-352). The handler itself declares no
   `get_current_workspace_id`, takes no workspace input and no `db`
   dependency — the result is global (FR-013). Response is a bare JSON
   array of fresh `{"key", "label"}` dicts built at call time in
   registration order (FR-012), matching this router's bare-response
   convention (`list_notifications` returns a bare list :92;
   `preferences_response` a bare dict :114). No pagination parameters are
   declared or applied. The handler still sets `X-Total-Count` to
   `str(len(entries))` (same pattern as `members.py:128`; `Response` is
   already imported at `routes/notifications.py:5` and the header is already
   in `expose_headers` at `main.py:202-203`, so no `main.py` change), as in
   the D-10 precedent — bare-array body and no-pagination behaviour are
   unchanged (FR-012/FR-013). Checked against the spec: FR-012/FR-013 and
   AC-4 constrain the body, pagination and workspace scoping and say nothing
   about response headers, so setting `X-Total-Count` does not contradict the
   spec and `spec.md` is unchanged. No new service helper: the handler is a
   list comprehension over the live dict plus the header, so a later
   registration is visible on the next request without any cache to invalidate.

6. **Test isolation for registry mutation — shared snapshot/restore fixture
   in `conftest.py` plus unique keys.** The registry is process-global
   mutable state. Tests that register throwaway types (AC-6) use the
   `notification_types_snapshot` fixture defined in
   `apps/api/tests/conftest.py` (the shared fixtures module, alongside
   `app`/`app_client` at :175/:187 — confirmed present at `69923452`): it
   snapshots `dict(NOTIFICATION_TYPES)` on entry and on teardown does
   `clear()` + `update(snapshot)` (same dict object, original order
   restored). Both `test_notification_preferences.py` and
   `test_profile_update.py` request the fixture by name — pytest supplies
   `conftest.py` fixtures to every test module in the directory without an
   import, so the twin-route test (T008) needs no import or copy. Each such
   test registers a unique key (`zz_throwaway_2013…` namespace). This mirrors
   the permission-registry
   precedent in `test_roles.py:355-384`
   (`test_guarded_permissions_accepts_external_register_permission` removes
   its probe permission from `PERMISSION_DEFINITIONS` and both catalog lists
   in a `finally`), strengthened to a full snapshot because notification
   order is itself under test: without it, a leaked throwaway would break
   the exact-five assertion (AC-2) depending on test order. The AC-7
   subprocess test (below) needs no fixture: a fresh interpreter cannot leak
   into the pytest process.

## Files to change

Confirmed with `ls`/`grep`/`read` at `69923452` (line numbers below).

| File | Change |
|---|---|
| `apps/api/src/services/notifications.py` | Replace `KNOWN_TYPES` (:26-34) with `NOTIFICATION_TYPES` dict + `register_notification_type` + five import-time registration calls (decisions 1-2). `DIGEST_TYPE`/`DIGEST_EXCLUDED_TYPES`/`CHANNELS`/`DEFAULT_CHANNEL` unchanged. `upsert_channels` :569 consults the live dict; error types/messages/order unchanged. Delivery section (:244-397, :552-560) untouched. |
| `apps/api/src/api/routes/notifications.py` | Import `NOTIFICATION_TYPES` (:26 import line area); add `GET /types` handler after `get_preferences` (:114) with the exact deps of `GET /preferences` plus `response: Response`, setting `X-Total-Count=str(len(entries))` (decision 5; `Response` already imported :5, header already exposed `main.py:202-203`). Update stale `KNOWN_TYPES` comment at :130. |
| `apps/api/src/api/routes/profiles.py` | Comment only (:206): `KNOWN_TYPES` → registry wording. Behaviour unchanged; `upsert_channels` call at :204 already shared. |
| `apps/api/tests/test_notification_preferences.py` | Registry unit tests (AC-1, AC-2), endpoint + auth-matrix tests (AC-4), live-registration tests (AC-6), sentinel/preference-shape pins (AC-3 own route, AC-8). Uses the shared `conftest.py` snapshot/restore fixture (decision 6). |
| `apps/api/tests/test_notifications_requested.py` | AC-5 delivery-ungated test reusing `_payload`/`_deliver`/`_rows` (:44-77). |
| `apps/api/tests/test_profile_update.py` | Twin-route throwaway-writable test (AC-3/AC-6 via other-member route), using existing `_add_member` (:46) / `ws_headers` helpers and mirroring :315/:330. Uses the shared `conftest.py` `notification_types_snapshot` fixture by name (no import; decision 6). |
| `apps/api/tests/conftest.py` | Shared `notification_types_snapshot` fixture (decision 6): snapshot `dict(NOTIFICATION_TYPES)`, `clear()` + `update(snapshot)` on teardown. Requested by name from both test modules above; no other `conftest.py` change. |
| `docs/product/DECISIONS.md` | D-11 entry (next ID after D-10) in D-10 format recording the CONV-API-02 deviation for `GET /notifications/types` (task T016). |
| `docs/architecture/CONVENTIONS.md` | Extend the CONV-API-02 Known deviations row (:361, beside the D-10/support-users mention) with the `/notifications/types` deviation citing D-11 (task T017). |

Explicitly not changed: `src/main.py` (`X-Total-Count` already in `expose_headers` :202-203), `core/permissions.py` (mirror reference only),
`api/deps.py`, `api/routes/profiles.py` behaviour (`require_target_profile_update`
guard at `deps.py:510-524` unchanged), schemas, models, migrations, web app
(the #2016 follow-up owns the web switch, spec Out of Scope).

## Data and contract changes

- **No schema change, no migration** (FR-007/edge cases): stored preferences
  already use free-form type strings; `preferences_response`
  (`services/notifications.py:42-49`) enumerates stored rows without any
  registry check, so rows for a later-unregistered type remain readable.
- **New public function** `register_notification_type(key, label) -> str` in
  `services.notifications`, plus the module-level `NOTIFICATION_TYPES` dict
  replacing `KNOWN_TYPES` (internal constant; its only in-repo consumers are
  the two route comments and `upsert_channels`, all in this change).
- **New additive endpoint** `GET /api/v1/notifications/types` (router mounted
  under `/api/v1` per CONV-API-01): bare JSON array of `{"key", "label"}`
  objects in registration order, `X-Total-Count` header set to the entry
  count (already exposed in `main.py:202-203`), no pagination, no workspace
  scoping of the result; authenticated session user, or API key holding
  `notification:read` under the inherited `require_key_permission` rules.
- **Unchanged:** `GET`/`PUT /notifications/preferences` and the
  `/users/{user_id}/notification-preferences` twin keep the
  `{channels, digest_enabled}` shape, the `422` +
  `notification_preference_invalid` mapping for unknown type/invalid
  channel, digest behaviour, and delivery of unregistered types.
- No new dependencies, config or environment variables.

## Test plan

Tests first (red), per AC. Existing behaviour pins that must keep passing
without edit: `test_put_preferences_roundtrip_and_validation`
(invalid channel 422, `test_notification_preferences.py:30-49`),
`twin unknown channel/type 422` (`test_profile_update.py:315-351`,
both routes checked at :344-351), digest tests (:174, :215).

- **AC-1 (registry semantics, unit, no HTTP):** same key+label
  (`member_joined`/`"New members"`) re-registration returns the key, no
  duplicate, order unchanged; same key with a different label raises
  `ValueError` matching `already registered` and the stored label and order
  are unchanged. A throwaway key registered twice under the restore fixture
  yields one entry at its original (last) position.
- **AC-2 (startup registry):** `list(NOTIFICATION_TYPES.items())` equals
  exactly `[("workspace_invitation", "Workspace invitations"),
  ("member_joined", "New members"), ("member_role_changed", "Role changes"),
  ("member_removed", "Removed members"), ("conversation_message",
  "Conversation message")]`; `"*"` absent from the dict. Runs outside the
  mutation fixture (order-sensitivity is the point).
- **AC-3 (preference writes, both routes):** own route — unknown type 422
  with code `notification_preference_invalid` and detail
  `unknown type '<key>'` (pins today's mapping, `routes/notifications.py:129-135`);
  invalid channel 422 (existing test); registered type 200 round-trip
  (existing test). Twin route — existing unknown-type/channel 422 tests
  (:330/:315) plus a new test: throwaway type registered under the shared
  `conftest.py` fixture is writable via `PUT /users/{id}/notification-preferences` (200, and the
  target's own `GET /notifications/preferences` shows the channel, mirroring
  :310-312).
- **AC-4 (endpoint + auth matrix):** session user → 200 bare array equal to
  AC-2 entries, each object with only `key`/`label`, `X-Total-Count`
  header equal to `"5"` (`str(len(entries))`), and no workspace header sent
  (proves no `get_current_workspace_id`); unauthenticated → 401
  `credentials_missing`; API key minted with `notification:read`
  (`POST /api/v1/api-keys`, precedent `test_profile_update.py:515-523`) +
  matching `X-Workspace-ID` → 200; same key without the header → 400
  `workspace_header_required`; key with only `member:read` → 403
  `permission_missing`; key with a foreign workspace header → 403
  `api_key_wrong_workspace`. `?limit=1` still returns all five (no
  pagination applied). Label strings double-checked against
  `useNotificationPreferences.ts:24,28,32,36,43-46` (titles verbatim;
  `"Conversation message"` is the `humanizeType` fallback output).
- **AC-5 (delivery ungated):** in `test_notifications_requested.py`,
  `_deliver(_payload(type="zz_unregistered_2013", user_ids=[new uuid]))`
  creates exactly one row for that type (`_count(user, type)`), while
  `upsert_channels` for the same type raises `ValueError("unknown type …")`.
  Ghost-uuid recipients are the established pattern (:256-260).
- **AC-6 (live registration):** under the shared `conftest.py`
  `notification_types_snapshot` fixture, register a unique
  throwaway key+label; `GET /types` ends with `{"key": …, "label": …}`;
  `PUT /notifications/preferences {"channels": {throwaway: "email"}}` → 200
  and `_prefs` shows it; registering the same key with a different label
  raises `ValueError`. After the test, the fixture restores the dict
  (assert the throwaway key is gone in a follow-up assertion within the
  fixture-using module's AC-2 test ordering, i.e. gate runs files together).
- **AC-7 (import-time declaration by a future service):** subprocess test —
  `subprocess.run([sys.executable, "-c", code], cwd=apps/api)` where `code`
  imports `register_notification_type`/`NOTIFICATION_TYPES`, registers
  `zz_future_service_2013` at top level (simulating a declaring module's
  import) and prints the key list; assert exit 0 and the printed order is
  the five current types plus the new key last. Writability in a fresh
  process is the same call-time consultation proven by AC-6; the subprocess
  proves the import-time half without polluting pytest's registry.
- **AC-8 (shapes + sentinel):** `PUT {"channels": {"*": "email"}}` → 422
  `unknown type '*'` on the own route (existing twin/round-trip tests cover
  the twin); `GET /types` contains no `"*"` entry; existing preference
  shape/digest tests (:23, :30, :174, :215) pass unchanged.

**Smoke test:** the targeted pytest run below drives the full app through
`LifespanManager` + ASGI transport (`tests/conftest.py:176-191`), i.e. a real
app boot with the new route registered; the AC-7 subprocess import is the
import-level smoke (fresh interpreter `import`-time registration).

**Quality gate commands (sources in parentheses):**

- `make api-test` — `cd apps/api && uv run --extra dev pytest`
  (`Makefile:195-196`; CI `api-test` job
  `cd apps/api && uv run pytest -q --tb=short -p no:cacheprovider`,
  `.github/workflows/ci.yml:90`; area checks
  `.agents/areas/api-events.md:27`, `.agents/areas/api-http.md:25`).
  Targeted first: `cd apps/api && uv run pytest tests/test_notification_preferences.py tests/test_notifications_requested.py tests/test_profile_update.py tests/test_roles.py -q -p no:cacheprovider`
  (`test_roles.py` included to prove the mirrored permission registry is
  untouched).
- `make api-lint` — `ruff check . && ruff format --check .`
  (`Makefile:198-199`; CI `api-lint` `ci.yml:30`; areas above).
- `make db-check` (`Makefile:145`, always-on CI job) — must pass unchanged,
  proving no model/migration drift was introduced.

## Risks

- **`conversation_message` label is an agent choice (spec Clarification).**
  The web hook has no hard-coded meta for it: `KNOWN_NOTIFICATION_TYPES`
  (`useNotificationPreferences.ts:9-14`) excludes it and `visibleTypes`
  filters it out (:72); `"Conversation message"` is exactly what
  `humanizeType("conversation_message")` renders today (:43-46). The AC-2
  test pins this string. Sensitivity: when #2016 switches the web UI to
  `GET /types`, the preferences page will receive `conversation_message` as
  a listed type for the first time and must keep filtering it (or accept it
  visibly) — that is out of scope here (spec Out of Scope) but is the one
  place this label choice becomes user-visible. Changing the label later is
  a one-line edit at the registration call plus the AC-2 pin.
- **Registry pollution across tests in one process.** Any test registering a
  type without the restore fixture breaks AC-2's exact-five assertion
  depending on execution order. Mitigation is decision 6 (snapshot/restore +
  unique keys + subprocess for AC-7); implementers must not add a
  non-fixture registration test.
- **CONV-API-02 deviation (D-11 recorded in this PR; maintainer-gated).**
  CONV-API-02 expects list routes to parse/apply a `QuerySpec` with
  `parse_query`/`apply_query`, send `X-Total-Count`, and paginate. `/types`
  is a fixed, tiny, global registry, not a DB collection: FR-012/FR-013
  require a bare `[{key,label}]` array with no pagination and no workspace
  scoping. Following the D-10 precedent for `GET /members/support-users`
  (`DECISIONS.md:160-172`, `CONVENTIONS.md:361`, `members.py:128`), the
  deviation is recorded in this PR — not only here: a new DECISIONS entry
  D-11 (next ID after D-10, D-10 format) naming CONV-API-02 (task T016) and
  a CONV-API-02 Known deviations row extension beside the D-10 row (task
  T017) — and the handler still sets `X-Total-Count` to the entry count
  (decision 5). Per `CONVENTIONS.md:22-25` and ADMISSION §5 item 1, changing
  `DECISIONS.md` needs the maintainer: this plan and the PR-body Conventions
  section name the CONV-API-02 deviation and the D-11 entry explicitly, the
  deviation entry lands in this PR per the D-10 precedent, and the
  maintainer approves it at merge (D-11 `Accepted: pending` until then).
- **API-key callers need `X-Workspace-ID`** (inherited from
  `require_key_permission`, `deps.py:321,326-331`): a valid `notification:read`
  key without the header gets 400, not the listing. Identical to
  `GET /preferences` today, so no behaviour change; pinned in the AC-4 matrix.
  The #2016 web consumer uses a session and is unaffected.
- **Deleting `KNOWN_TYPES`** breaks any out-of-repo/downstream-project import
  of it. In-repo grep shows no other consumer (definition, :569, two
  comments). Accepted per spec FR-001 (single live registry); downstream
  projects are template-derived and rebase.
- **Sibling #2014 (delivery rule).** Keep hunks disjoint as in decision 4:
  constants block and :569 only in the service. `upsert_channels` (:562-589)
  sits directly below `resolve_channel` (:552-560); do not refactor either.

## Rollback

Revert the implementation commit(s): `KNOWN_TYPES` tuple is restored at
`services/notifications.py:28-34`, `upsert_channels` :569 repoints to it,
the two route comments revert, and `GET /notifications/types` disappears.
The endpoint is additive and the web UI does not consume it yet (#2016 is a
follow-up), so removal breaks no client. No migration to reverse and no
data cleanup: preference rows written for throwaway types are inert —
delivery never consulted the registry, and `preferences_response` lists
stored rows regardless of registration, so such rows stay readable and
simply become unwritable again.
