#!/usr/bin/env bash
# Self-test for upstream-pull.sh with local fixture repositories (no network).
# The template fixture holds copies of check-template-paths.sh,
# upstream-pull.sh and TEMPLATE_PATHS, because both scripts locate the template
# root from their own path.
#
# Usage: bash scripts/upstream-pull.test.sh (also run by the `template-paths`
# CI job in the template repo itself).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/upstream-pull-test-XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

export GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.com
export GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.com
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null

fail() { echo "TEST FAIL: $1" >&2; exit 1; }

# Template repo: v0.1, then v0.2 (annotated) with a lightweight alias v0.2-lw.
T="$TMP/template.git-src"
git init -q "$T"
mkdir -p "$T/scripts" "$T/apps"
cp "$HERE/check-template-paths.sh" "$HERE/upstream-pull.sh" "$T/scripts/"
cp "$HERE/../TEMPLATE_PATHS" "$T/TEMPLATE_PATHS"
echo "line 1" > "$T/apps/a.txt"
git -C "$T" add -A && git -C "$T" commit -qm v0.1 && git -C "$T" tag v0.1
echo "line 2" >> "$T/apps/a.txt"
echo "new" > "$T/apps/b.txt"
git -C "$T" add -A && git -C "$T" commit -qm v0.2
git -C "$T" tag -a v0.2 -m "release v0.2"
git -C "$T" tag v0.2-lw

# Root checkout at v0.1 with one project commit; `origin` is an empty bare repo.
new_root() {
  local dir="$1"
  local origin="$dir.origin"
  git clone -q "$T" "$dir"
  git -C "$dir" remote rename origin template
  git init -q --bare "$origin"
  git -C "$dir" remote add origin "$origin"
  git -C "$dir" checkout -q -b work v0.1
  echo v0.1 > "$dir/.template-version"
  git -C "$dir" add .template-version && git -C "$dir" commit -qm "project: seed"
}

# Prefix checkout: the template imported under app/ with git subtree.
new_prefix() {
  local dir="$1"
  git init -q "$dir"
  echo project > "$dir/README.md"
  git -C "$dir" add -A && git -C "$dir" commit -qm project
  git -C "$dir" remote add template "$T"
  git -C "$dir" fetch -q template --tags
  git -C "$dir" subtree add -q --prefix=app v0.1 --squash
  echo v0.1 > "$dir/app/.template-version"
  git -C "$dir" add -A && git -C "$dir" commit -qm "project: seed"
}

DB_MARK="$TMP/db-check-ran"
export UPSTREAM_PULL_DB_CHECK="touch $DB_MARK"

pull() { local dir="$1"; shift; (cd "$dir" && bash scripts/upstream-pull.sh "$@") 2>&1; }

# AC-1: missing and empty TAG.
R="$TMP/ac1"; new_root "$R"; HEAD1="$(git -C "$R" rev-parse HEAD)"
for args in "" "''"; do
  if OUT="$(eval pull "$R" $args)"; then fail "missing/empty TAG exited 0"; fi
  echo "$OUT" | grep -q "Usage: make upstream-pull TAG=" || fail "no usage message ($args)"
done
[ "$(git -C "$R" rev-parse HEAD)" = "$HEAD1" ] || fail "AC-1 changed HEAD"

# AC-2: dirty tree.
echo dirty >> "$R/apps/a.txt"
if OUT="$(pull "$R" v0.2)"; then fail "dirty tree exited 0"; fi
echo "$OUT" | grep -q "uncommitted changes" || fail "dirty tree not named"
[ "$(git -C "$R" rev-parse HEAD)" = "$HEAD1" ] || fail "AC-2 changed HEAD"
git -C "$R" checkout -q -- apps/a.txt

# AC-3: unknown tag, then missing remote.
if OUT="$(pull "$R" v9.9)"; then fail "unknown tag exited 0"; fi
echo "$OUT" | grep -q "tag 'v9.9' not found" || fail "unknown tag not named"
[ "$(git -C "$R" rev-parse HEAD)" = "$HEAD1" ] || fail "AC-3 changed HEAD"
git -C "$R" remote remove template
if OUT="$(pull "$R" v0.2)"; then fail "missing remote exited 0"; fi
echo "$OUT" | grep -q "remote 'template' is missing" || fail "missing remote not named"
[ "$(git -C "$R" rev-parse HEAD)" = "$HEAD1" ] || fail "AC-3 remote case changed HEAD"

