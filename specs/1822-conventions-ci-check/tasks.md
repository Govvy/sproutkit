# Tasks: `make conventions-check` (issue #1822)

## Phase 1 — Setup and baseline

- [ ] T001 [AC-1] repo root — record the baseline: run each of the six greps from the issue Change table (with the DATA-06 pattern corrected to single-pipe `os\.environ|os\.getenv`, see plan.md) and confirm exactly the three known matches (`services/conversations.py:746`, `db/embedded.py:25`, `extensions.py:30`) and nothing else.

## Phase 2 — Implementation

- [ ] T002 [AC-1, AC-2, AC-3] `scripts/check-conventions.sh` (new, `chmod +x`, trailing newline) — six rule checks with a location-keyed (`file:line`) allowlist for the three known lines; `PASS: ...` + exit 0 on clean, `FAIL: <RULE-ID> <file:line>` + exit non-zero otherwise; runs from the repo root.
- [ ] T003 [P] [AC-1] `Makefile` — `.PHONY` entry, help line, and `conventions-check` target beside `db-check` invoking `./scripts/check-conventions.sh`.
- [ ] T004 [P] [AC-4] `.github/workflows/ci.yml` — `conventions-check` job beside `db-check` on the same pull-request events (checkout + `make conventions-check`, no uv setup).
- [ ] T005 [P] [AC-5] `docs/architecture/CONVENTIONS.md` — add the `CONV-DATA-06` Known deviations row (both allowlisted lines); mark the `CONV-EVT-02, 05, 06` candidate row implemented; mark the `CONV-DATA-03, 04, 06` row implemented for DATA-04/DATA-06 only with DATA-03 pending #1828; update the candidates header.

## Phase 3 — Polish (verify, smoke, gate)

- [ ] T006 [AC-2] repo root — plant-and-revert matrix: one violation per covered rule (string subject, concatenated subject, `import nats`, `.subscribe(`, `utcnow()`, `os.getenv`); each must turn `make conventions-check` red and name the rule ID; revert all plants.
- [ ] T007 [AC-3] repo root — move-allowlist check: duplicate an allowlisted line at a new location (scratch file, then delete) and confirm the check fails with the rule ID.
- [ ] T008 [AC-1, AC-6] repo root — smoke test and quality gate: `bash -n scripts/check-conventions.sh`, `make conventions-check` exits 0 on the clean tree, and `git status --short` shows only the four intended files (no runtime/config/migration change).
