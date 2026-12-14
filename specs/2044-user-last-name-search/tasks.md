# Tasks: Search users by last name (#2044)

## Phase 1 — Setup and tests first

- [x] T001 [AC-1][AC-2] apps/api/tests/test_admin.py — add `test_admin_user_search_by_last_name`: user registered via `register_user_with_names` with distinct first/last names is returned by full last name and by a partial differently-cased fragment on `GET /admin/users?search=`
- [x] T002 [AC-4][AC-6][AC-7] apps/api/tests/test_admin.py — add admin search-semantics test: two terms (first + last name) return the user and a non-matching second term excludes them; user with profile row deleted (`delete(UserProfile)` via `SessionFactory`, pattern `test_profiles.py:72`) still found once by email/display name; term matching several fields returns and counts the user once (`X-Total-Count`)
- [x] T003 [AC-3][AC-5] apps/api/tests/test_admin.py — extend `test_admin_user_lookup_and_disable` (lines 43-51): first-name and email-fragment searches still return the user; `search=%` still returns `[]`
- [x] T004 [AC-10][AC-11] apps/api/tests/test_admin.py — extend `test_admin_audit_cross_workspace` (lines 225-246): actor registered with a distinct last name is found by `q=<last name>` on both `GET /audit` and `GET /admin/audit` with matching totals; keep the existing no-match `[]` / total `0` assertions. PC-1: `user.register` rows have `workspace_id=None`, so the actor must also create a workspace (`workspace.created`, waited on via `wait_for_audit_action`) for AC-10 to have a workspace-scoped row
- [x] T005 [P][AC-8][AC-9] apps/api/tests/test_workspace_search_export.py — add conversation-list test beside `test_conversation_list_escapes_like_wildcards`: other participant (distinct names via `register_user_with_names`) found by full last name via `GET /conversations?q=`; title/preview-only match still returns the conversation
- [x] T006 [AC-12] apps/api/tests/test_workspace_search_export.py — add people-search regression test near `test_search_finds_workspace_content`: `GET /workspaces/search?q=<last name>` still returns the member (no implementation change in `search_export.py`)

## Phase 2 — Implementation

- [x] T007 [AC-1][AC-2][AC-3][AC-4][AC-5][AC-6][AC-7] apps/api/src/api/routes/admin.py — `list_users`: outer-join `UserProfile` on `UserProfile.user_id == User.id`; add `first_name`/`last_name` ilike clauses (existing `escape_like(term)`, `escape="\\"`) to the per-term `or_`; keep AND-of-terms and count subquery
- [x] T008 [AC-11] apps/api/src/api/routes/admin.py — `list_all_audit_logs`: add `UserProfile.first_name`/`last_name` ilike clauses to the existing `clauses` list (profile already outer-joined); keep unescaped `like`
- [x] T009 [P][AC-10] apps/api/src/api/routes/audit.py — `list_audit_logs`: add `UserProfile.first_name`/`last_name` ilike clauses to the existing `clauses` list (profile already outer-joined); keep unescaped `like` and UUID-guarded id clauses
- [x] T010 [P][AC-8][AC-9] apps/api/src/services/conversations.py — `list_conversations` participant subquery: outer-join `UserProfile` on `UserProfile.user_id == User.id`; add `first_name`/`last_name` ilike clauses with the existing escaped `q_ilike`; keep `participant_type == "user"` filter

## Phase 3 — Polish

- [x] T011 [polish] apps/api/tests/test_admin.py — smoke run: `cd apps/api && uv run --extra dev pytest tests/test_admin.py -q`
- [x] T012 [polish] Makefile — quality gate: `make api-lint`, then `make api-test` (full suite at build verify)
- [x] T013 [polish] apps/api/src/api/routes/admin.py — review `git diff`: changes limited to the three implementation files and the two test files; no change to `search_export.py`; every changed tracked file ends with a newline
