# Plan: `make conventions-check` for the six greppable CONV rules (issue #1822)

Source: `spec.md` (Status: Clarified) plus the repository owner's answers on
2026-12-04 (two `os.environ` allowlist lines, DATA-03 out of scope to #1828,
DATA candidate row marked partial). No requirements changed by this plan.

## Approach

Add a pure-grep check script, wire it into `make` and `ci.yml`, and flip the
docs rows. No runtime, config-default, or migration change (check-only).

- New executable `scripts/check-conventions.sh`, run from the repo root like
  `scripts/db-check.sh`: one grep per covered rule, an allowlist of exact
  `file:line` entries for the three pre-existing matches, `PASS: ...` and
  exit 0 on success, `FAIL: <RULE-ID> <file:line>` and exit non-zero on any
  non-allowlisted match. Location-keyed allowlist (exact `grep -n` line
  compared against `path:line:`), so a moved line stops matching and fails
  instead of staying silently allowlisted.
- `Makefile`: `conventions-check` target beside `db-check`, `.PHONY` entry,
  one help line.
- `.github/workflows/ci.yml`: `conventions-check` job beside `db-check` on
  the same pull-request events. Pure grep, so checkout + `make` only, no
  `setup-uv`/`uv sync` step.
- `docs/architecture/CONVENTIONS.md`: add the missing `CONV-DATA-06` Known
  deviations row (both lines), mark the `CONV-EVT-02, 05, 06` candidate row
  implemented, mark the `CONV-DATA-03, 04, 06` row implemented only for
  DATA-04/DATA-06 with DATA-03 pending #1828, and update the "None of these
  is implemented" header.

Design correction the implementer must apply (verified by hand on this
branch): the issue's DATA-06 pattern `grep -rnE "os\.environ\|os\.getenv"`
uses `\|`, which under `-E` matches a literal pipe and returns nothing. The
script must use single-pipe alternation `grep -rnE "os\.environ|os\.getenv"`,
which returns exactly the two allowlisted lines (`db/embedded.py:25`,
`extensions.py:30`). Baseline verified: EVT-02 concat hits only
`services/conversations.py:746`; the string-subject `-P` grep, EVT-05,
EVT-06, and DATA-04 greps all return nothing today; `grep -P` works here and
on ubuntu-latest (GNU grep) used by CI.

## Files to change

- `scripts/check-conventions.sh` (new, executable): six rule checks +
  location-keyed allowlist for the three known lines. Prints
  `PASS: conventions are clean` on success; on failure prints
  `FAIL: <RULE-ID> <file:line>` per offending line.
- `Makefile`: `.PHONY` line 6 (append `conventions-check`), help text near
  line 38, target block beside `db-check` (line 142).
- `.github/workflows/ci.yml`: `conventions-check` job beside the `db-check`
  job (checkout + `make conventions-check`).
- `docs/architecture/CONVENTIONS.md`: Known deviations table (add
  `CONV-DATA-06` row), CI check candidates table (EVT row implemented; DATA
  row partial with DATA-03 pending #1828), candidates header sentence.

## Data and contract changes

None. No public interface, schema, persisted data, config default,
dependency, or migration changes. The script reads the tree and exits.

## Test plan (tests first where the repo allows)

The repo has no committed test harness for check scripts that fits here
(`db-check.test.sh` stubs `uv`; this script needs real `grep -P` semantics,
so hand verification on the branch is the test, as the issue prescribes):

- Per AC-2, before/after wiring: plant one violation per rule and confirm red
  + rule ID: string subject (`publish_event(bus, "x.y")`), concatenated
  subject (`Subjects.X + ".y"` in a scratch file), `import nats` outside
  `events/`, `.subscribe(` outside `events/`, `utcnow()`, `os.getenv`; then
  revert. Cases match the hand-verified list from PR #1820 named in the issue.
- Per AC-3: temporarily move an allowlisted line (e.g. copy the
  `os.environ.get` line to a scratch file at another path) and confirm the
  check fails; revert.
- Smoke test: `make conventions-check` on the clean tree exits 0 (this is
  also AC-1); `bash -n scripts/check-conventions.sh` parses.
- AC-4 is verified by the PR's own CI run (red on a planted violation is
  covered by the plant matrix above; the job definition is inspected to run
  on the same `pull_request` events as `db-check`).
- AC-6: `git status --short` shows only the four intended files.

## Risks

- A broken script fails every PR (why the item is `risk:high`); mitigated by
  the plant matrix and the PR's own green CI run before merge.
- `grep -P` is GNU-only; fine on ubuntu-latest CI and Linux dev, but the
  script will not run on macOS BSD grep. Accept: repo CI is ubuntu-latest
  and dev is Linux (`make dev`); note the GNU requirement in the script
  header.
- Allowlist line drift fails the check by design (desired per AC-3); the
  fixer updates the allowlist entry and the Known deviations row together.

## Rollback

Revert the four files (delete the script; restore `Makefile`, `ci.yml`,
`CONVENTIONS.md`). No data to repair; nothing else depends on the check.
