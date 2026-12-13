#!/usr/bin/env bash
# Run a promotion candidate locally for click-through verification (#1890).
#
# Usage:
#   make release-candidate SHA=<sha>
#   scripts/release-candidate.sh <sha>
#
# What it does, in order:
#   1. validates SHA (empty or unresolvable exits non-zero with usage,
#      creates nothing),
#   2. creates a sibling worktree at exactly that commit
#      (`<checkout>-<short-sha>` next to the current checkout; refuses
#      naming the path when it already exists, never deletes or reuses),
#   3. runs `make setup` and `make db-check` inside the worktree
#      (stops on failure, nothing is seeded or started),
#   4. prints the latest staging->main promotion PR body
#      (open PR first, else the most recently closed one; control
#      characters stripped keeping newlines/tabs, otherwise verbatim; a
#      warning stating why followed by a continued run when unfetchable),
#   5. `exec make dev` in the worktree so scripts/dev.py keeps its
#      foreground no-orphan teardown (Ctrl-C stops api + web).
#
# API_PORT / WEB_PORT / USE_SQLITE / EMBEDDED_DB_DIR pass through to the
# worktree dev run via the environment (EMBEDDED_DB_DIR defaults to a
# worktree-local dir so the candidate never touches the primary checkout's
# embedded postgres). No push, merge, tag or cleanup logic lives here:
# remove old candidates by hand with `git worktree remove <path>`.
#
# Test hooks (hermetic self-test only, never set by hand):
#   RELEASE_CANDIDATE_ROOT overrides the repo root the worktree is
#   created from; RELEASE_CANDIDATE_NO_EXEC=1 runs `make dev` without
#   exec so the caller can assert afterwards.
set -euo pipefail

SHA="${1:-}"

usage() {
  echo "usage: make release-candidate SHA=<sha>" >&2
}

[ -n "$SHA" ] || { usage; exit 1; }

ROOT="${RELEASE_CANDIDATE_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"

FULL="$(git -C "$ROOT" rev-parse --verify --quiet "$SHA^{commit}" 2>/dev/null || true)"
[ -n "$FULL" ] || { echo "error: cannot resolve SHA '$SHA'" >&2; usage; exit 1; }

SHORT="$(git -C "$ROOT" rev-parse --short "$FULL")"
WT="$(dirname "$ROOT")/$(basename "$ROOT")-$SHORT"

if [ -e "$WT" ]; then
  echo "error: worktree path already exists: $WT (refusing to delete or reuse; remove it with: git worktree remove \"$WT\")" >&2
  exit 1
fi

git -C "$ROOT" worktree add --detach "$WT" "$FULL" >&2

make -C "$WT" setup
make -C "$WT" db-check

print_checklist() {
  if ! command -v gh >/dev/null 2>&1; then
    echo "warning: gh not found — continuing without the promotion checklist" >&2
    return 0
  fi
  local num="" body="" err=""
  if ! num="$(gh pr list --head staging --base main --state open --limit 1 --json number --jq '.[0].number // empty' 2>"$WT/.rc-gh-err")"; then
    err="$(cat "$WT/.rc-gh-err" 2>/dev/null || true)"
    rm -f "$WT/.rc-gh-err"
    echo "warning: could not list open promotion PRs${err:+ ($err)} — continuing without the promotion checklist" >&2
    return 0
  fi
  rm -f "$WT/.rc-gh-err"
  if [ -z "$num" ]; then
    if ! num="$(gh pr list --head staging --base main --state closed --limit 1 --json number --jq '.[0].number // empty' 2>"$WT/.rc-gh-err")"; then
      err="$(cat "$WT/.rc-gh-err" 2>/dev/null || true)"
      rm -f "$WT/.rc-gh-err"
      echo "warning: could not list closed promotion PRs${err:+ ($err)} — continuing without the promotion checklist" >&2
      return 0
    fi
    rm -f "$WT/.rc-gh-err"
  fi
  if [ -z "$num" ]; then
    echo "warning: no staging->main promotion PR found (open or closed) — continuing without the promotion checklist" >&2
    return 0
  fi
  if ! body="$(gh pr view "$num" --json body --jq '.body // empty' 2>"$WT/.rc-gh-err")"; then
    err="$(cat "$WT/.rc-gh-err" 2>/dev/null || true)"
    rm -f "$WT/.rc-gh-err"
    echo "warning: could not fetch promotion PR #$num body${err:+ ($err)} — continuing without the promotion checklist" >&2
    return 0
  fi
  rm -f "$WT/.rc-gh-err"
  if [ -z "$body" ]; then
    echo "warning: promotion PR #$num has an empty body — continuing without the promotion checklist" >&2
    return 0
  fi
  echo "=== Promotion checklist (PR #$num) ==="
  printf '%s\n' "$body" | LC_ALL=C tr -d '\000-\010\013\014\016-\037\177'
  echo "=== end promotion checklist ==="
}

print_checklist

export EMBEDDED_DB_DIR="${EMBEDDED_DB_DIR:-$WT/.embedded-db}"

if [ "${RELEASE_CANDIDATE_NO_EXEC:-}" = "1" ]; then
  make -C "$WT" dev
else
  exec make -C "$WT" dev
fi
