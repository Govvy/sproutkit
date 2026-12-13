#!/usr/bin/env bash
# Self-test for scripts/release-candidate.sh (#1890).
#
# Hermetic: throwaway git repos (a bare origin plus a work clone) with a
# stubbed `gh` and a stubbed `make` on PATH, so no network is touched and no
# real setup/migrate/seed/dev ever runs. Scenario assertions cover AC-1
# (isolated checkout at exactly the SHA, setup + db-check pass), AC-3
# (empty/unresolvable SHA: non-zero, usage, creates nothing), AC-4 (open
# promotion PR body printed verbatim), AC-5 (rerun refuses, names the path,
# deletes nothing) and AC-6 (unfetchable body warns yet still starts the
# run, closed-PR fallback). Static assertions pin the `gh pr list
# --head staging --base main` lookup the script shares with promote.sh.
#
# Usage: bash scripts/release-candidate.test.sh (run from the repository root).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
RC="$HERE/release-candidate.sh"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/rc-test-XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

fail() { echo "TEST FAIL: $1" >&2; exit 1; }
ok() { echo "ok: $1"; }

[ -f "$RC" ] || fail "release-candidate.sh not found at $RC"

# --- static: the promotion-PR lookup contract (CHK010) ---
grep -qF -- '--head staging --base main --state open' "$RC" \
  || fail "script must list the open staging->main promotion PR (promote.sh pattern)"
grep -qF -- '--head staging --base main --state closed' "$RC" \
  || fail "script must fall back to the most recently closed staging->main promotion PR"
grep -qF -- '--limit 1 --json number' "$RC" \
  || fail "script must pin 'gh pr list --limit 1 --json number' ordering flags"
grep -qF -- 'gh pr view' "$RC" \
  || fail "script must fetch the promotion PR body with 'gh pr view'"
grep -qF -- 'exec make' "$RC" \
  || fail "script must exec make dev so dev.py keeps its no-orphan teardown"
grep -qF -- 'worktree add --detach' "$RC" \
  || fail "script must create a detached worktree at exactly the SHA"
grep -qF -- 'EMBEDDED_DB_DIR:-$WT/.embedded-db' "$RC" \
  || fail "script must default EMBEDDED_DB_DIR to a worktree-local dir"
grep -qF -- "tr -d" "$RC" \
  || fail "script must strip control characters before printing the promotion body"
ok "static promotion-PR lookup contract holds"

# --- hermetic fixture: bare origin plus a work clone ---
STUBBIN="$TMP/stubbin"
mkdir -p "$STUBBIN"
cat > "$STUBBIN/gh" <<'STUB'
#!/usr/bin/env bash
echo "gh $*" >> "$TMP_GH_LOG"
if [ "${1:-}" = "pr" ] && [ "${2:-}" = "list" ]; then
  if [ "${TMP_GH_FAIL_LIST:-}" = "1" ]; then echo "boom: network down" >&2; exit 1; fi
  case "$*" in
    *"--state open"*) [ -z "${TMP_GH_PR_OPEN:-}" ] || echo "$TMP_GH_PR_OPEN" ;;
    *"--state closed"*) [ -z "${TMP_GH_PR_CLOSED:-}" ] || echo "$TMP_GH_PR_CLOSED" ;;
  esac
elif [ "${1:-}" = "pr" ] && [ "${2:-}" = "view" ]; then
  if [ "${TMP_GH_FAIL_VIEW:-}" = "1" ]; then echo "boom: view failed" >&2; exit 1; fi
  printf '%s' "${TMP_GH_BODY:-}"
fi
STUB
cat > "$STUBBIN/make" <<'STUB'
#!/usr/bin/env bash
echo "make $*" >> "$TMP_MAKE_LOG"
if [ "${TMP_MAKE_FAIL:-}" = "$3" ]; then echo "make $3 failed (fixture)" >&2; exit 1; fi
exit 0
STUB
chmod +x "$STUBBIN/gh" "$STUBBIN/make"
export PATH="$STUBBIN:$PATH"
export TMP_GH_LOG="$TMP/gh-calls.log" TMP_MAKE_LOG="$TMP/make-calls.log"
export TMP_GH_PR_OPEN="" TMP_GH_PR_CLOSED="" TMP_GH_BODY="" TMP_GH_FAIL_LIST="" TMP_GH_FAIL_VIEW="" TMP_MAKE_FAIL=""

export RELEASE_CANDIDATE_NO_EXEC=1

