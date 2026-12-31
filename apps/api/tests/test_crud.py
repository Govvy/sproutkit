"""Every public helper in `api/crud.py` must have a caller under `src/`.

`run_list` (issue #859) was the counterexample: an unscoped generic runner whose count
chain stripped only `order_by(None)`, so a caller passing an already-paged statement got
the page size back as the total. It had zero callers, so no test caught it. This guard
fails at the definition instead.

A helper used only inside `crud.py` counts as uncalled: inline it or move it. A public
method of a class there needs a caller too, but one inside `crud.py` will do.
"""

import ast
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import Request
from sqlalchemy import select

from src.api.crud import InvalidQuery, _filter_value, apply_query, parse_query
from src.models.core import Notification
from src.models.webhook import WebhookDelivery
from src.models.workspace import User

_MOMENT = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)

SRC = Path(__file__).resolve().parents[1] / "src"
CRUD = SRC / "api" / "crud.py"


@pytest.fixture(autouse=True)
async def _clean_db():
    """Override conftest's DB reset: this suite only reads source files."""
    yield


def _read(path):
    return path.read_text(encoding="utf-8")


def _referenced(tree):
    """Every name a module mentions as an attribute or an import target."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            for alias in node.names:
                found.add(alias.name.split(".")[-1])
                found.add(alias.asname or alias.name)
    return found


def _public_defs(body):
    return {
        node
        for node in body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        and not node.name.startswith("_")
    }


def uncalled(src, crud):
    """Public names `crud` defines that no other module under `src` mentions.

    A public method is held to less: a mention inside `crud.py` is enough, because
    a method cannot be inlined or moved away from the class that owns it.
    """
    tree = ast.parse(_read(crud))
    helpers = _public_defs(tree.body)
    methods = {
        method.name
        for helper in helpers
        if isinstance(helper, ast.ClassDef)
        for method in _public_defs(helper.body)
    }
    callers = set()
    for path in src.rglob("*.py"):
        if path != crud:
            callers |= _referenced(ast.parse(_read(path)))
    # ponytail: an import counts even when the module never calls it, because ruff's
    # F401 fails an import the module never uses, so a bare name that shadows a crud
    # helper (a local or a parameter) is not a caller. Ceiling: a name reached only
    # through a string, getattr, a star import (ruff's F403 fails those) or locals().
    # The other way round, a same-named attribute or import of anything else under
    # `src` (`Thing.helper`) counts as a caller, so a dead helper with a common name
    # can pass. Upgrade path: resolve the imports and require an `ast.Call`.
    return ({helper.name for helper in helpers} - callers) | (methods - callers - _referenced(tree))


def _tree(tmp_path, crud_src, siblings=None):
    """A synthetic `src/` holding `api/crud.py` plus one sibling module per filename."""
    src = tmp_path / "src"
    (src / "api").mkdir(parents=True)
    (src / "api" / "crud.py").write_text(crud_src, encoding="utf-8")
    for filename, body in (siblings or {}).items():
        (src / filename).write_text(body, encoding="utf-8")
    return src


def test_no_uncalled_public_helpers_in_crud():
    dead = uncalled(SRC, CRUD)
    assert dead == set(), f"uncalled helpers in api/crud.py: {sorted(dead)}"


def test_comment_mentioning_a_helper_is_not_a_caller(tmp_path):
    """#946: an import or an attribute counts; a docstring, a comment or a string does not."""
    src = _tree(
        tmp_path,
        "def helper():\n    return 1\n",
        {"routes.py": '"""Call helper() to page a list."""\n# helper()\nLIT = "helper()"\n'},
    )
    assert uncalled(src, src / "api" / "crud.py") == {"helper"}


def test_aliased_import_counts_as_a_caller(tmp_path):
    src = _tree(
        tmp_path,
        "def helper():\n    return 1\n",
        {"routes.py": "from api.crud import helper as h\n\nh()\n"},
    )
    assert uncalled(src, src / "api" / "crud.py") == set()


