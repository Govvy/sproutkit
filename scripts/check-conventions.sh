#!/usr/bin/env bash
# Checks for the script-enforceable rules in docs/architecture/CONVENTIONS.md
# ("CI check candidates"): CONV-EVT-02, 05, 06 and CONV-DATA-04, 06 (#1822),
# CONV-AUTH-03 and CONV-DATA-03 (#1828). Run in CI by the `conventions-check`
# job in .github/workflows/ci.yml.
#
# Usage:
#   scripts/check-conventions.sh        # from repo root, or `make conventions-check`
#
# Follows scripts/db-check.sh: `ok` lines on success, `FAIL` naming the file
# and the rule ID on failure, non-zero exit. Runs with GNU or BSD grep/find
# (CI and macOS alike); the one multi-line pattern uses perl.
#
# Known deviations are allowlisted by file AND line, so a moved line goes red
# instead of staying allowlisted. When one goes red after an unrelated edit
# above it, update the line here and in CONVENTIONS.md "Known deviations"
# together; when the deviation is fixed, delete both.
set -euo pipefail

cd "$(dirname "$0")/.."

fail=0

# Run a grep-like command, treating "no match" (exit 1) as success. Any other
# non-zero exit (bad pattern, missing path, unsupported flag) is re-raised, so
# a broken check aborts the script instead of reporting `ok`.
nomatch_ok() {
  local rc=0
  "$@" || rc=$?
  if [ "$rc" -gt 1 ]; then
    echo "ERROR: '$*' exited $rc" >&2
    return "$rc"
  fi
}

# report RULE MESSAGE OUTPUT — print ok, or FAIL with the offending lines.
report() {
  if [ -n "$3" ]; then
    echo "FAIL: $1: $2:"
    echo "$3"
    fail=1
  else
    echo "    ok: $1"
  fi
}

echo "==> CONV-AUTH-03: api_key permission checks live in deps.py only"
# `in api_key.permissions` is the authorization check itself; the two lines in
# `workspaces.py` / `auth.py` only report the key's grant, so they stay green
# without pinning. jobs.py:242 and :291 check inside the route (Known
# deviation): allowlisted by file and line. When the jobs routes move into
# deps.py, delete these.
OUT="$(nomatch_ok grep -rn "in api_key.permissions" apps/api/src \
  | nomatch_ok grep -v "^apps/api/src/api/deps.py" \
  | nomatch_ok grep -v -e "^apps/api/src/api/routes/jobs.py:242:" -e "^apps/api/src/api/routes/jobs.py:291:")"
report CONV-AUTH-03 "api_key permission check outside apps/api/src/api/deps.py" "$OUT"

echo "==> CONV-EVT-02: subjects are Subjects.* constants, not string literals"
# The rule's Check is `grep -rPzl` (GNU only). perl runs the same pattern over
# each whole file, so a call split across lines is still caught, and prints
# file:line for each match.
OUT="$(find apps/api/src -name '*.py' -exec perl -0777 -ne '
  while (/\.publish\(\s*[bBfFrRuU]*[\x27\x22]|publish_event\(\s*[\w.]+,\s*[bBfFrRuU]*[\x27\x22]/g) {
    my $line = (substr($_, 0, $-[0]) =~ tr/\n//) + 1;
    print "$ARGV:$line\n";
  }' {} +)"
report CONV-EVT-02 "publish with a string-literal subject" "$OUT"
# services/conversations.py:803 builds `Subjects.CONVERSATIONS + ".renamed"`
# behind a dead hasattr fallback (Known deviation).
OUT="$(nomatch_ok grep -rnE "Subjects\.[A-Z_0-9]+ *\+" apps/api/src \
  | nomatch_ok grep -v "^apps/api/src/services/conversations.py:803:")"
report CONV-EVT-02 "subject built by concatenating a Subjects constant" "$OUT"

echo "==> CONV-EVT-05: nats is imported only inside events/"
OUT="$(nomatch_ok grep -rnE "^\s*(import nats|from nats)" apps/api/src \
  | nomatch_ok grep -v "^apps/api/src/events/")"
report CONV-EVT-05 "nats imported outside apps/api/src/events/" "$OUT"

echo "==> CONV-EVT-06: nothing outside events/ calls .subscribe("
OUT="$(nomatch_ok grep -rn "\.subscribe(" apps/api/src \
  | nomatch_ok grep -v "^apps/api/src/events/")"
report CONV-EVT-06 ".subscribe( called outside apps/api/src/events/" "$OUT"

echo "==> CONV-DATA-03: migration file names"
# `make db-check` covers the chain but not the file name, so a hand-written
# `0021_foo.py` passes there. Numbered files are 0001-0020 only; anything else
# is `<14-digit-UTC-timestamp>_<slug>.py` (D-04).
OUT="$(find apps/api/alembic/versions apps/api/alembic/project_versions -name '*.py' \
  | sed 's#.*/##' \
  | nomatch_ok grep -vE '^(00(0[1-9]|1[0-9]|20)_|[0-9]{14}_)')"
report CONV-DATA-03 "migration file is not 0001-0020 or <timestamp>_<slug>.py" "$OUT"

echo "==> CONV-DATA-04: no naive datetimes"
OUT="$(nomatch_ok grep -rnE "utcnow\(|datetime\.now\(\)" apps/api/src)"
report CONV-DATA-04 "naive datetime (use now_utc() from core/dates.py)" "$OUT"

echo "==> CONV-DATA-06: settings are read through settings.py, not os.environ"
# db/embedded.py:25 and extensions.py:30 read the environment directly (Known
# deviations).
OUT="$(nomatch_ok grep -rnE "os\.environ|os\.getenv" apps/api/src \
  | nomatch_ok grep -v -e "^apps/api/src/db/embedded.py:25:" -e "^apps/api/src/extensions.py:30:")"
report CONV-DATA-06 "environment read outside apps/api/src/settings.py" "$OUT"

if [ "$fail" -ne 0 ]; then
  exit 1
fi
echo "PASS: conventions are clean"
