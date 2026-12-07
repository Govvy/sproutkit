# Tasks: CONV-CFG-02 settings-vs-template check (#1827)

## Phase 1 — Setup and reproduction

- [ ] T001 [AC-2] `scripts/check-settings-env.sh` — run the issue's one-liner on the untouched tree; confirm output is exactly three lines (`missing EXTENSION_MODULES`, `missing AUTH_IP_MAIL_MAX_ATTEMPTS`, `missing AUTH_IP_MAIL_WINDOW_SECONDS`)
- [ ] T002 [AC-1] `apps/api/.env.example` — confirm all three names absent (`grep -n -i "extension\|AUTH_IP_MAIL"` finds nothing) and note neighbour style at `AUTH_REGISTER_RATE_LIMIT_*` lines for the fix

## Phase 2 — Implementation

- [ ] T003 [P] [AC-1, AC-2, AC-3] `scripts/check-settings-env.sh` — create the check script on the `check-label-contract.sh` pattern (shebang, `set -euo pipefail`, `cd` to repo root, field extraction + `^#? *NAME=` lookup, `missing <NAME>` per gap, silent clean run, non-zero exit on gaps)
- [ ] T004 [P] [AC-4] `apps/api/.env.example` — add all three missing entries, each with its own preceding comment line and active values mirroring the field defaults (`AUTH_IP_MAIL_MAX_ATTEMPTS=20`, `AUTH_IP_MAIL_WINDOW_SECONDS=300` with the neighbouring rate-limit entries; `EXTENSION_MODULES=src.project`)
- [ ] T005 [P] [AC-5] `docs/architecture/CONVENTIONS.md` — remove the CONV-CFG-02 Known deviations row and update the `#1827` CI-check-candidates row to reflect the script exists
- [ ] T006 [AC-6] `Makefile`, `.github/workflows/ci.yml` — add a `make` target (next to `label-contract`, in `.PHONY`) and an always-on CI job (no `FLEET_WORKFLOWS` gate) running the script

## Phase 3 — Polish (verification, smoke, quality gate)

- [ ] T007 [AC-1, AC-2, AC-3] `scripts/check-settings-env.sh` — verify: clean run prints nothing and exits 0; synthetic field without template entry prints `missing <NAME>` and exits non-zero; commented-out entry counts as present; leading-whitespace `#` comment variant counts as present; stale template entry with no setting causes no failure (temporary probes, reverted after)
- [ ] T008 [AC-4, AC-5, AC-6] `apps/api/.env.example`, `docs/architecture/CONVENTIONS.md`, `.github/workflows/ci.yml` — verify all three template entries present, each immediately preceded by a `#` comment line; no CONV-CFG-02 deviations row; `make <target>` passes and CI job is ungated
- [ ] T009 polish `Makefile`, `scripts/check-settings-env.sh` — run the quality gate (`make api-lint`, `make api-test`, `make db-check`, trailing-newline on edited files) and confirm `git status --short` shows only the intended build files