@pytest.mark.parametrize(
    "caller",
    [
        "import api.crud\n\napi.crud.helper()\n",
        "from api import crud\n\ncrud.helper()\n",
    ],
)
def test_module_attribute_call_counts_as_a_caller(tmp_path, caller):
    src = _tree(tmp_path, "def helper():\n    return 1\n", {"routes.py": caller})
    assert uncalled(src, src / "api" / "crud.py") == set()


def test_helper_called_only_inside_crud_is_reported(tmp_path):
    """The self-exclusion is a rule, not an oversight: an internal-only helper is dead."""
    crud = "def outer():\n    return inner()\n\n\ndef inner():\n    return 1\n"
    src = _tree(tmp_path, crud, {"routes.py": "from api.crud import outer\n\nouter()\n"})
    assert uncalled(src, src / "api" / "crud.py") == {"inner"}


def test_uncalled_method_on_a_public_class_is_reported(tmp_path):
    """A method called only from inside `crud.py` is alive; one called nowhere is not."""
    crud = (
        "class Spec:\n"
        "    def used_by_a_route(self):\n        return 1\n\n"
        "    def used_in_crud(self):\n        return 1\n\n"
        "    def unused(self):\n        return 1\n\n"
        "    def _private(self):\n        return 1\n\n\n"
        "def parse():\n    return Spec().used_in_crud()\n"
    )
    routes = "from api.crud import Spec, parse\n\nparse()\nSpec().used_by_a_route()\n"
    src = _tree(tmp_path, crud, {"routes.py": routes})
    assert uncalled(src, src / "api" / "crud.py") == {"unused"}


def test_bare_name_without_an_import_is_not_a_caller(tmp_path):
    """A local named like a crud helper is not that helper: only imports and attributes count."""
    routes = "def helper():\n    return 1\n\n\ndef route(helper):\n    return helper()\n"
    src = _tree(tmp_path, "def helper():\n    return 1\n", {"routes.py": routes})
    assert uncalled(src, src / "api" / "crud.py") == {"helper"}


