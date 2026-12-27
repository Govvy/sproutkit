"""Refine-compliant list/getMany query parsing for FastAPI + SQLAlchemy.

Implements the conventions of `@refinedev/simple-rest`:

    GET /{resource}?offset=0&limit=10&sort[]=created_at&order[]=desc
                    &acknowledged=false&created_at_like=foo
    GET /{resource}?ids[]=a&ids[]=b

Both the modern flat style (field=value, `field_ne=`, `field_gte=`,
`field_lte=`, `field_like=`) and the legacy `filter[field][op]=value` style
are accepted. Sort and filter fields are whitelisted per resource (never
trust client input for column names). Total count is returned via the
`X-Total-Count` header.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fastapi import Request
from sqlalchemy import Boolean, DateTime, Integer, Numeric, Select, String
from sqlalchemy.sql import ColumnElement

from src.core.dates import ensure_utc
from src.core.errors import CodedError
from src.services.profile_helpers import escape_like

_COMPARATORS = {
    "eq": lambda c, v: c == v,
    "ne": lambda c, v: c != v,
    "gt": lambda c, v: c > v,
    "gte": lambda c, v: c >= v,
    "lt": lambda c, v: c < v,
    "lte": lambda c, v: c <= v,
    "contains": lambda c, v: c.ilike(f"%{escape_like(str(v))}%", escape="\\"),
    "ncontains": lambda c, v: ~c.ilike(f"%{escape_like(str(v))}%", escape="\\"),
    "startswith": lambda c, v: c.ilike(f"{escape_like(str(v))}%", escape="\\"),
    "endswith": lambda c, v: c.ilike(f"%{escape_like(str(v))}", escape="\\"),
    "in": lambda c, v: c.in_(v),
    "nin": lambda c, v: ~c.in_(v),
    "isnull": lambda c, v: c.is_(None),
    "isnotnull": lambda c, v: c.is_not(None),
}
_TEXT_OPERATORS = frozenset({"contains", "ncontains", "startswith", "endswith"})
_ORDER_OPERATORS = frozenset({"gt", "gte", "lt", "lte"})

# simple-rest >= 6 serializes operators as a suffix on the bare field name
# (e.g. `field_ne=`, `field_like=`); older versions used `filter[field][op]=`.
_FIELD_SUFFIX_OPERATORS = {
    "_ne": "ne",
    "_gte": "gte",
    "_lte": "lte",
    "_like": "contains",
}


@dataclass
class QuerySpec:
    offset: int = 0
    limit: int = 10
    sort_by: list[str] = field(default_factory=list)
    sort_order: list[str] = field(default_factory=list)
    ids: list[str] = field(default_factory=list)
    filters: list[tuple[str, str, str]] = field(default_factory=list)  # (field, op, value)
    # Which sort dialect the client used, recorded by `parse_query` when it
    # detects it. Error messages name the parameters the client actually
    # sent (#1134).
    repeated_sort: bool = False

    def _sort_param_names(self) -> tuple[str, str]:
        return ("sort[]", "order[]") if self.repeated_sort else ("_sort", "_order")

    def validate_sort(self) -> None:
        """Reject a direction list that does not line up with the sort list.

        Called by `parse_query`, `apply_query`, and by the routes that sort
        in their service layer, so a malformed sort query answers the same
        on every route whether the client wrote `sort[]`/`order[]` or
        `_sort`/`_order`.
        """
        if len(self.sort_by) != len(self.sort_order):
            by, order = self._sort_param_names()
            raise InvalidQuery(
                f"{by} and {order} must have the same number of entries", code="query_sort_mismatch"
            )


class InvalidQuery(CodedError):
    code = "invalid_query"


def parse_query(request: Request, *, max_limit: int = 100) -> QuerySpec:
    q = request.query_params
    spec = QuerySpec()
    try:
        # simple-rest server-side pagination (`_start`/`_end`) or the legacy
        # explicit `offset`/`limit`.
        if "_start" in q or "_end" in q:
            start = max(int(q.get("_start", "0")), 0)
            end = int(q.get("_end", str(start + 10)))
            if end <= start:
                raise InvalidQuery("_end must be greater than _start", code="query_range_invalid")
            spec.offset = start
            spec.limit = min(end - start, max_limit)
        else:
            spec.offset = max(int(q.get("offset", 0)), 0)
            spec.limit = min(max(int(q.get("limit", 10)), 1), max_limit)
    except ValueError:
        raise InvalidQuery("offset/limit must be integers", code="query_range_invalid") from None
    # simple-rest sorts with comma-joined `_sort`/`_order`; legacy uses
    # repeated `sort[]`/`order[]`. The dialect is read from either of its
    # parameters, so `_order` on its own is parsed (and rejected by the
    # length guard) rather than falling through to the repeated style and
    # being dropped.
    #
    # Dialect contract (#1059): the primary list path — refine's simple-rest
    # data provider (apps/web) — sends the comma dialect (`_sort`/`_order`,
    # e.g. `?_end=20&_order=desc&_sort=last_message_at&_start=0`). Only the
    # admin provider (apps/web/src/providers/dataProvider.ts) appends
    # repeated `sort[]`/`order[]`. The two spellings must be matched per
    # request; the guards below name the dialect the client actually used.
    repeated = "sort[]" in q or "order[]" in q
    spec.repeated_sort = repeated
    if repeated and ("_sort" in q or "_order" in q):
        # Name the mix here. Falling through reads it as an order with no
        # sort (or the reverse) and reports the length guard, whose message
        # names `sort[]`/`order[]` even when the client sent `_sort`/`_order`.
        raise InvalidQuery(
            "mixing sort[]/order[] with _sort/_order is not supported", code="query_sort_invalid"
        )
    if repeated:
        sort_by, orders = q.getlist("sort[]"), q.getlist("order[]")
    else:
        sort_by = q.get("_sort", "").split(",")
        orders = q.get("_order", "").split(",")
    # An empty entry names no column, so it drops in both dialects: `_sort=,`
    # and `?sort[]=` both mean no sort.
    spec.sort_by = [s for s in sort_by if s]
    spec.sort_order = [o for o in orders if o]
    spec.sort_order.extend(["asc"] * (len(spec.sort_by) - len(spec.sort_order)))
    # `apply_query` compares the direction against the literals "desc"/"asc",
    # so normalize the client's value once here rather than at both call sites
    # (the leading term and the `id` tiebreaker). `DESC` is the SQL convention a
    # client may well send; unnormalized it took the `else` branch and sorted
    # ascending, silently.
    spec.sort_order = [o.strip().lower() for o in spec.sort_order]
    # The length guard runs before the direction check so an order-only
    # malformed query answers the length guard in both dialects regardless
    # of the direction value (#1134). Service-layer routes re-run it after
    # mutating the spec.
    spec.validate_sort()
    # `apply_query` reads anything but "desc" as ascending, so a misspelled
    # direction would come back 200 and oldest-first with nothing to notice.
    for o in spec.sort_order:
        if o not in ("asc", "desc"):
            raise InvalidQuery(
                f"sort order must be 'asc' or 'desc': {o}", code="query_sort_invalid"
            )
    spec.ids = q.getlist("ids[]")
    if not spec.ids and "id" in q:  # simple-rest getMany sends repeated `id=`
        spec.ids = q.getlist("id")
    for key, value in q.multi_items():
        if key == "q":
            continue  # cross-field search handled by the caller, not a column filter
        if key.startswith("filter[") and key.endswith("]"):
            field_name = key[len("filter[") : -1]
            if field_name.endswith("]"):
                op, _, inner = field_name.rpartition("[")
                spec.filters.append((inner, op, value))
            else:
                spec.filters.append((field_name, "eq", value))
        elif key in (
            "offset",
            "limit",
            "sort[]",
            "order[]",
            "ids[]",
            "_start",
            "_end",
            "_sort",
            "_order",
            "id",
        ):
            continue  # control params already parsed above
        else:
            for suffix, op in _FIELD_SUFFIX_OPERATORS.items():
                if key.endswith(suffix):
                    spec.filters.append((key[: -len(suffix)], op, value))
                    break
            else:
                spec.filters.append((key, "eq", value))
    return spec


_BOOLEANS = {"true": True, "1": True, "false": False, "0": False}


def _coerce(column: ColumnElement, value: str) -> Any:
    """Convert a query value to the type of its column.

    The column decides, not the look of the value: Postgres refuses to compare
    a boolean with text or text with a number, and a workspace may be called
    "2026". SQLite accepts both, so only Postgres shows the mistake.
    """
    try:
        if isinstance(column.type, Boolean):
            return _BOOLEANS[value.strip().lower()]
        if isinstance(column.type, DateTime):
            return ensure_utc(datetime.fromisoformat(value))
        if isinstance(column.type, Integer):
            return int(value)
        if isinstance(column.type, Numeric):
            return float(value)
    except (KeyError, ValueError):
        raise InvalidQuery(
            f"invalid value for {column.key}: {value}", code="query_value_invalid"
        ) from None
    return value


def _filter_value(column: ColumnElement, op: str, value: str) -> Any:
    if op in ("isnull", "isnotnull"):
        return None  # these compare with nothing
    if op in ("in", "nin"):
        return [_coerce(column, item) for item in value.split(",") if item]
    is_text = op in _TEXT_OPERATORS
    if (is_text and not isinstance(column.type, String)) or (
        op in _ORDER_OPERATORS and isinstance(column.type, Boolean)
    ):
        raise InvalidQuery(
            f"operator {op} does not work on field: {column.key}",
            code="query_operator_unsupported",
        )
    return value if is_text else _coerce(column, value)


# The common "newest first" list order, for routes that want one.
CREATED_DESC = (("created_at", "desc"),)


def apply_query(
    stmt: Select,
    model: type,
    spec: QuerySpec,
    *,
    sortable: set[str],
    filterable: set[str],
    default_sort: tuple[tuple[str, str], ...] = (),
) -> Select:
    """Apply filters, ids and ordering to `stmt`.

    `default_sort` is the order used when the caller sent no `sort[]`/`_sort`;
    a caller's terms win over it.
    """
    for fname, op, value in spec.filters:
        if fname not in filterable:
            raise InvalidQuery(f"filter on unknown field: {fname}", code="query_field_unknown")
        column = getattr(model, fname)
        if op not in _COMPARATORS:
            raise InvalidQuery(
                f"unsupported filter operator: {op}", code="query_operator_unsupported"
            )
        stmt = stmt.where(_COMPARATORS[op](column, _filter_value(column, op, value)))
    if spec.ids:
        stmt = stmt.where(model.id.in_(spec.ids))
    # A caller that sent no sort gets the route default whole: a stray
    # `order[]` with no `sort[]` cannot desynchronise the `zip(strict=True)`
    # below, so the length guard only runs on an explicit sort.
    if spec.sort_by:
        spec.validate_sort()
    # Resolved together: `zip(..., strict=True)` below consumes the two lists as
    # a pair, so independent fallbacks can desynchronise and 500.
    if spec.sort_by:
        sort_by, sort_order = list(spec.sort_by), list(spec.sort_order)
    else:
        sort_by, sort_order = [f for f, _ in default_sort], [o for _, o in default_sort]
    for fname, order in zip(sort_by, sort_order, strict=True):
        if fname not in sortable:
            raise InvalidQuery(f"sort on unknown field: {fname}", code="query_field_unknown")
        column = getattr(model, fname)
        stmt = stmt.order_by(column.desc() if order == "desc" else column.asc())
    # A unique column last makes the order total, so offset/limit paging can
    # neither repeat nor skip a row when the leading terms tie. Only where an
    # order already exists: making one up is not this helper's call.
    if sort_by and "id" not in sort_by:
        last = sort_order[-1] if sort_order else "asc"
        stmt = stmt.order_by(model.id.desc() if last == "desc" else model.id.asc())
    return stmt
