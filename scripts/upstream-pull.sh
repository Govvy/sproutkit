#!/usr/bin/env bash
# Take a template release into this project (docs/UPGRADING.md §2 and §5).
#
# Usage:
#   make upstream-pull TAG=vX.Y.Z
#   scripts/upstream-pull.sh vX.Y.Z
#
# What it does, in order (stops at the first failure):
#   1. validates TAG, the `template` remote and the repository state (clean
#      tracked files, attached HEAD, no merge in progress); nothing is changed,
#   2. fetches the template tags and resolves the tag to its commit, so
#      annotated and lightweight tags give the same result; stops with
#      "nothing to pull" when that commit is already in HEAD or
#      .template-version already holds TAG,
#   3. root checkout (template root is the git top level): `git merge TAG`,
#      with --allow-unrelated-histories only when HEAD shares no history with
#      the tag (first sync); prefix checkout (template root is a subdirectory):
#      `git subtree pull --prefix=<prefix> template TAG --squash`,
#   4. writes TAG to .template-version, only after the pull succeeded,
#   5. runs check-template-paths.sh from the pre-pull commit to HEAD, then the
#      migration check (`make db-check`),
#   6. prints the next steps.
# It never pushes and never commits beyond what the merge or subtree pull
# creates. The `template-sync/<tag>` branch is created by the adopter first.
#
# Test hook (hermetic self-test only, never set by hand):
#   UPSTREAM_PULL_DB_CHECK replaces the migration check command.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION_FILE="$ROOT/.template-version"
GUIDE="docs/UPGRADING.md"

die() { echo "FAIL: $*" >&2; exit 1; }

TAG="${1:-}"
[ -n "$TAG" ] || die "TAG is missing. Usage: make upstream-pull TAG=vX.Y.Z"
case "$TAG" in -*) die "TAG '$TAG' must not start with '-'";; esac

cd "$ROOT"
TOP="$(git rev-parse --show-toplevel)"
PREFIX="$(git rev-parse --show-prefix)"
cd "$TOP"

git remote get-url template >/dev/null 2>&1 \
  || die "remote 'template' is missing. Add it first: git remote add template https://github.com/kinged007/saas-template.git ($GUIDE §1)"
git symbolic-ref -q HEAD >/dev/null \
  || die "HEAD is detached. Check out the branch for the update first, for example: git checkout -b template-sync/$TAG"
git rev-parse -q --verify MERGE_HEAD >/dev/null \
  && die "a merge is in progress. Finish or abort it first (git merge --abort)"
[ -z "$(git status --porcelain --untracked-files=no)" ] \
  || die "the working tree has uncommitted changes. Commit or stash them first"

git fetch --quiet template --tags || die "could not fetch tags from the 'template' remote"
COMMIT="$(git rev-parse --verify --quiet "refs/tags/$TAG^{commit}")" \
  || die "tag '$TAG' not found on the 'template' remote"

if [ "$(tr -d '[:space:]' < "$VERSION_FILE" 2>/dev/null || true)" = "$TAG" ] \
  || git merge-base --is-ancestor "$COMMIT" HEAD; then
  echo "Nothing to pull: $TAG is already part of this checkout."
  exit 0
fi

BEFORE="$(git rev-parse HEAD)"

if [ -z "$PREFIX" ]; then
  MERGE_ARGS=(--no-edit)
  git merge-base HEAD "$COMMIT" >/dev/null 2>&1 || MERGE_ARGS+=(--allow-unrelated-histories)
  PULL=(git merge "${MERGE_ARGS[@]}" "$TAG")
else
  PULL=(git subtree pull --prefix="${PREFIX%/}" template "$TAG" --squash)
fi

if ! "${PULL[@]}"; then
  cat >&2 <<MSG
FAIL: the pull of $TAG stopped. .template-version is unchanged.
Resolve the conflicts by ownership ($GUIDE §2) and commit, then:
  1. echo $TAG > ${VERSION_FILE#"$TOP"/}
  2. bash ${PREFIX}scripts/check-template-paths.sh $BEFORE HEAD
  3. make db-check
Or abort with: git merge --abort
MSG
  exit 1
fi

echo "$TAG" > "$VERSION_FILE"

bash "$ROOT/scripts/check-template-paths.sh" "$BEFORE" HEAD \
  || die "the template path report failed; the migration check did not run"

if [ -n "${UPSTREAM_PULL_DB_CHECK:-}" ]; then
  sh -c "$UPSTREAM_PULL_DB_CHECK" || die "the migration check failed"
else
  make -C "$ROOT" db-check || die "the migration check failed"
fi

cat <<MSG

Pulled $TAG. Nothing was pushed and .template-version is not committed.
Next steps ($GUIDE):
  1. Work on a branch such as template-sync/$TAG and commit ${VERSION_FILE#"$TOP"/}.
  2. Run the verify commands in $GUIDE §3.
  3. Open the pull request; under a prefix merge it with a merge commit (§5).
MSG
