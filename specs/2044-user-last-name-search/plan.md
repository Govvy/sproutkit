# Plan: Search users by last name (#2044)

**Issue**: #2044 **Spec**: `specs/2044-user-last-name-search/spec.md` **Areas**: api-http (`.agents/areas/api-http.md` present; `.agents/areas/api-domain.md` read for the services/models side)
**CONV IDs touched**: CONV-API-02, CONV-AUTH-02, CONV-DATA-05 (see Approach). No new deviation.

## Approach

Root cause (verified in spec): `format_display_name` in `apps/api/src/services/profile_helpers.py:19-29` renders "First L.", so a full last-name substring cannot match `User.display_name`. Stored first/last names live on `UserProfile` (`apps/api/src/models/user_profile.py:11-18`; `user_id` is the primary key, `first_name`/`last_name` nullable `String(100)`).

Fix pattern, copied from the already-correct workspace people search in `apps/api/src/services/search_export.py:263-275` (`ConversationService`/`SearchExportService.search`): outer-join `UserProfile` on `UserProfile.user_id == User.id` and add `UserProfile.first_name.ilike(...)` / `UserProfile.last_name.ilike(...)` to the existing OR group of each in-scope search. Per surface:

1. **Admin user list** — `list_users` in `apps/api/src/api/routes/admin.py:60-99`. Currently `select(User)` (line 66) with a per-term loop (lines 85-92) matching only `User.email` / `User.display_name`, each term's clause ANDed with the others. Add `.outerjoin(UserProfile, UserProfile.user_id == User.id)` to the base statement (before `apply_query`, which stays on `User` sortable/filterable whitelists) and add the two profile-name clauses, with the existing `escape_like(term)` + `escape="\\"` treatment, inside the same `or_(...)`. AND-of-terms, the `func.count()` subquery total (line 93), and `X-Total-Count` are unchanged (CONV-API-02). Outer join keeps users with no profile row findable by email/display name (FR-006).
2. **Deployment-wide audit log** — `list_all_audit_logs` in `apps/api/src/api/routes/admin.py:224-271`. Profile is already outer-joined (line 233) for output; add `UserProfile.first_name` / `last_name` clauses to the existing `clauses` list (lines 252-257). Keep the current unescaped `like = f"%{q}%"` (line 251) — do not introduce `escape_like` here (spec clarification 4 / Out of Scope).
3. **Workspace audit log** — `list_audit_logs` in `apps/api/src/api/routes/audit.py:57-103`. Profile already outer-joined (line 67); add the same two clauses to `clauses` (lines 86-90), keeping the unescaped `like` (line 85).
4. **Conversation list participant search** — `ConversationService.list_conversations` in `apps/api/src/services/conversations.py:618-671`. The participant subquery (lines 656-664) joins `User` on `User.id == ConversationParticipant.user_id` and matches `User.display_name` only. Add `.outerjoin(UserProfile, UserProfile.user_id == User.id)` to that subquery and add first/last-name clauses using the existing escaped `q_ilike` (line 654, `escape_like` + `escape="\\"`). The `participant_type == "user"` filter (line 660) stays, so non-user participants do not become name-searchable (spec Edge Cases). This service keeps query-building in the service layer (CONV-DATA-05); the route's own CONV-API-02 deviation (no `apply_query`, Known deviations) is untouched.

No new search surface is added: member list and support-user list stay as-is (Out of Scope). `search_export.py` people search needs no change (FR-008; regression-guarded by AC-12).

### Size recommendation (note for orchestrator — labels are not edited by this plan)

Recommend **`size:m`** over triage `size:s`. Triage sized one route file plus tests; the spec expands to 4 surfaces in 3 implementation files (`admin.py` two surfaces, `audit.py`, `conversations.py`), two different wildcard treatments to preserve per surface, count-once semantics to prove on the joined admin/audit queries, and a no-profile-row fixture. The pattern per surface is identical, which keeps it below `size:l`, but the surface/test count is the `size:m` shape. `risk:high` stands (CONV-AUTH-02 admin routes); guards are unchanged.

## Files to change

| Path | What |
|---|---|
| `apps/api/src/api/routes/admin.py` | `list_users` (lines 60-99): outer-join `UserProfile`, add first/last clauses to the per-term `or_` with existing `escape_like`. `list_all_audit_logs` (lines 224-271): add first/last clauses to `clauses`; profile join already present; keep unescaped `like`. |
| `apps/api/src/api/routes/audit.py` | `list_audit_logs` (lines 57-103): add first/last clauses to `clauses`; keep unescaped `like` and UUID-guarded id clauses. |
| `apps/api/src/services/conversations.py` | `list_conversations` participant subquery (lines 656-664): outer-join `UserProfile`, add first/last clauses with escaped `q_ilike`. |
| `apps/api/tests/test_admin.py` | Extend `test_admin_user_lookup_and_disable` (search assertions lines 43-51) and `test_admin_audit_cross_workspace` (q assertions lines 225-246); add new test functions for last-name/AND/count-once/no-profile (below). Uses `register_user_with_names` from `tests/conftest.py:225-228`; no-profile rows via `delete(UserProfile)` through `SessionFactory` (pattern at `apps/api/tests/test_profiles.py:72`). |
| `apps/api/tests/test_workspace_search_export.py` | New test next to `test_conversation_list_escapes_like_wildcards` (lines 211-216) for conversation-list-by-participant-last-name; new/extended people-search test for AC-12 near `test_search_finds_workspace_content` (line 120). |

