#!/usr/bin/env bash
# Self-test for release-notes.sh: builds a throwaway git repo with labelled
# commits, an unlabelled commit, a reverted pair, a revert-of-revert chain,
# a lone revert and an out-of-range revert pair, then asserts the report groups
# by area, drops the pair, restores the chain's slice, hides the out-of-range
# pair, and lists the lone revert under Reverted and the trailer-less commit
# under Unlabelled.
#
# Usage: bash scripts/release-notes.test.sh (also run by the `release-notes`
# CI job in the template repo itself). No network: the fixture repo is local.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/release-notes-test-XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

cp "$HERE/release-notes.sh" "$TMP/scripts-under-test.sh"
mkdir -p "$TMP/scripts"
mv "$TMP/scripts-under-test.sh" "$TMP/scripts/release-notes.sh"

cd "$TMP"
git init -q
git config user.email "test@example.com"
git config user.name "test"
cat > TEMPLATE_PATHS <<'PATHS'
# fixture manifest
apps/*/src/project/**
docs/project/**
PATHS
cat > CHANGELOG.md <<'LOG'
# Changelog

## [Unreleased]

- An old entry that already names `docs/stale/**`.
LOG
git add TEMPLATE_PATHS CHANGELOG.md
git commit -qm init
echo "out-of-range pair target" > oor-target.txt
git add oor-target.txt
git commit -qm "feat(db): out-of-range pair target (#105)"
OOR_TARGET_SHA="$(git rev-parse HEAD)"
echo "lone target" > other.txt
git add other.txt
git commit -qm "feat(db): seed the audit table (#100)"
git tag base

commit() {  # $1=subject, $2=body (may be empty)
  echo "$1" >> file.txt
  git add file.txt
  if [ -n "$2" ]; then
    git commit -qm "$1" -m "$2"
  else
    git commit -qm "$1"
  fi
}

commit "feat(api): billable seats (#101)" "Area: api
Release-note: Seat counts now appear on the invoice."
commit "fix(web): keep the filter bar mounted (#102)" "Area: web
Release-note: The list filter no longer resets on refresh."
commit "chore: bump a dev-only pin" ""
commit "feat(api): remove the legacy export (#103)" "Area: api
Release-note: The legacy CSV export is gone."
git revert --no-edit HEAD >/dev/null
REVERT_PAIR_SHA="$(git rev-parse --short HEAD)"
# Lone revert: its target (the base commit) is outside base..head.
git revert --no-edit base >/dev/null
LONE_REVERT_SHA="$(git rev-parse --short HEAD)"
# Revert-of-revert chain: F + revert(F) + revert(revert(F)) nets to F live,
# so F's slice must survive while both reverts stay hidden.
commit "feat(api): restored slice (#104)" "Area: api
Release-note: The restored export ships again."
git revert --no-edit HEAD >/dev/null
CHAIN_MID_SHA="$(git rev-parse --short HEAD)"
git revert --no-edit HEAD >/dev/null
CHAIN_LAST_SHA="$(git rev-parse --short HEAD)"
# Out-of-range revert pair (#1877): reverting a commit outside base..head and
# then reverting that revert nets to zero, so neither may be listed.
git revert --no-edit "$OOR_TARGET_SHA" >/dev/null
OOR_REVERT_SHA="$(git rev-parse --short HEAD)"
git revert --no-edit HEAD >/dev/null
OOR_CANCEL_SHA="$(git rev-parse --short HEAD)"
git tag head

OUT="$(bash scripts/release-notes.sh base head)"
echo "$OUT"

fail() { echo "TEST FAIL: $1" >&2; exit 1; }

echo "$OUT" | grep -q "^## Slices" || fail "missing '## Slices' heading"
echo "$OUT" | grep -q "^### api" || fail "missing '### api' section"
echo "$OUT" | grep -q "^### web" || fail "missing '### web' section"
echo "$OUT" | grep -q "^- #101 Seat counts now appear on the invoice\." \
  || fail "api note missing or misformatted"
echo "$OUT" | grep -q "^- #102 The list filter no longer resets on refresh\." \
  || fail "web note missing or misformatted"
echo "$OUT" | grep -q "^### Unlabelled" || fail "missing Unlabelled section"
echo "$OUT" | grep -q "chore: bump a dev-only pin" \
  || fail "unlabelled commit dropped silently"
echo "$OUT" | grep -q "remove the legacy export" \
  && fail "reverted slice still listed"
echo "$OUT" | grep -q "$REVERT_PAIR_SHA" \
  && fail "revert commit of an in-range pair still listed"
echo "$OUT" | grep -q "^- #104 The restored export ships again\." \
  || fail "revert-of-revert chain dropped the restored slice"
echo "$OUT" | grep -q "$CHAIN_MID_SHA" \
  && fail "cancelled revert of the chain still listed"
echo "$OUT" | grep -q "$CHAIN_LAST_SHA" \
  && fail "restoring revert of the chain still listed"
echo "$OUT" | grep -q "$OOR_REVERT_SHA" \
  && fail "out-of-range revert still listed after revert-of-revert"
echo "$OUT" | grep -q "$OOR_CANCEL_SHA" \
  && fail "cancel of an out-of-range revert still listed"
echo "$OUT" | grep -q "^### Reverted" || fail "missing Reverted section"
echo "$OUT" | grep -q "$LONE_REVERT_SHA" \
  || fail "lone revert (target outside range) not listed under Reverted"

EMPTY_OUT="$(bash scripts/release-notes.sh head head)"
echo "$EMPTY_OUT" | grep -q "No changes between head and head" \
  || fail "empty range does not print the no-changes line"

if bash scripts/release-notes.sh nope head >/dev/null 2>&1; then
  fail "unknown base ref exited 0 instead of failing loudly"
fi
if bash scripts/release-notes.sh >/dev/null 2>&1; then
  fail "missing args exited 0 instead of failing loudly"
fi


# Path-list check: TEMPLATE_PATHS changes need a CHANGELOG line added in range.
ERR="$(mktemp "$TMP/err-XXXXXX")"
run() {  # $1=base, $2=head; sets RC, STDOUT, STDERR
  RC=0
  STDOUT="$(bash scripts/release-notes.sh "$1" "$2" 2>"$ERR")" || RC=$?
  STDERR="$(cat "$ERR")"
}
case_commit() {  # $1=tag, $2=subject; commits the working tree changes
  git add -A -- TEMPLATE_PATHS CHANGELOG.md
  git commit -qm "$2"
  git tag "$1"
}
expect_fail() {  # $1=label; run() must have been called
  [ "$RC" -ne 0 ] || fail "$1: exited 0"
  [ -z "$STDOUT" ] || fail "$1: printed a report despite failing"
}

# AC-5: unchanged path list, existing range: clean stdout, empty stderr.
run base head
[ "$RC" -eq 0 ] || fail "unchanged path list: exit $RC"
[ -z "$STDERR" ] || fail "unchanged path list: stderr not empty: $STDERR"
[ "$(printf '%s\n' "$STDOUT" | head -n1)" = "## Slices" ] \
  || fail "unchanged path list: stdout does not start with '## Slices'"

# AC-2: added pattern, no CHANGELOG line.
git checkout -q -b br-added head
echo 'apps/api/tests/project/**' >> TEMPLATE_PATHS
case_commit added "chore: add a project path (#201)"
run head added
expect_fail "added pattern"
echo "$STDERR" | grep -qF 'apps/api/tests/project/**' || fail "added pattern not named: $STDERR"

# AC-3: removed pattern, no CHANGELOG line.
git checkout -q -b br-removed head
grep -vxF 'docs/project/**' TEMPLATE_PATHS > TEMPLATE_PATHS.new
mv TEMPLATE_PATHS.new TEMPLATE_PATHS
case_commit removed "chore: drop a project path (#202)"
run head removed
expect_fail "removed pattern"
echo "$STDERR" | grep -qF 'docs/project/**' || fail "removed pattern not named: $STDERR"

# AC-4: all changed patterns (including glob characters and a leading dash)
# are mentioned in added CHANGELOG lines.
git checkout -q -b br-mentioned head
printf '%s\n' 'apps/api/tests/project/**' '-dash/**' >> TEMPLATE_PATHS
grep -vxF 'docs/project/**' TEMPLATE_PATHS > TEMPLATE_PATHS.new
mv TEMPLATE_PATHS.new TEMPLATE_PATHS
printf '%s\n' '- Project paths `apps/api/tests/project/**` and `-dash/**` added, `docs/project/**` removed.' >> CHANGELOG.md
case_commit mentioned "chore: change project paths (#203)"
run head mentioned
[ "$RC" -eq 0 ] || fail "all mentioned: exit $RC: $STDERR"
[ -z "$STDERR" ] || fail "all mentioned: stderr not empty: $STDERR"
[ "$(printf '%s\n' "$STDOUT" | head -n1)" = "## Slices" ] \
  || fail "all mentioned: stdout does not start with '## Slices'"

# Comment-only edit is not a path-list change.
git checkout -q -b br-commented head
echo '# a new comment' >> TEMPLATE_PATHS
case_commit commented "docs: comment the manifest (#204)"
run head commented
[ "$RC" -eq 0 ] || fail "comment-only edit: exit $RC: $STDERR"

# A mention that exists at BASE does not count.
git checkout -q -b br-stale head
echo 'docs/stale/**' >> TEMPLATE_PATHS
case_commit stale "chore: add a path mentioned long ago (#205)"
run head stale
expect_fail "mention only at BASE"
echo "$STDERR" | grep -qF 'docs/stale/**' || fail "stale pattern not named: $STDERR"

# Partial mention: only the unmentioned pattern is named.
git checkout -q -b br-partial head
printf '%s\n' 'one/**' 'two/**' >> TEMPLATE_PATHS
echo '- Added `one/**`.' >> CHANGELOG.md
case_commit partial "chore: add two paths (#206)"
run head partial
expect_fail "partial mention"
echo "$STDERR" | grep -qF 'two/**' || fail "unmentioned pattern not named: $STDERR"
echo "$STDERR" | grep -qF 'one/**' && fail "mentioned pattern named as missing: $STDERR"

# Glob characters match literally: a concrete path does not mention a glob.
git checkout -q -b br-globbed head
echo 'apps/*/x/**' >> TEMPLATE_PATHS
echo '- Added `apps/api/x/**`.' >> CHANGELOG.md
case_commit globbed "chore: add a glob path (#207)"
run head globbed
expect_fail "glob matched a concrete path"

# Missing TEMPLATE_PATHS at HEAD: every BASE pattern counts as removed.
git checkout -q -b br-nopaths head
git rm -q TEMPLATE_PATHS
git commit -qm "chore: delete the manifest (#208)"
git tag nopaths
run head nopaths
expect_fail "HEAD without TEMPLATE_PATHS"
echo "$STDERR" | grep -qF 'apps/*/src/project/**' || fail "HEAD missing: pattern not named: $STDERR"
echo "$STDERR" | grep -qF 'docs/project/**' || fail "HEAD missing: pattern not named: $STDERR"

# Missing TEMPLATE_PATHS at BASE: every HEAD pattern counts as added.
git checkout -q -b br-restored nopaths
git checkout -q head -- TEMPLATE_PATHS
git commit -qm "chore: restore the manifest (#209)"
git tag restored
run nopaths restored
expect_fail "BASE without TEMPLATE_PATHS"
echo "$STDERR" | grep -qF 'apps/*/src/project/**' || fail "BASE missing: pattern not named: $STDERR"
echo "$STDERR" | grep -qF 'docs/project/**' || fail "BASE missing: pattern not named: $STDERR"

# A comment-only TEMPLATE_PATHS is an empty list and does not abort the script.
git checkout -q -b br-onlycomments head
echo '# nothing owned' > TEMPLATE_PATHS
case_commit onlycomments "chore: empty the manifest (#210)"
run onlycomments onlycomments
[ "$RC" -eq 0 ] || fail "comment-only manifest: exit $RC: $STDERR"

# HEAD behind BASE: the range removed nothing, so patterns only at BASE are
# not reported as removed.
run added head
[ "$RC" -eq 0 ] || fail "HEAD behind BASE: exit $RC: $STDERR"

echo "TEST PASS: grouped by area, pair dropped, chain restored, out-of-range pair hidden, lone revert and unlabelled listed, bad refs fail, path-list changes need a CHANGELOG mention"
