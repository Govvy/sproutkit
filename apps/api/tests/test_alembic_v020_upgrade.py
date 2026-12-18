"""A database migrated at v0.2.0 upgrades to the current heads (#1967).

v0.2.0 recorded the template revision 20261122221005 (demo_widgets) and the
project root 20261120132303. The tests rebuild that state without the tag.
"""

from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
V020_REVISIONS = ("20261122221005", "20261120132303")
PROJECT_REVISION = "20261205000000"

# Chained on the current project head, not the root: a project that has added
# its own migrations would otherwise get a second project head here.
PROJECT_MIGRATION = '''"""project migration chained on the project head"""

revision = "{revision}"
down_revision = "{down_revision}"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
'''


def _alembic(db: Path, *args: str, ini: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"}
    cmd = [sys.executable, "-m", "alembic"]
    if ini is not None:
        cmd += ["-c", str(ini)]
    return subprocess.run(
        [*cmd, *args], cwd=API_ROOT, env=env, capture_output=True, text=True, timeout=120
    )


def _ok(result: subprocess.CompletedProcess[str]) -> str:
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout + result.stderr


def _query(db: Path, sql: str) -> list[tuple]:
    with sqlite3.connect(db) as conn:
        return conn.execute(sql).fetchall()


def _versions(db: Path) -> set[str]:
    return {row[0] for row in _query(db, "SELECT version_num FROM alembic_version")}


def _heads(db: Path) -> set[str]:
    out = _ok(_alembic(db, "heads"))
    return {line.split()[0] for line in out.splitlines() if "(head)" in line}


def _tables(db: Path, name: str) -> int:
    return len(_query(db, f"SELECT 1 FROM sqlite_master WHERE type='table' AND name='{name}'"))


@pytest.fixture
def v020_db(tmp_path: Path) -> Path:
    db = tmp_path / "v020.db"
    _ok(_alembic(db, "upgrade", "0020"))
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE demo_widgets (id VARCHAR(36) PRIMARY KEY, workspace_id VARCHAR(36) "
            "NOT NULL, name VARCHAR(100) NOT NULL, created_at DATETIME NOT NULL "
            "DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
        conn.execute("CREATE INDEX ix_demo_widgets_workspace_id ON demo_widgets (workspace_id)")
        conn.execute(
            "INSERT INTO demo_widgets (id, workspace_id, name) VALUES ('w1', 'ws1', 'kept')"
        )
        conn.execute("DELETE FROM alembic_version")
        conn.executemany("INSERT INTO alembic_version VALUES (?)", [(r,) for r in V020_REVISIONS])
    return db


def _project_head(tmp_path: Path) -> str:
    out = _ok(_alembic(tmp_path / "heads.db", "heads"))
    return next(line.split()[0] for line in out.splitlines() if "(project)" in line)


def _chained_ini(tmp_path: Path) -> Path:
    versions = tmp_path / "chained_versions"
    versions.mkdir()
    (versions / f"{PROJECT_REVISION}_chained.py").write_text(
        PROJECT_MIGRATION.format(revision=PROJECT_REVISION, down_revision=_project_head(tmp_path))
    )
    text = (API_ROOT / "alembic.ini").read_text()
    text = re.sub(r"(?m)^script_location = .*$", f"script_location = {API_ROOT / 'alembic'}", text)
    text = re.sub(
        r"(?m)^version_locations = .*$",
        f"version_locations = {API_ROOT / 'alembic/versions'} "
        f"{API_ROOT / 'alembic/project_versions'} {versions}",
        text,
    )
    ini = tmp_path / "alembic.ini"
    ini.write_text(text)
    return ini


def test_v020_database_upgrades_to_current_heads(v020_db: Path) -> None:
    _ok(_alembic(v020_db, "upgrade", "heads"))

    assert _heads(v020_db) == _versions(v020_db)
    assert _tables(v020_db, "demo_widgets") == 1
    assert _query(v020_db, "SELECT name FROM demo_widgets") == [("kept",)]


def test_v020_database_upgrades_with_chained_project_migration(
    v020_db: Path, tmp_path: Path
) -> None:
    ini = _chained_ini(tmp_path)

    heads = _ok(_alembic(v020_db, "heads", ini=ini))
    assert heads.count("(head)") == 2
    assert heads.count("(template)") == 1
    assert heads.count("(project)") == 1
    assert PROJECT_REVISION in heads

    _ok(_alembic(v020_db, "upgrade", "heads", ini=ini))

    assert PROJECT_REVISION in _versions(v020_db)
    assert _query(v020_db, "SELECT name FROM demo_widgets") == [("kept",)]


def test_fresh_database_creates_demo_widgets_once(tmp_path: Path) -> None:
    db = tmp_path / "fresh.db"

    _ok(_alembic(db, "upgrade", "heads"))

    assert _tables(db, "demo_widgets") == 1
    assert _heads(db) == _versions(db)
