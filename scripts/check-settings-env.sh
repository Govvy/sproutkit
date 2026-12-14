#!/usr/bin/env bash
# CONV-CFG-02: every setting in apps/api/src/settings.py must have an entry
# in apps/api/.env.example (commented-out counts as present).
set -euo pipefail
cd "$(dirname "$0")/.."
fail=0
while read -r name; do
  v=$(echo "$name" | tr -d ' :' | tr a-z A-Z)
  if ! grep -qE "^#? *$v=" apps/api/.env.example; then
    echo "missing $v"
    fail=1
  fi
done < <(grep -oE '^    [a-z_0-9]+ *:' apps/api/src/settings.py)
exit $fail