make_fixture() {
  rm -rf "$TMP/origin.git" "$TMP/work"
  git init -q --bare "$TMP/origin.git"
  git clone -q "$TMP/origin.git" "$TMP/work" 2>&1 | grep -v "cloned an empty repository" >&2 || true
  (
    cd "$TMP/work"
    git config user.email "test@example.com"
    git config user.name "test"
    git checkout -q -b main
    git commit -q --allow-empty -m init
    git branch dev
    git branch staging
    git push -q origin main dev staging
    git checkout -q -b feature
    git commit -q --allow-empty -m "feat(api): candidate slice"
    git rev-parse HEAD
  )
}

export RELEASE_CANDIDATE_ROOT="$TMP/work"
: > "$TMP_GH_LOG"; : > "$TMP_MAKE_LOG"

# --- AC-3: empty SHA exits non-zero with usage, creates nothing ---
make_fixture > /dev/null
before="$(git -C "$TMP/work" worktree list --porcelain | grep -c ^worktree)"
if bash "$RC" "" > "$TMP/out" 2> "$TMP/err"; then fail "AC-3: empty SHA must exit non-zero"; fi
grep -qi "usage" "$TMP/err" || fail "AC-3: empty SHA must print usage"
[ "$(git -C "$TMP/work" worktree list --porcelain | grep -c ^worktree)" = "$before" ] || fail "AC-3: empty SHA must create nothing"
ok "AC-3 empty SHA: non-zero, usage, creates nothing"

# --- AC-3: unresolvable SHA exits non-zero, creates nothing ---
before_wt="$(git -C "$TMP/work" worktree list --porcelain | grep -c ^worktree)"
if bash "$RC" deadbeef > "$TMP/out" 2> "$TMP/err"; then fail "AC-3: bad SHA must exit non-zero"; fi
[ "$(git -C "$TMP/work" worktree list --porcelain | grep -c ^worktree)" = "$before_wt" ] || fail "AC-3: bad SHA must create nothing"
ok "AC-3 unresolvable SHA: non-zero, creates nothing"

# --- AC-1 + AC-4: valid SHA, open PR body verbatim, setup/db-check/dev run ---
SHA="$(make_fixture)"
SHORT="$(git --git-dir="$TMP/origin.git" rev-parse --short "$SHA")"
export RELEASE_CANDIDATE_ROOT="$TMP/work"
: > "$TMP_GH_LOG"; : > "$TMP_MAKE_LOG"
export TMP_GH_PR_OPEN="7" TMP_GH_PR_CLOSED="" TMP_GH_BODY="Frozen SHA: $SHA
## Slices
- api slice" TMP_GH_FAIL_LIST="" TMP_GH_FAIL_VIEW=""
bash "$RC" "$SHA" > "$TMP/out" 2> "$TMP/err"
WT="$TMP/work-$SHORT"
[ -d "$WT" ] || fail "AC-1: worktree $WT was not created"
[ "$(git -C "$WT" rev-parse HEAD)" = "$SHA" ] || fail "AC-1: worktree is not at exactly the SHA"
grep -qF -- "-C $WT setup" "$TMP_MAKE_LOG" || fail "AC-1: make setup must run inside the worktree"
grep -qF -- "-C $WT db-check" "$TMP_MAKE_LOG" || fail "AC-1: make db-check must run inside the worktree"
grep -qF -- "-C $WT dev" "$TMP_MAKE_LOG" || fail "AC-2: make dev must run in the foreground worktree"
grep -qF "Frozen SHA: $SHA" "$TMP/out" || fail "AC-4: open promotion PR body must print verbatim"
grep -qF -- "--head staging --base main --state open" "$TMP_GH_LOG" || fail "AC-4: must query the open staging->main PR"
ok "AC-1/AC-4 valid SHA: isolated checkout, setup+db-check+dev, open body verbatim"

# --- AC-5: rerun the same SHA refuses, names the path, deletes nothing ---
: > "$TMP_MAKE_LOG"
if bash "$RC" "$SHA" > "$TMP/out2" 2> "$TMP/err2"; then fail "AC-5: rerun must exit non-zero"; fi
grep -qF "$WT" "$TMP/err2" || fail "AC-5: rerun must name the existing path"
[ "$(git -C "$WT" rev-parse HEAD)" = "$SHA" ] || fail "AC-5: rerun must not touch the existing worktree"
[ -s "$TMP_MAKE_LOG" ] && fail "AC-5: rerun must not run setup/db-check/dev again"
ok "AC-5 rerun: refuses, names the path, deletes nothing"

