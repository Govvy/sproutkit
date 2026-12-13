# Checklist: #1951 plan quality

- [x] CHK001 Is AC-1 measurable? Yes: `make db-check` passes and the revision downgrades and upgrades on scratch SQLite and Postgres.
- [x] CHK002 Is AC-2 measurable? Yes: editor and viewer `PATCH` returns 403 and a re-read shows the old value; admin returns 200.
- [x] CHK003 Is AC-3 measurable? Yes: listed bad values return 422; string values carry `detail[0].type == "unsupported_locale"`.
- [x] CHK004 Does every FR have a task? FR-001→T003, FR-002→T004/T010, FR-003→T005/T007, FR-004→T001/T007, FR-005→T002/T005, FR-006→T008, FR-007→T006, FR-008→T002.
- [x] CHK005 Is the permission new? No: `WORKSPACE_UPDATE` already guards `PATCH /workspaces/{id}` (`apps/api/src/api/routes/workspaces.py`), and owner/admin hold it per `docs/FEATURE_FLAGS.md`.
- [x] CHK006 Does an omitted field clear the value? No: the route reads `model_fields_set`, the same exclude-unset approach `apps/api/src/api/routes/profiles.py` uses.
- [x] CHK007 Is the API change additive? Yes: one optional request field and one response field (CONV-API-01).
- [x] CHK008 Are named files confirmed? Yes via `ls`/`grep`: `src/models/workspace.py`, `src/schemas/api.py` (`WorkspaceUpdate`), `src/api/routes/workspaces.py` (`update_workspace`), `src/services/workspaces.py` (`update_workspace`), `src/services/serializers.py` (`workspace_to_dict`), `tests/test_workspaces.py`.
- [x] CHK009 Is out-of-scope respected? Yes: no web, no locale resolution, no change to the shared 403 body.
- [x] CHK010 Is the quality gate named with its source? Yes: `make api-lint`, `make api-test`, `make db-check` from `Makefile` and `.github/workflows/ci.yml`.
