#!/usr/bin/env bash
# Upgrade test: every tag in scripts/upgrade-tags.txt must upgrade to this tree.
#
# Usage:
#   scripts/upgrade-check.sh   # from repo root; uses scratch embedded postgres
#
# Per tag, in a fresh scratch database:
#   1. builds the tag's database with the tag's own migrations (its apps/api,
#      extracted with `git archive`, run with the current virtualenv);
#   2. seeds one `workspaces` row and one `demo_widgets` row;
#   3. adds a no-op project migration chained on the tag's project head, the
#      way a derived project's own migration would be;
#   4. runs `make api-migrate` from the current tree;
#   5. asserts the chained revision is recorded, one template head and one
#      project head, both seeded rows unchanged, and `alembic check` reports
#      no drift on the upgraded database.
# After the last tag, `make db-check` runs once on the unmodified tree.
#
# The seed tables must exist in every listed tag. UPGRADE_TAGS_FILE overrides
# the tag list (for the self-test). DATABASE_URL and USE_SQLITE are blanked so
# a developer's local settings cannot send the writes to a real database.
set -uo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
API="$REPO/apps/api"
TAGS_FILE="${UPGRADE_TAGS_FILE:-$REPO/scripts/upgrade-tags.txt}"
CHAINED_REV="20991231000000"
CHAINED_FILE="$API/alembic/project_versions/${CHAINED_REV}_upgrade_check.py"

export DATABASE_URL=
export USE_SQLITE=

WORK="$(mktemp -d "${TMPDIR:-/tmp}/saas-upgrade-XXXXXX")"
trap 'rm -rf "$WORK"; rm -f "$CHAINED_FILE"' EXIT

TAGS="$(grep -vE '^[[:space:]]*(#|$)' "$TAGS_FILE" 2>/dev/null | tr -d '[:blank:]' || true)"
if [ -z "$TAGS" ]; then
  echo "FAIL: no tags listed in $TAGS_FILE"
  exit 1
fi
MISSING=0
for tag in $TAGS; do
  if ! git rev-parse --verify --quiet "$tag^{commit}" >/dev/null; then
    echo "FAIL: tag $tag does not resolve (fetch tags: git fetch --tags)"
    MISSING=1
  fi
done
[ "$MISSING" -eq 0 ] || exit 1

SQL_PY="$WORK/sql.py"
cat > "$SQL_PY" <<'PY'
import asyncio
import sys
import uuid

import asyncpg

from src.db.embedded import embedded_uri

WORKSPACE_ID = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
WIDGET_ID = uuid.UUID("00000000-0000-0000-0000-0000000000b1")
USER_ID = uuid.UUID("00000000-0000-0000-0000-0000000000c1")


async def main(mode: str, revision: str) -> None:
    conn = await asyncpg.connect(embedded_uri().replace("+asyncpg", ""))
    try:
        if mode == "seed":
            await conn.execute(
                "INSERT INTO workspaces (id, name, slug, created_by_user_id)"
                " VALUES ($1, 'Upgrade check', 'upgrade-check', $2)",
                WORKSPACE_ID,
                USER_ID,
            )
            await conn.execute(
                "INSERT INTO demo_widgets (id, workspace_id, name) VALUES ($1, $2, 'upgrade widget')",
                WIDGET_ID,
                WORKSPACE_ID,
            )
            return
        versions = {r[0] for r in await conn.fetch("SELECT version_num FROM alembic_version")}
        if revision not in versions:
            raise SystemExit(f"revision {revision} not recorded, found {sorted(versions)}")
        slug = await conn.fetchval("SELECT slug FROM workspaces WHERE id = $1", WORKSPACE_ID)
        widget = await conn.fetchval("SELECT name FROM demo_widgets WHERE id = $1", WIDGET_ID)
        if (slug, widget) != ("upgrade-check", "upgrade widget"):
            raise SystemExit(f"seeded rows changed: workspace slug={slug!r}, widget name={widget!r}")
    finally:
        await conn.close()


asyncio.run(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ""))
PY

write_chained_migration() { # <down_revision>
  cat > "$CHAINED_FILE" <<PY
"""upgrade-check: no-op project migration chained on the previous tag's project head"""

revision = "$CHAINED_REV"
down_revision = "$1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
PY
}

# Runs a command, printing its output only on failure.
quiet() { # <log> <command...>
  local log="$1"
  shift
  "$@" >"$log" 2>&1 || { cat "$log"; return 1; }
}

# stderr is dropped: uv warns there when VIRTUAL_ENV differs from the project environment.
current_heads() { (cd "$API" && uv run alembic heads 2>/dev/null); }

check_tag() { # <tag>
  local tag="$1" dir="$WORK/$1" log="$WORK/$1.log" old_env head_old
  mkdir -p "$dir/old"
  export EMBEDDED_DB_DIR="$dir/pgdata"
  old_env="$API/.venv"

  echo "==> $tag"
  git archive "$tag" apps/api | tar -x -C "$dir/old" || { echo "FAIL $tag: extracting the tag"; return 1; }
  old_alembic() { (cd "$dir/old/apps/api" && UV_PROJECT_ENVIRONMENT="$old_env" uv run --no-sync alembic "$@"); }

  quiet "$log" old_alembic upgrade heads || { echo "FAIL $tag: building old database"; return 1; }
  head_old="$(old_alembic heads 2>/dev/null | awk '/\(project\)/ {print $1}')"
  [ -n "$head_old" ] || { echo "FAIL $tag: building old database (no project head in the tag)"; return 1; }
  (cd "$API" && quiet "$log" uv run python "$SQL_PY" seed) || { echo "FAIL $tag: seeding old database"; return 1; }

  write_chained_migration "$head_old"
  quiet "$log" make -C "$REPO" api-migrate || { echo "FAIL $tag: upgrade to HEAD"; return 1; }

  local heads
  heads="$(current_heads)"
  if [ "$(grep -cF '(template)' <<<"$heads")" -ne 1 ] || [ "$(grep -cF '(project)' <<<"$heads")" -ne 1 ] \
    || [ "$(grep -c . <<<"$heads")" -ne 2 ]; then
    echo "FAIL $tag: upgrade to HEAD (expected one template head and one project head, found:)"
    echo "$heads"
    return 1
  fi
  (cd "$API" && quiet "$log" uv run python "$SQL_PY" verify "$CHAINED_REV") \
    || { echo "FAIL $tag: upgrade to HEAD (upgraded database content)"; return 1; }
  (cd "$API" && quiet "$log" uv run alembic check) \
    || { echo "FAIL $tag: upgraded schema differs from the models"; return 1; }
  rm -f "$CHAINED_FILE"
  echo "    ok: $tag"
}

FAILED=""
for tag in $TAGS; do
  check_tag "$tag" || FAILED="$FAILED $tag"
  rm -f "$CHAINED_FILE"
done

echo "==> db-check on the current tree"
make -C "$REPO" db-check || FAILED="$FAILED db-check"

if [ -n "$FAILED" ]; then
  echo "FAIL:$FAILED"
  exit 1
fi
echo "PASS: every listed tag upgrades to this tree"