# --- AC-6: unfetchable body warns yet still starts the run ---
SHA2="$(cd "$TMP/work" && git checkout -q feature && git commit -q --allow-empty -m "second slice" && git rev-parse HEAD)"
SHORT2="$(git -C "$TMP/work" rev-parse --short "$SHA2")"
WT2="$TMP/work-$SHORT2"
: > "$TMP_GH_LOG"; : > "$TMP_MAKE_LOG"
export TMP_GH_PR_OPEN="" TMP_GH_PR_CLOSED="" TMP_GH_FAIL_LIST="1"
bash "$RC" "$SHA2" > "$TMP/out3" 2> "$TMP/err3"
grep -qi "warning" "$TMP/err3" || fail "AC-6: fetch failure must print a warning stating why"
grep -qF -- "-C $WT2 dev" "$TMP_MAKE_LOG" || fail "AC-6: the local run must still start after a fetch failure"
ok "AC-6 fetch failure: warning states why, run still starts"

# --- AC-6 closed fallback: no open PR, closed body prints ---
SHA3="$(cd "$TMP/work" && git checkout -q feature && git commit -q --allow-empty -m "third slice" && git rev-parse HEAD)"
SHORT3="$(git -C "$TMP/work" rev-parse --short "$SHA3")"
WT3="$TMP/work-$SHORT3"
: > "$TMP_GH_LOG"; : > "$TMP_MAKE_LOG"
export TMP_GH_FAIL_LIST="" TMP_GH_PR_OPEN="" TMP_GH_PR_CLOSED="9" TMP_GH_BODY="Closed promotion body"
bash "$RC" "$SHA3" > "$TMP/out4" 2> "$TMP/err4"
grep -qF "Closed promotion body" "$TMP/out4" || fail "closed fallback: most recently closed PR body must print"
grep -qF -- "--state closed" "$TMP_GH_LOG" || fail "closed fallback: must query closed staging->main PRs"
ok "closed fallback: most recently closed body prints"

# --- setup failure stops before db-check/dev ---
SHA4="$(cd "$TMP/work" && git checkout -q feature && git commit -q --allow-empty -m "fourth slice" && git rev-parse HEAD)"
SHORT4="$(git -C "$TMP/work" rev-parse --short "$SHA4")"
WT4="$TMP/work-$SHORT4"
: > "$TMP_GH_LOG"; : > "$TMP_MAKE_LOG"
export TMP_MAKE_FAIL="setup" TMP_GH_PR_OPEN="" TMP_GH_PR_CLOSED="" TMP_GH_BODY="" TMP_GH_FAIL_LIST="" TMP_GH_FAIL_VIEW=""
if bash "$RC" "$SHA4" > "$TMP/out5" 2> "$TMP/err5"; then fail "setup failure must exit non-zero"; fi
grep -qF -- "-C $WT4 setup" "$TMP_MAKE_LOG" || fail "setup failure: make setup must have run"
grep -qF -- "-C $WT4 db-check" "$TMP_MAKE_LOG" && fail "setup failure: make db-check must not run"
grep -qF -- "-C $WT4 dev" "$TMP_MAKE_LOG" && fail "setup failure: make dev must not run"
ok "setup failure: stops before db-check/dev"

# --- db-check failure stops before dev ---
SHA5="$(cd "$TMP/work" && git checkout -q feature && git commit -q --allow-empty -m "fifth slice" && git rev-parse HEAD)"
SHORT5="$(git -C "$TMP/work" rev-parse --short "$SHA5")"
WT5="$TMP/work-$SHORT5"
: > "$TMP_GH_LOG"; : > "$TMP_MAKE_LOG"
export TMP_MAKE_FAIL="db-check"
if bash "$RC" "$SHA5" > "$TMP/out6" 2> "$TMP/err6"; then fail "db-check failure must exit non-zero"; fi
grep -qF -- "-C $WT5 setup" "$TMP_MAKE_LOG" || fail "db-check failure: make setup must have run"
grep -qF -- "-C $WT5 db-check" "$TMP_MAKE_LOG" || fail "db-check failure: make db-check must have run"
grep -qF -- "-C $WT5 dev" "$TMP_MAKE_LOG" && fail "db-check failure: make dev must not run"
ok "db-check failure: stops before dev"
export TMP_MAKE_FAIL=""

echo "all release-candidate self-tests passed"