Confirmed, no change: `apps/api/src/services/search_export.py` (`search`, lines 263-275 — the model), `apps/api/src/services/profile_helpers.py` (`escape_like`, `format_display_name`), `apps/api/src/models/user_profile.py`, `apps/api/src/models/workspace.py` (`User`, line 19).

## Data and contract changes

None. No migration (no model change; `UserProfile.first_name`/`last_name` already exist and are nullable), no API shape change (same params `search`/`q`, same array + `X-Total-Count` responses, CONV-API-02 preserved), no new env vars, no dependencies, no web change. No `db.commit()` added (CONV-DATA-05; the Known-deviation `admin.py` commits are untouched).

## Test plan

Tests first (each new/extended test fails before its implementation task). Fixtures: `register_user_with_names(client, email, first_name, last_name)` (`apps/api/tests/conftest.py:225-228`) gives a user whose first and last names are distinct from each other and from the email.

| AC | Test |
|---|---|
| AC-1, AC-2 | New `test_admin_user_search_by_last_name` in `test_admin.py`: full last name, then a partial differently-cased fragment, both return the user via `GET /api/v1/admin/users?search=`. |
| AC-3, AC-5 | Extend `test_admin_user_lookup_and_disable` (`test_admin.py:43-51`): first-name and email-fragment searches still return the user; `search=%` still returns `[]` (literal wildcard). |
| AC-4, AC-6, AC-7 | New test in `test_admin.py`: two `search` terms (first name + last name) return the user, a non-matching second term excludes them; user with profile row deleted is still found once by email/display name; a term matching several fields returns/counts the user once (`X-Total-Count`). |
| AC-8, AC-9 | New test in `test_workspace_search_export.py` beside `test_conversation_list_escapes_like_wildcards`: conversation found by other participant's full last name (participant registered with distinct names); title/preview-only match still returns it. |
| AC-10, AC-11 | Extend `test_admin_audit_cross_workspace` (`test_admin.py:225-246`): actor's full last name as `q` returns entries on `GET /api/v1/audit` (workspace) and `GET /api/v1/admin/audit` (deployment-wide); existing no-match `zzz-no-such-thing` → `[]` / total `0` assertions stay. Actor needs audit rows with the named profile — register actor with distinct names via `register_user_with_names` so `user.register` rows carry it. |
| AC-12 | New/extended test in `test_workspace_search_export.py`: `GET /api/v1/workspaces/search?q=<last name>` still returns the member (no implementation change). |

Smoke test (smallest real run): `cd apps/api && uv run --extra dev pytest tests/test_admin.py -q`

Quality gate at build-verify: `make api-lint` (`ruff check` + `ruff format --check`, Makefile `api-lint` target), targeted pytest files above, then full `make api-test` (Makefile `api-test` target). Tracked `.py`/`.md` files must end with a newline (CI `trailing-newline`).

## Risks

- **Duplicate rows / inflated counts from the new joins.** Mitigated by construction: `UserProfile.user_id` is the primary key (`user_profile.py:14-16`), so at most one profile row joins per user and neither the row set nor the `func.count()` subquery totals can multiply. AC-6/AC-7 tests assert count-once anyway; if a build run shows duplicates (it should not), fix at the shared query, not per test.
- **Audit surfaces currently do not escape wildcards.** Preserved deliberately (spec clarification 4): adding `escape_like` to `audit.py`/`list_all_audit_logs` would silently change existing matching and is out of scope. Admin user list and conversation list keep their existing escaping for the new name clauses.
- **`select(User)` + join in `list_users`**: `apply_query` sortable/filterable whitelists reference `User` columns only; the outer join must not add `UserProfile` columns to result rows (`rows.scalars()` at line 98 returns `User` entities). Build must re-check sort/pagination still behave (covered by existing admin tests).
- **Conversation subquery join key**: existing code joins `User` via `ConversationParticipant.user_id` (nullable column, line 659) while filtering `participant_type == "user"`; the profile outer join keys off `User.id`, so a participant whose `user_id` is null simply matches no name clause, as today for display name.
- **Size label**: plan recommends `size:m` (see Approach); orchestrator owns the label change.

## Rollback

Revert the single squash commit for this change on `dev`. No migration or data change to undo; search behaviour returns to email/display-name-only on the four surfaces.