def test_reads_are_utf8_under_an_ascii_locale(tmp_path):
    """The guard must not fail on a non-ASCII source file before it reaches its verdict."""
    src = _tree(
        tmp_path,
        "def helper():\n    return 1\n",
        {"routes.py": '"""café — naïve."""\nfrom api.crud import helper\n\nhelper()\n'},
    )
    code = "import sys\nfrom pathlib import Path as P\nfrom tests.test_crud import uncalled\n"
    code += "print(sorted(uncalled(*map(P, sys.argv[1:]))))"
    done = subprocess.run(
        [sys.executable, "-c", code, str(src), str(src / "api" / "crud.py")],
        cwd=Path(__file__).resolve().parents[1],
        env={
            **os.environ,
            "LC_ALL": "C",
            "LANG": "C",
            "PYTHONUTF8": "0",
            "PYTHONCOERCECLOCALE": "0",
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"


# --- apply_query: the id tiebreaker (#849) ----------------------------------


@pytest.mark.parametrize(
    ("query", "order"),
    [
        ("sort[]=name&order[]=asc", "roles.name ASC, roles.id ASC"),
        ("sort[]=name&order[]=desc", "roles.name DESC, roles.id DESC"),
        # Mixed directions: ties follow the last term, not the first.
        (
            "sort[]=name&order[]=desc&sort[]=created_at&order[]=asc",
            "roles.name DESC, roles.created_at ASC, roles.id ASC",
        ),
        # An explicit id sort is already total.
        ("sort[]=id&order[]=desc", "roles.id DESC"),
        # No sort: the order the route set is left alone.
        ("", "roles.system DESC"),
    ],
)
def test_tiebreaker_applies_to_any_model(query, order):
    """The HTTP tests pin it for `ApiKey`; every other list route shares this helper."""
    from sqlalchemy import select

    from src.api.crud import apply_query
    from src.models.workspace import Role

    spec, err = _parse(query)
    assert err is None
    stmt = select(Role) if query else select(Role).order_by(Role.system.desc())
    stmt = apply_query(stmt, Role, spec, sortable={"id", "name", "created_at"}, filterable=set())
    assert str(stmt).split("ORDER BY ")[1] == order


# --- parser: sort-dialect symmetry (#1057, #1013, #1134) -------------------


def _parse(query_string: str):
    """Run `parse_query` against a stub request; returns (spec, InvalidQuery|None)."""
    from starlette.requests import Request

    from src.api.crud import parse_query

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [],
        "query_string": query_string.encode(),
    }
    try:
        return parse_query(Request(scope)), None
    except InvalidQuery as exc:
        return None, str(exc)


def test_parse_rejects_order_only_in_both_dialects():
    """#1013 made `_order=desc` alone reject; #1134 makes it name the dialect.

    Symmetry: the same order-only query in the repeated dialect must reject
    with the same message shape, with the parameter names following the
    dialect the client actually used.
    """
    spec, err = _parse("_order=desc")
    assert spec is None
    assert err == "_sort and _order must have the same number of entries", err

    spec, err = _parse("order[]=desc")
    assert spec is None
    assert err == "sort[] and order[] must have the same number of entries", err


def test_parse_order_only_length_guard_beats_direction_check():
    """Which message an order-only query answers must not depend on the
    direction value: a bogus direction gets the same length guard (#1134)."""
    spec, err = _parse("_order=sideways")
    assert spec is None
    assert err == "_sort and _order must have the same number of entries", err

    spec, err = _parse("order[]=sideways")
    assert spec is None
    assert err == "sort[] and order[] must have the same number of entries", err


def test_parse_sort_dialect_symmetry_for_well_formed_queries():
    """Well-formed sort pairs parse identically in both dialects (#1013)."""
    comma, _ = _parse("_sort=name,created_at&_order=desc,asc")
    repeated, _ = _parse("sort[]=name&sort[]=created_at&order[]=desc&order[]=asc")
    assert comma.sort_by == repeated.sort_by == ["name", "created_at"]
    assert comma.sort_order == repeated.sort_order == ["desc", "asc"]


@pytest.mark.parametrize(
    ("column", "op", "value", "expected"),
    [
        (User.is_active, "eq", "true", True),
        (User.is_active, "ne", "0", False),
        (User.is_active, "in", "true,false", [True, False]),
        # Text stays text, however much it looks like a number.
        (User.email, "eq", "2026", "2026"),
        (User.email, "eq", "inf", "inf"),
        (User.email, "in", "1,2", ["1", "2"]),
        (User.email, "contains", "2026", "2026"),
        (Notification.acknowledged_at, "gte", "2026-01-02T03:04:05Z", _MOMENT),
        (Notification.acknowledged_at, "gte", "2026-01-02T03:04:05", _MOMENT),
        (Notification.acknowledged_at, "isnull", "", None),
        (WebhookDelivery.response_status, "eq", "404", 404),
    ],
)
def test_filter_values_take_the_type_of_their_column(column, op, value, expected):
    """Postgres answers a mismatch with an error; SQLite, used by this suite,
    does not, so the converted value itself is checked."""
    converted = _filter_value(column, op, value)
    assert converted == expected
    assert type(converted) is type(expected)


@pytest.mark.parametrize(
    ("column", "query", "code"),
    [
        (User.is_active, "is_active=maybe", "query_value_invalid"),
        (User.is_active, "is_active_like=tr", "query_operator_unsupported"),
        (User.is_active, "is_active_gte=true", "query_operator_unsupported"),
        (Notification.acknowledged_at, "acknowledged_at_gte=soon", "query_value_invalid"),
        (WebhookDelivery.response_status, "response_status=ok", "query_value_invalid"),
    ],
)
def test_filter_values_that_do_not_fit_are_refused(column, query, code):
    with pytest.raises(InvalidQuery) as refused:
        apply_query(
            select(column.class_),
            column.class_,
            parse_query(Request({"type": "http", "query_string": query.encode()})),
            sortable=set(),
            filterable={column.key},
        )
    assert refused.value.code == code
