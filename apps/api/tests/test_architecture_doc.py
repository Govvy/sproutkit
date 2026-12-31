"""docs/ARCHITECTURE.md: the domain model diagrams and the event tables match the code.

A new table or subject fails here until it is documented. The failure names it.
"""

import re
from pathlib import Path

import pytest

import src.models  # noqa: F401 (registers every table)
from src.db.base import Base
from src.events.subjects import ALL, TRANSIENT_SUBJECTS

DOC = (Path(__file__).resolve().parents[3] / "docs" / "ARCHITECTURE.md").read_text()

# `parent ||--o{ child : column`, with the label quoted when it holds a space.
RELATION = re.compile(r'(\w+) (\|\||\|o)--(o\{|o\|) (\w+) : "?(\w+)( \(FK\))?"?')

# The template's own tables. Extension modules (src/extensions.py) and test fixtures
# register theirs from other packages, and those do not belong in the guide.
TABLES = {
    mapper.class_.__tablename__: mapper.class_.__table__
    for mapper in Base.registry.mappers
    if mapper.class_.__module__.startswith("src.models.")
}


@pytest.fixture(autouse=True)
async def _clean_db():
    """Override conftest's DB reset: these tests only read a document."""
    yield


def _section(number: int) -> str:
    return DOC.split(f"\n## {number}. ")[1].split("\n## ")[0]


def _diagram_lines() -> list[str]:
    blocks = re.findall(r"```mermaid\nerDiagram\n(.*?)```", _section(3), re.S)
    return [line.strip() for block in blocks for line in block.strip().splitlines()]


def _relations() -> list[tuple[str, ...]]:
    relations = []
    for line in _diagram_lines():
        # A table with no link to another one stands on a line of its own.
        if re.fullmatch(r"\w+", line):
            continue
        match = RELATION.fullmatch(line)
        assert match, f"section 3: cannot read this diagram line: {line}"
        relations.append(match.groups())
    return relations


def _subjects(heading: str) -> list[str]:
    """Subjects named in the first column of the table that follows `heading`."""
    table = _section(6).split(f"\n{heading}")[1].split("| --- | --- |\n")[1].split("\n\n")[0]
    cells = [row.split("|")[1] for row in table.splitlines()]
    return sorted(name for cell in cells for name in re.findall(r"`(.+?)`", cell))


def test_diagrams_show_every_table():
    drawn = {table for parent, _, _, child, _, _ in _relations() for table in (parent, child)}
    drawn |= {line for line in _diagram_lines() if re.fullmatch(r"\w+", line)}
    missing, unknown = sorted(set(TABLES) - drawn), sorted(drawn - set(TABLES))
    assert not missing, f"add these tables to a diagram in section 3: {missing}"
    assert not unknown, f"section 3 draws tables that do not exist: {unknown}"


def test_diagram_lines_match_the_columns():
    for parent, parent_end, child_end, child, label, fk in _relations():
        line = f"section 3: {parent} -> {child} : {label}"
        assert label in TABLES[child].c, f"{line}: no such column"
        column = TABLES[child].c[label]
        targets = {key.column.table.name for key in column.foreign_keys}
        assert targets == ({parent} if fk else set()), f"{line}: wrong (FK) mark"
        assert (parent_end == "|o") == column.nullable, f"{line}: wrong parent end"
        alone = bool(column.unique) or [column] == list(TABLES[child].primary_key)
        assert (child_end == "o|") == alone, f"{line}: wrong child end"


def test_every_foreign_key_is_drawn():
    drawn = {(child, label) for _, _, _, child, label, fk in _relations() if fk}
    actual = {(t.name, c.name) for t in TABLES.values() for c in t.c if c.foreign_keys}
    missing = sorted(actual - drawn)
    assert not missing, f"draw these foreign keys in section 3, marked (FK): {missing}"


@pytest.mark.parametrize(
    ("heading", "expected"),
    [
        ("Durable subjects", set(ALL) - TRANSIENT_SUBJECTS),
        ("Transient subjects", TRANSIENT_SUBJECTS),
    ],
)
def test_event_tables_list_every_subject_once(heading, expected):
    listed = _subjects(heading)
    missing, unknown = sorted(expected - set(listed)), sorted(set(listed) - expected)
    assert not missing, f"section 6, {heading}: add {missing}"
    assert not unknown, f"section 6, {heading}: remove {unknown}"
    assert len(listed) == len(set(listed)), f"section 6, {heading}: a subject is listed twice"
