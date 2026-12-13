# Plan: make upstream-pull TAG=vX.Y.Z (#1980)

Spec: `specs/1980-upstream-pull-target/spec.md`.

## Approach
Add `scripts/upstream-pull.sh` and a Makefile target `upstream-pull` that calls it, the same shape as `release-candidate` (`Makefile` target -> `scripts/release-candidate.sh`). The script runs from the template root (`ROOT`, as in `check-template-paths.sh`) and does these steps in order, stopping at the first failure:

1. Validate `TAG` (non-empty, no leading `-`), the `template` remote, a clean tree (`git status --porcelain --untracked-files=no` at the top level), no merge in progress, a non-detached HEAD.
2. Run `git fetch template --tags` and resolve `refs/tags/<TAG>^{commit}`. A tag that does not resolve stops the run before any change. Resolving to a commit makes annotated and lightweight tags identical.
3. Record `BEFORE=$(git rev-parse HEAD)` and detect the mode: `git rev-parse --show-prefix` empty means root checkout, otherwise prefix checkout.
4. Root: `git merge --no-edit <tag>`. When HEAD shares no history with the tag (`git merge-base` fails), add `--allow-unrelated-histories` (first sync, docs/UPGRADING.md §2). Prefix: `git subtree pull --prefix=<prefix> template <tag> --squash`, run from the top level; a missing prefix directory stops with a pointer to §5.
5. On a pull failure print that the pull stopped (conflicts), point to docs/UPGRADING.md §2, leave `.template-version` untouched, exit non-zero.
6. Write the tag name to `.template-version` under `ROOT`.
7. Run `scripts/check-template-paths.sh "$BEFORE" HEAD`; on failure exit non-zero before the migration check.
8. Run the migration check (`make -C "$ROOT" db-check`).
9. Print next steps: create/use the `template-sync/<tag>` branch, commit `.template-version`, run the verify commands in docs/UPGRADING.md §3, merge with a merge commit under a prefix.

If the recorded `.template-version` already equals the tag, or the tag commit is an ancestor of HEAD, print "nothing to pull" and exit 0 without changes.

The script makes no push and no commit; the merge or subtree pull creates its own commit. Test hook for the migration check: `UPSTREAM_PULL_DB_CHECK` overrides the command (default `make -C "$ROOT" db-check`), used only by the self-test, like `RELEASE_CANDIDATE_NO_EXEC` in `scripts/release-candidate.sh`.

## Files to change
- `scripts/upstream-pull.sh` (new): the script above.
- `scripts/upstream-pull.test.sh` (new): hermetic self-test with local fixture repositories.
- `Makefile`: add `upstream-pull` to `.PHONY`, a `make help` line and the target `./scripts/upstream-pull.sh $(TAG)`.
- `.github/workflows/ci.yml`: add `bash scripts/upstream-pull.test.sh` to the `template-paths` job's template-repo branch (no new job).
- `docs/UPGRADING.md`: §2 and §5 name `make upstream-pull TAG=vX.Y.Z` as the preferred path and keep the manual steps as the explanation.
- `.agents/areas/infra-ci.md`: add the target to the entry points list.

## Data and contract changes
- New public command `make upstream-pull TAG=<tag>` with exit codes 0 (done or nothing to pull) and non-zero (any stop).
- New optional env var `UPSTREAM_PULL_DB_CHECK`, test-only; no `.env.example` entry.
- No schema, config or dependency changes. `TEMPLATE_PATHS` is unchanged (`scripts/**` is template-owned).

## Test plan
Write `scripts/upstream-pull.test.sh` first, in the style of `scripts/check-template-paths.test.sh` (mktemp fixtures, `fail()` helper, cleanup trap, no network). A fixture "template" repo with tags `v0.1` and `v0.2` (v0.2 annotated) is added as remote `template`.
- AC-1: no `TAG`, empty `TAG` -> non-zero, usage text, tree unchanged.
- AC-2: modified tracked file -> non-zero, "dirty" message, no merge.
- AC-3: no `template` remote; unknown tag -> non-zero naming the problem, HEAD unchanged.
- AC-4: root fixture at `v0.1`, run with `v0.2` -> merged, `.template-version` is `v0.2`, report output printed, stub db-check ran.
- AC-5: prefix fixture (template under `app/` via `git subtree add --squash`), run from `app/` -> subtree pull done, `app/.template-version` is `v0.2`.
- AC-6: conflicting change -> non-zero, `.template-version` unchanged.
- AC-7: fixture without `TEMPLATE_PATHS` (the fixture holds copies of `scripts/check-template-paths.sh` and `upstream-pull.sh` plus `TEMPLATE_PATHS`), so the report exits 1 -> non-zero, db-check stub not run.
- AC-8: remote `origin` untouched, commit count grew by the pull's own commits only, next steps printed.
- Edge cases tested: nothing to pull (second run). Untested: missing prefix, detached HEAD, merge in progress, run from a subdirectory, untracked files.
- AC-9: run once with the annotated `v0.2` and once with a lightweight tag on the same commit; resulting trees match.
- AC-10: the test file runs in the `template-paths` CI job.
- AC-11: grep the guide for the command in §2 and §5.
Smoke test: `make upstream-pull` without `TAG` prints usage and exits non-zero; `make help` lists the target.

## Risks
- `git subtree` is a contrib command; the fixture test skips AC-5 with a message when `git subtree` is unavailable, and fails instead when `CI` is set.
- The unrelated-histories detection must not hide a real merge error: the flag is added only when no merge base exists.
- `make db-check` needs the API toolchain; it is stubbed in the self-test and runs for real only in adopter use.
- Running from a prefix with the Makefile under that prefix: `make -C "$ROOT"` avoids depending on the caller's directory.

## Rollback
Revert the commit. The target is additive: no existing target, script or file format changes except two doc sections and one CI line.
