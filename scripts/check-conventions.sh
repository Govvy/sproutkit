#!/usr/bin/env bash
# Checks for the script-enforceable rules in docs/architecture/CONVENTIONS.md
# ("CI check candidates"). #1822 owns the `conventions-check` CI job and the
# EVT/DATA-04/DATA-06 checks; this file holds the #1828 checks and grows as
# sibling issues land.
#
# Usage:
#   scripts/check-conventions.sh        # from repo root
#
# Follows scripts/db-check.sh: `ok` lines on success, `FAIL` naming the file
# and the rule ID on failure, non-zero exit.
set -euo pipefail

cd "$(dirname "$0")/.."

fail=0

echo "==> CONV-AUTH-03: api_key permission checks live in deps.py only"
# `in api_key.permissions` is the authorization check itself; the two lines in
# `workspaces.py` / `auth.py` only report the key's grant, so they stay green
# without pinning. jobs.py:242 and :291 check inside the route (Known
# deviation): allowlisted by file and line, so a moved line goes red instead
# of staying allowlisted. When the jobs routes move into deps.py, delete these.
AUTH_OUT="$(grep -rn "in api_key.permissions" apps/api/src \
  | grep -v "^apps/api/src/api/deps.py" \
  | grep -v -e "^apps/api/src/api/routes/jobs.py:242:" -e "^apps/api/src/api/routes/jobs.py:291:" \
  || true)"
if [ -n "$AUTH_OUT" ]; then
  echo "FAIL: CONV-AUTH-03: api_key permission check outside apps/api/src/api/deps.py:"
  echo "$AUTH_OUT"
  fail=1
else
  echo "    ok: CONV-AUTH-03"
fi

echo "==> CONV-DATA-03: migration file names"
# `make db-check` covers the chain but not the file name, so a hand-written
# `0021_foo.py` passes there. Numbered files are 0001-0020 only; anything else
# is `<14-digit-UTC-timestamp>_<slug>.py` (D-04).
DATA_OUT="$(find apps/api/alembic/versions apps/api/alembic/project_versions -name '*.py' \
  -printf '%f\n' | grep -vE '^(00(0[1-9]|1[0-9]|20)_|[0-9]{14}_)' || true)"
if [ -n "$DATA_OUT" ]; then
  echo "FAIL: CONV-DATA-03: migration file is not 0001-0020 or <timestamp>_<slug>.py:"
  echo "$DATA_OUT"
  fail=1
else
  echo "    ok: CONV-DATA-03"
fi

if [ "$fail" -ne 0 ]; then
  exit 1
fi
echo "PASS: conventions are clean"
