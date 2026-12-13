# Plan: Template URL fix and CI self-test (#1968)

Spec: `spec.md` in this directory.

## Approach
Replace the non-existent slug `kinged007/sproutkit` with `kinged007/saas-template` everywhere it is used as a URL or slug. The template-paths job then matches the real repository, takes the self-test branch there, and is not `continue-on-error` there (the existing expression already does this once the slug matches). Remove the migration-table row that describes an unperformed rename. `FLEET.md` line 105 says the job compares the repository name with the template's name; it stays accurate.

The self-test `bash scripts/check-template-paths.test.sh` was run on the branch before the change and passes, so no script fix is expected.

## Files to change
- `.github/workflows/ci.yml` (lines 65, 77, 82): slug in the `continue-on-error` expression, the origin `case` pattern and the `git remote add template` URL.
- `docs/UPGRADING.md` (lines 18, 30, 151): clone and remote URLs. Last row of the section 6 table (line 202): removed.
- `docs/product/UPDATE-PATH.md` (line 151): `gh api repos/kinged007/saas-template`.
- `specs/1911-sproutkit-rebrand/spec.md` (line 24): sentence about the new slug reworded to state that the code references `kinged007/saas-template` until the maintainer renames the repository.

## Data and contract changes
None. No interfaces, schemas, config or dependencies change.

## Test plan
- AC-1: `git grep -n "kinged007/sproutkit" -- . ':!specs/1968-template-url-fix'` returns nothing.
- AC-2: `git ls-remote --tags https://github.com/kinged007/saas-template.git` succeeds (the guide's URL as written); `git clone --branch <tag>` of the newest tag is the full check.
- AC-3, AC-4, AC-5: inspect the job: the slug appears in the `continue-on-error` expression and the case pattern; the derived-project branch adds the remote at the corrected URL. Parse the workflow with a YAML loader to confirm it stays valid.
- AC-6: read the section 6 table; no row or sentence mentions a redirect or a rename of the repository.
- AC-7 and smoke test: `bash scripts/check-template-paths.test.sh` exits 0.

## Risks
- risk:high label because `.github/workflows/` is touched: a slug typo would silently pick the derived-project branch again. The grep and a read-through of the job guard against it.
- After this change the self-test is a blocking step in the template repository for the first time since the rebrand. It passes locally; CI is the final proof.
- A future repository rename needs these same URLs changed in one step (documented in the issue Decision).

## Rollback
Revert the commit. The result is the previous state: broken URLs and a skipped self-test.
