#!/usr/bin/env bash
# Self-test for upgrade-check.sh tag validation: an empty list and an
# unresolvable tag both fail, the tag is named, and no database starts
# (uv is stubbed to fail, so reaching it would also fail the test).
#
# Usage: bash scripts/upgrade-check.test.sh (run from the repository root).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
CHECK="$HERE/upgrade-check.sh"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/upgrade-check-test-XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

fail() { echo "TEST FAIL: $1" >&2; exit 1; }

mkdir -p "$TMP/bin"
printf '#!/usr/bin/env bash\necho "stub uv called: $*" >&2\nexit 99\n' > "$TMP/bin/uv"
chmod +x "$TMP/bin/uv"

run_check() { # <tags-file> — prints output, returns the script's exit code
  local out code
  set +e
  out="$(UPGRADE_TAGS_FILE="$1" PATH="$TMP/bin:$PATH" bash "$CHECK" 2>&1)"
  code=$?
  set -e
  printf '%s\n' "$out"
  return $code
}

printf '# only a comment\n\n' > "$TMP/empty.txt"
out="$(run_check "$TMP/empty.txt")" && fail "empty list passed"
grep -q 'no tags listed' <<<"$out" || fail "empty list message missing: $out"

printf '# list\nv99.99.99\n' > "$TMP/missing.txt"
out="$(run_check "$TMP/missing.txt")" && fail "unresolvable tag passed"
grep -q 'tag v99.99.99 does not resolve' <<<"$out" || fail "tag not named: $out"
grep -q 'stub uv called' <<<"$out" && fail "database toolchain started before validation"

echo "PASS: upgrade-check tag validation"

# A uv warning on stderr (VIRTUAL_ENV set, as on CI runners) must not reach the captured heads.
cat > "$TMP/bin/uv" <<'STUB'
#!/usr/bin/env bash
echo "warning: VIRTUAL_ENV=$VIRTUAL_ENV does not match the project environment path .venv and will be ignored" >&2
printf '20261122221005 (template) (head)\n20991231000000 (project) (head)\n'
STUB
eval "$(grep '^current_heads()' "$CHECK")"
API="$TMP"
heads="$(VIRTUAL_ENV=/nonexistent/venv PATH="$TMP/bin:$PATH" current_heads)"
[ "$(grep -c . <<<"$heads")" -eq 2 ] || fail "stderr warning leaked into heads: $heads"
echo "PASS: upgrade-check heads capture ignores uv stderr"
