# Plan: CONV-CFG-02 settings-vs-template check (#1827)

Spec: `specs/1827-settings-env-check/spec.md` (Status: Clarified; requirements taken from the spec, not re-derived from the issue description).

## Approach

Add a standalone check script `scripts/check-settings-env.sh` following the existing
`scripts/check-label-contract.sh` pattern (`set -euo pipefail`, `cd` to repo root,
collect failures, `exit $fail`), wired into `make` and an always-on CI job.
On the same branch, add the two missing integer tunables to `apps/api/.env.example`
with comments and delete the CONV-CFG-02 Known deviations row.

Why standalone instead of extending `check-conventions.sh`: that script does not exist
yet (`ls scripts/check-conventions*` finds nothing; it belongs to parent issue #1822,
which is still open). Depending on it would couple this issue to #1822's landing order.
The spec's clarification explicitly leaves placement to the plan stage, and the repo's
existing pattern is one script per check plus a `make` target plus a CI job
(`check-label-contract.sh` + `make label-contract`, `db-check.sh` + `make db-check`).

The check implements the exact command already documented as the CONV-CFG-02 Check in
`docs/architecture/CONVENTIONS.md:322`: extract 4-space-indented `name:` fields from
`apps/api/src/settings.py`, uppercase them, require a `^#? *NAME=` line in
`apps/api/.env.example`. Commented-out entries count as present via the `#?` in the
regex, so secret hygiene and completeness do not conflict. The check is one-directional:
stale template entries are not failures.

Secret check (required by the issue): neither tunable is a secret. Both are plain
integer rate-limit budgets (`int = 20` / `int = 300`, `settings.py:128-129`) with
non-secret defaults, sitting next to plain-value neighbours in the template
(`AUTH_REGISTER_RATE_LIMIT_*`, `.env.example:25-26`). Their template lines use active
values, matching the surrounding style, as the spec's Clarifications already record.

## Files to change

- `scripts/check-settings-env.sh` (new): the check. Follows `check-label-contract.sh`
  conventions. Prints `missing <NAME>` per absent setting to stdout, silent on clean,
  exits non-zero iff any missing.
- `Makefile`: new target (e.g. `settings-env`) running the script, placed next to the
  `label-contract` target; add to `.PHONY`.
- `.github/workflows/ci.yml`: new always-on job running the script (no
  `vars.FLEET_WORKFLOWS` gate — this is a template quality gate like `db-check` and
  `trailing-newline`, not a fleet workflow).
- `apps/api/.env.example`: two active lines with one comment each, placed with the
  neighbouring rate-limit entries (after `AUTH_REGISTER_RATE_LIMIT_WINDOW_SECONDS`,
  before `FERNET_KEYS`):
  `# Coarse per-IP budget on mail-triggering auth routes (register, forgot-password, resend-verification); see settings.py and #1346.`
  `AUTH_IP_MAIL_MAX_ATTEMPTS=20`
  `AUTH_IP_MAIL_WINDOW_SECONDS=300`
  Exact comment wording chosen at build time from `settings.py:121-127`; values mirror
  the field defaults (20/300).
- `docs/architecture/CONVENTIONS.md`: delete the CONV-CFG-02 row from Known deviations
  (`:345`); update the `#1827` row in CI check candidates (`:367`) to reflect that the
  script now exists.

## Data and contract changes

None. No runtime change, no new capability, no schema/migration/dependency change.
Only a CI shell script, CI/Makefile wiring, two template lines, and doc-row removal.
`.env.example` is a documentation template; active values there change no default
(the application still reads real env vars with the same defaults).

## Test plan

Tests to write first (before the fix, per AC — all are shell-level, no new test files;
the repo has no shell-test harness for check scripts besides the `*.test.sh` self-tests,
and adding one is out of scope for a 10-line grep loop):

1. Reproduce (AC-2): run the issue's one-liner on the untouched tree; expect exactly
   `missing AUTH_IP_MAIL_MAX_ATTEMPTS` and `missing AUTH_IP_MAIL_WINDOW_SECONDS`.
2. Post-fix clean run (AC-1): run the new script; expect no output, exit 0.
3. Negative probe (AC-2): temporarily append a synthetic field (e.g.
   `    probe_field_xyz: int = 1`) to `settings.py`, run the script, expect
   `missing PROBE_FIELD_XYZ` and non-zero exit; revert.
4. Commented-entry probe (AC-3): temporarily comment out one template line
   (`#AUTH_IP_MAIL_MAX_ATTEMPTS=20`), run the script, expect pass; revert.
5. Record checks (AC-4, AC-5): grep the template for both names with preceding
   comments; grep CONVENTIONS.md confirms no `CONV-CFG-02` deviations row.
6. Wiring check (AC-6): `make <target>` passes; CI job definition present and
   ungated (fleet-gated jobs use `if: vars.FLEET_WORKFLOWS == 'true'`; this one must not).
7. Smoke test: `make db-check` (touches settings/template adjacency? no — the smallest
   real run of affected behaviour is the check script itself via its make target;
   additionally `cd apps/api && uv run pytest -q --tb=short -p no:cacheprovider`
   confirms no runtime impact, since `settings.py` is imported by many modules).

Quality gate (sources: AGENTS.md enforced-rules table, `Makefile` targets, `ci.yml` jobs):
`make api-lint` (`ruff check`, `ruff format --check`), `make api-test` (pytest),
`make db-check` (models match migrations — untouched, must stay green),
trailing-newline on edited files. Web jobs are unaffected (no web files touched).

## Risks

- Field-extraction regex drift: a future setting style (e.g. indented differently,
  annotated without colon) would be silently unchecked. Mitigated by keeping the exact
  regex the rule documents, and the edge cases (Field() lines, Enum-typed fields,
  `bool | None`) already match `^    [a-z_0-9]+ *:` as verified (49 fields today).
- Duplicate CI coverage once #1822 lands `make conventions-check`: the new script stays
  valid as the implementation of the CONV-CFG-02 row; a later PR can call it from the
  aggregate target.
- Comment wording in `.env.example` is build-time prose, not spec'd; risk is negligible
  (template comments are not machine-checked).

## Rollback

Revert the branch (single PR): delete the script, Makefile target, and CI job; remove
the two template lines; restore the Known deviations row. No data migration involved;
reverting the template cannot break deployed environments (defaults unchanged).
