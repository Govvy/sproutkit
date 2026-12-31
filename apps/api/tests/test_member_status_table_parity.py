"""The member-status policy tables must agree across the api/web split.

`WorkspaceService` decides suspend / reactivate / transfer per status from three
dicts in `apps/api/src/services/workspaces.py`; the web copy in
`apps/web/src/pages/member-actions.ts` decides the same three without a round
trip. The web tables are `Record<MemberStatus, boolean>`, so a status the domain
gains fails the web build until the table decides it — nothing catches the same
gap on the Python side, or a one-sided edit that flips one half of a pair. This
compares the two sources value for value.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
API_SRC = ROOT / "apps/api/src/services/workspaces.py"
WEB_SRC = ROOT / "apps/web/src/pages/member-actions.ts"

# api: `MemberStatus.ACTIVE.value: True` — web: `active: true`. Each matches a whole
# line (a trailing comment is fine), so a comment that reads like a row is not one.
_ROW_END = r"\s*,?\s*(?:(?:#|//).*)?$"
_API_ROW = re.compile(rf"^\s*MemberStatus\.(\w+)\.value\s*:\s*(True|False){_ROW_END}", re.M)
_WEB_ROW = re.compile(rf"^\s*(\w+)\s*:\s*(true|false){_ROW_END}", re.M)

TABLES = ["TRANSFER_ELIGIBLE", "SUSPEND_ALLOWED", "REACTIVATE_ALLOWED"]


@pytest.fixture(autouse=True)
async def _clean_db():
    """Override conftest's DB reset: this suite only reads the two sources."""
    yield


def _table(source: Path, name: str, row: re.Pattern) -> dict[str, bool]:
    """Extract one flat `{ status: bool }` literal by parsing it as text.

    The two sources have different syntax, so the dict literal is matched as
    text and the rows are read out of the captured body; the pairs are compared
    as data, not evaluated.
    """
    text = source.read_text()
    # Anchored to the line start, so a comment that quotes the declaration is skipped.
    declared = re.search(rf"^(?:export )?(?:const )?_?{name}\b[^\n]*=\s*\{{", text, re.M)
    if declared is None:
        pytest.fail(f"{name} table not found in {source}")
    end = text.find("}", declared.end())
    body = text[declared.end() : end]
    # The tables are flat, so a `{` before the first `}` belongs to the next declaration.
    if end == -1 or "{" in body:
        pytest.fail(f"{name} table in {source} has no closing brace")
    rows = row.findall(body)
    if not rows:
        pytest.fail(f"no rows parsed for {name} in {source}: did the literal change shape?")
    return {status.lower(): value in {"True", "true"} for status, value in rows}


@pytest.mark.parametrize("name", TABLES)
def test_web_table_matches_api(name: str):
    api = _table(API_SRC, name, _API_ROW)
    web = _table(WEB_SRC, name, _WEB_ROW)
    for status in sorted(set(api) | set(web)):
        assert status in api, f"{name}: web decides '{status}', the api table does not"
        assert status in web, f"{name}: api decides '{status}', the web table does not"
        assert api[status] == web[status], (
            f"{name} disagrees on '{status}': "
            f"api _{name} = {api[status]}, web {name} = {web[status]}"
        )


_WEB_TABLES = """\
const SUSPEND_ALLOWED: Record<MemberStatus, boolean> = {
  active: true,
  suspended: false,
};
const REACTIVATE_ALLOWED: Record<MemberStatus, boolean> = {
  active: false,
  suspended: true,
};
"""


@pytest.mark.parametrize(
    ("name", "old", "new", "message"),
    [
        ("SUSPEND_ALLOWED", "SUSPEND_ALLOWED", "RENAMED", "table not found"),
        ("SUSPEND_ALLOWED", "  active: true,\n  suspended: false,\n", "", "no rows parsed"),
        # The first table would otherwise read the second one's rows as its own.
        ("SUSPEND_ALLOWED", "false,\n};", "false,\n", "no closing brace"),
        ("REACTIVATE_ALLOWED", "true,\n};", "true,\n", "no closing brace"),
    ],
)
def test_an_unreadable_table_is_named(tmp_path, name, old, new, message):
    """A table the parser cannot read is reported as that, not as a status one side lacks."""
    source = tmp_path / "member-actions.ts"
    assert old in _WEB_TABLES
    source.write_text(_WEB_TABLES.replace(old, new))
    with pytest.raises(pytest.fail.Exception, match=f"{name}.*{message}|{message}.*{name}") as err:
        _table(source, name, _WEB_ROW)
    assert str(source) in str(err.value)


def test_comments_are_not_read_as_a_table_or_a_row(tmp_path):
    source = tmp_path / "member-actions.ts"
    source.write_text(
        "// see SUSPEND_ALLOWED: Record<MemberStatus, boolean> = {} below\n"
        + _WEB_TABLES.replace("  active: true,\n", "  // note: true\n  active: true, // yes\n")
    )
    assert _table(source, "SUSPEND_ALLOWED", _WEB_ROW) == {"active": True, "suspended": False}
