# Plan: #1981 before-you-pull step and path-list CHANGELOG check

Spec: `spec.md` in this directory (Status: Clarified).

## Approach

Two independent changes.

1. `scripts/release-notes.sh` gains a check that runs after the refs are validated and before the report prints. It reads `TEMPLATE_PATHS` at BASE and at HEAD with `git show REF:TEMPLATE_PATHS` (a missing file is an empty list), drops blank lines and `#` comments, and computes added and removed patterns. It then reads the lines added to `CHANGELOG.md` in `BASE..HEAD` (`git diff BASE HEAD -- CHANGELOG.md`, lines starting with `+`) and checks each changed pattern as a fixed string (`grep -F`). Any unmentioned pattern is printed to stderr as `FAIL: ...` naming the pattern, and the script exits 1 before printing the report. `promote.yml` runs the script under `set -euo pipefail` inside `$(...)`, so the failure stops the promotion and the existing `blocked` job files the issue; no workflow change is needed. Unchanged `TEMPLATE_PATHS` leaves output and exit code as they are.
2. `docs/UPGRADING.md` section 7 is rewritten as one linear list: step 1 is "before you pull" (move files that sit under `apps/api/tests/project/`, `apps/web/e2e/project/`, `docs/project/` into place or confirm they are yours; they become project-owned at this tag), then the merge as in section 2, then the one-time moves, with the section 6 rows named at the step where they run. A short convention paragraph at the top of the per-release part states the order for later sections. The v0.3.0 `CHANGELOG.md` entry already points to sections 2 and 7 and needs no edit; `[Unreleased]` gets a maintainer-tooling line.

The check is in the release-notes command, not a separate PR check, per the spec clarification.

## Files to change

- `scripts/release-notes.sh`: add the path-list check and extend the header comment (usage, exit codes).
- `scripts/release-notes.test.sh`: add fixture commits that change `TEMPLATE_PATHS` and `CHANGELOG.md`, and assertions for AC-2 to AC-5. Keep existing assertions unchanged.
- `docs/UPGRADING.md`: rewrite section 7 (steps in order, before-you-pull first, cross-references by section and step); add the convention paragraph.
- `docs/FLEET.md`: extend the `scripts/release-notes.sh` row (line about "Prints the release-note slices") and the "Release notes drop reverted changes" enforcement row, or add a row, to describe the check.
- `CHANGELOG.md`: name `apps/api/tests/project/**` in the `[0.3.0]` Added entry (it is missing today); `[Unreleased]` maintainer-tooling entry.
- `Makefile`: the `release-notes` help line only if its text should mention the check (optional; skip if the line stays accurate).

## Data and contract changes

None for adopters. `scripts/release-notes.sh` gains a new non-zero exit condition (documented in its header). `TEMPLATE_PATHS` format is unchanged. No schema, config or dependency changes.

## Test plan

Tests first, in `scripts/release-notes.test.sh` (fixture repo, no network). The fixture currently has no `TEMPLATE_PATHS` or `CHANGELOG.md`; add them at the `base` tag so existing ranges keep an unchanged path list (AC-5 holds for the existing assertions).
- AC-2: tag a range that adds a pattern to `TEMPLATE_PATHS` with no CHANGELOG change; assert exit non-zero and stderr names the pattern.
- AC-3: range that removes a pattern; assert exit non-zero.
- AC-4: same ranges with an added CHANGELOG line containing every changed pattern; assert exit 0 and the usual `## Slices` output.
- AC-5: the existing `base..head` range passes unchanged (existing assertions).
- Edge cases: comment-only edit passes; pattern present only in a CHANGELOG line that exists at BASE still fails; one of two changed patterns mentioned names only the other; glob characters match literally.
Run: `bash scripts/release-notes.test.sh`.

Smoke test: `make release-notes BASE=v0.2.0 HEAD=HEAD` in the repository. Confirmed with `grep -F`: `CHANGELOG.md` mentions `apps/web/e2e/project/**` and `docs/project/**` but not `apps/api/tests/project/**`, which v0.3.0 added to `TEMPLATE_PATHS`. The command must therefore fail naming `apps/api/tests/project/**` until the `[0.3.0]` entry names it (T013), then exit 0. Also `make -n release-notes BASE=main HEAD=dev` (listed in `docs/FLEET.md`) exits 0.

Docs ACs (AC-1, AC-7, AC-8, AC-9) are checked by reading, and by `grep -n` that the three new patterns appear before the merge instruction in section 7.

## Risks

- `scripts/release-notes.sh` is on the pipeline risk list (risk:high): a bug that fails wrongly blocks every promotion. Mitigation: the check only runs when the path list differs between refs, and tests cover the unchanged case.
- A pattern with glob or regex characters: use `grep -F` and `-e`/`--` so patterns that start with `-` or contain `*` do not misparse.
- CHANGELOG wording drift (a pattern reformatted in backticks still contains the literal text, so it passes; a paraphrase fails). The failure message says what to add.
- Restructuring section 7 can drop a step; compare the old and new step lists line by line.

## Rollback

Revert the commit. The script change is self-contained and `promote.yml` is untouched, so a revert restores the previous promotion behaviour; the docs revert independently.