# AC-4, AC-8: root checkout merge; no push, no commit besides the merge.
R="$TMP/ac4"; new_root "$R"; HEAD4="$(git -C "$R" rev-parse HEAD)"
rm -f "$DB_MARK"
OUT="$(pull "$R" v0.2)" || fail "root pull failed: $OUT"
echo "$OUT"
[ "$(tr -d '[:space:]' < "$R/.template-version")" = v0.2 ] || fail "AC-4 .template-version not v0.2"
[ "$(cat "$R/apps/b.txt")" = new ] || fail "AC-4 tag content not merged"
echo "$OUT" | grep -q "Template-owned files changed between $HEAD4 and" || fail "AC-4 path report not run from the pre-pull commit"
[ -f "$DB_MARK" ] || fail "AC-4 migration check did not run"
[ "$(git -C "$R" rev-list --count "$HEAD4..HEAD")" = 2 ] || fail "AC-8 extra commits beyond the template commit and the merge"
[ "$(git -C "$R" rev-list --merges --count "$HEAD4..HEAD")" = 1 ] || fail "AC-8 expected exactly one merge commit"
[ "$(git -C "$R" status --porcelain)" = " M .template-version" ] || fail "AC-8 unexpected tree state"
[ -z "$(git -C "$R.origin" for-each-ref)" ] || fail "AC-8 something was pushed"
echo "$OUT" | grep -q "Next steps" || fail "AC-8 next steps not printed"

MERGED_TREE="$(git -C "$R" rev-parse 'HEAD^{tree}')"

# Nothing to pull: after the adopter commits the recorded tag, a second run changes nothing.
git -C "$R" commit -qam "project: record v0.2"
HEAD_DONE="$(git -C "$R" rev-parse HEAD)"
OUT="$(pull "$R" v0.2)" || fail "second run failed: $OUT"
echo "$OUT" | grep -q "Nothing to pull" || fail "nothing-to-pull not reported"
[ "$(git -C "$R" rev-parse HEAD)" = "$HEAD_DONE" ] || fail "nothing-to-pull changed HEAD"

# AC-9: annotated and lightweight tags give the same tree.
R2="$TMP/ac9"; new_root "$R2"
pull "$R2" v0.2-lw >/dev/null || fail "lightweight tag pull failed"
[ "$MERGED_TREE" = "$(git -C "$R2" rev-parse 'HEAD^{tree}')" ] \
  || fail "AC-9 annotated and lightweight trees differ"

# AC-6: conflict leaves .template-version unchanged.
R="$TMP/ac6"; new_root "$R"
echo "project edit" > "$R/apps/a.txt"
git -C "$R" commit -qam "project: edit a.txt"
if OUT="$(pull "$R" v0.2)"; then fail "conflict exited 0"; fi
echo "$OUT" | grep -q "docs/UPGRADING.md" || fail "AC-6 message does not point to the guide"
[ "$(tr -d '[:space:]' < "$R/.template-version")" = v0.1 ] || fail "AC-6 .template-version changed"
git -C "$R" merge --abort

# AC-7: a failing path report skips the migration check (no TEMPLATE_PATHS).
R="$TMP/ac7"; new_root "$R"
git -C "$R" rm -q TEMPLATE_PATHS && git -C "$R" commit -qm "project: drop manifest"
rm -f "$DB_MARK"
if OUT="$(pull "$R" v0.2)"; then fail "failing path report exited 0"; fi
echo "$OUT" | grep -q "TEMPLATE_PATHS is missing" || fail "AC-7 report message missing"
[ ! -f "$DB_MARK" ] || fail "AC-7 migration check ran after the report failed"

# AC-5: prefix checkout.
if git subtree >/dev/null 2>&1 || [ "$?" -eq 129 ]; then
  P="$TMP/ac5"; new_prefix "$P"; HEADP="$(git -C "$P" rev-parse HEAD)"
  rm -f "$DB_MARK"
  OUT="$(cd "$P/app" && bash scripts/upstream-pull.sh v0.2 2>&1)" || fail "prefix pull failed: $OUT"
  echo "$OUT"
  [ "$(tr -d '[:space:]' < "$P/app/.template-version")" = v0.2 ] || fail "AC-5 .template-version not v0.2"
  [ "$(cat "$P/app/apps/b.txt")" = new ] || fail "AC-5 tag content not pulled under the prefix"
  echo "$OUT" | grep -q "Template-owned files changed between $HEADP and" || fail "AC-5 path report did not compare project commits"
  [ -f "$DB_MARK" ] || fail "AC-5 migration check did not run"
elif [ -n "${CI:-}" ]; then
  fail "git subtree is not available; AC-5 cannot be skipped in CI"
else
  echo "SKIP AC-5: git subtree is not available"
fi

echo "upstream-pull tests passed"
