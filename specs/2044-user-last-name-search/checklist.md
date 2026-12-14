# Checklist: Search users by last name (#2044)

- [x] CHK001 Is every acceptance criterion measurable as stated (a search term entered, an observable result set and count)? AC-1..AC-12 each name a query and an expected returned set/total.
- [x] CHK002 Does every FR have at least one AC and every AC at least one task? FR-001..FR-008 map to AC-1..AC-12 in the spec; T001-T010 cover all twelve ACs, T011-T013 are polish.
- [x] CHK003 Are all files and functions named in the plan confirmed to exist? `list_users`/`list_all_audit_logs` (`admin.py:60,224`), `list_audit_logs` (`audit.py:57`), `list_conversations` (`conversations.py:618`), `search` people search (`search_export.py:263`), `UserProfile` (`user_profile.py:11`), `User` (`workspace.py:19`), test functions and helpers (`test_admin.py:39,196`, `test_workspace_search_export.py:120,211`, `conftest.py:225`, `test_profiles.py:72`) all verified by grep/read.
- [x] CHK004 Does the plan change any requirement, data, or API contract? No — data/contract section states None; params, responses, and `X-Total-Count` semantics are preserved (CONV-API-02).
- [x] CHK005 Are the spec clarifications preserved per surface? Escaping unchanged per surface (escaped on admin user list and conversation list, unescaped on both audit logs), AND-of-terms on the admin list, count-once totals, substring matching within a single field.
- [x] CHK006 Are edge cases handled? No-profile and empty-last-name users stay findable (outer joins); non-user conversation participants stay unsearchable (`participant_type == "user"` kept); non-UUID audit terms keep the guarded path; empty terms keep current behaviour (no new handling).
- [x] CHK007 Are out-of-scope surfaces excluded? No search added to member/support-user lists; `search_export.py` unchanged; display-name formation untouched.
- [x] CHK008 Is the duplicate-row risk addressed with evidence? `UserProfile.user_id` is the primary key, so the join is at most one-to-one; AC-6/AC-7 tests assert count-once regardless.
- [x] CHK009 Are CONV IDs and deviations named? CONV-API-02 (list contract preserved), CONV-AUTH-02 (superuser guards unchanged), CONV-DATA-05 (no new commit in routes; conversation logic stays in the service); no new deviation.
- [x] CHK010 Is there a tests-first order, a smallest smoke run, and a sourced quality gate? Phase 1 precedes implementation; smoke is one targeted pytest file; gate is `make api-lint` + `make api-test` from the Makefile.
- [x] CHK011 Is rollback safe? Single-commit revert on `dev`; no migration or persisted-data change to undo.
- [x] CHK012 Is the size recommendation stated without editing labels? Plan Approach recommends `size:m` with reasoning and leaves the label to the orchestrator.
