"""Second gate: the plan is well-formed (plan.py); is it allowed on THIS table?

Collects every problem instead of stopping at the first, so one retry to the LLM can fix them all.
"""
from __future__ import annotations

from .errors import Issue, PlanRejected
from .limits import DEFAULT_LIMITS, Limits
from .plan import ComputePlan, Filter, parse_plan
from .schema_map import (BLOCKED_KINDS, GROUPABLE_KINDS, NUMERIC_KINDS, ORDERED_KINDS,
                         ColumnKind, TableSchema)
from .values import parse_date, parse_number

_ORDERED_FILTER_OPS = {"gt", "gte", "lt", "lte", "between"}
_NUMERIC_ONLY_METRICS = {"sum", "avg", "median"}
_ORDERED_METRICS = {"min", "max"}


def _scalars(f: Filter) -> list:
    if f.value is not None:
        return [f.value]
    return list(f.values or [])


def validate_plan(plan: ComputePlan, schema: TableSchema, *, n_rows: int | None = None,
                  limits: Limits = DEFAULT_LIMITS) -> None:
    issues: list[Issue] = []
    add = lambda code, path="": issues.append(Issue(code, path))

    if n_rows is not None and n_rows > limits.max_table_rows:
        add("TABLE_TOO_LARGE")

    if plan.kind == "dashboard":
        if len(plan.panels) > limits.max_panels:
            add("LIMIT_EXCEEDED", "panels")
        for i in range(min(len(plan.panels), limits.max_panels)):
            try:
                validate_plan(plan.panel_plan(i), schema, n_rows=n_rows, limits=limits)
            except PlanRejected as e:
                issues.extend(Issue(x.code, f"panels[{i}]" + ("." + x.path if x.path else "")) for x in e.issues)
        if issues:
            raise PlanRejected(issues)
        return

    # ---- complexity ----------------------------------------------------------------------
    if len(plan.filters) > limits.max_filters: add("LIMIT_EXCEEDED", "filters")
    if len(plan.metrics) > limits.max_metrics: add("LIMIT_EXCEEDED", "metrics")
    if len(plan.group_by) > limits.max_group_by: add("LIMIT_EXCEEDED", "group_by")
    if len(plan.order_by) > limits.max_order_by: add("LIMIT_EXCEEDED", "order_by")
    if plan.limit is not None and plan.limit > limits.max_output_rows: add("LIMIT_EXCEEDED", "limit")
    if len(plan.derive) > limits.max_derive: add("LIMIT_EXCEEDED", "derive")
    score = len(plan.derive) + len(plan.filters) + len(plan.metrics) + 2 * len(plan.group_by) + len(plan.order_by)
    if score > limits.max_complexity: add("LIMIT_EXCEEDED")

    def column_of(alias: str, path: str):
        spec = schema.get(alias)
        if spec is None:
            add("UNKNOWN_ALIAS", path)
            return None
        if spec.kind in BLOCKED_KINDS:
            add("SECRET_COLUMN", path)
            return None
        return spec

    # ---- filters -------------------------------------------------------------------------
    for i, f in enumerate(plan.filters):
        p = f"filters[{i}]"
        spec = column_of(f.column, f"{p}.column")
        vals = _scalars(f)
        if len(vals) > limits.max_in_values: add("LIMIT_EXCEEDED", f"{p}.values")
        if any(isinstance(v, str) and len(v) > limits.max_value_len for v in vals):
            add("LIMIT_EXCEEDED", f"{p}.value")
        if spec is None:
            continue
        if f.op in _ORDERED_FILTER_OPS and spec.kind not in ORDERED_KINDS:
            add("TYPE_MISMATCH", f"{p}.op")
        if spec.kind in NUMERIC_KINDS and f.op not in ("is_null", "not_null"):
            if any(parse_number(v) is None for v in vals): add("BAD_FILTER_VALUE", f"{p}.value")
        elif spec.kind == ColumnKind.DATE and f.op not in ("is_null", "not_null"):
            if any(parse_date(v) is None for v in vals): add("BAD_FILTER_VALUE", f"{p}.value")

    # ---- group_by ------------------------------------------------------------------------
    for i, alias in enumerate(plan.group_by):
        spec = column_of(alias, f"group_by[{i}]")
        if spec is not None and spec.kind not in GROUPABLE_KINDS:
            add("TYPE_MISMATCH", f"group_by[{i}]")
    if len(set(plan.group_by)) != len(plan.group_by):
        add("DUPLICATE_NAME", "group_by")

    # ---- metrics -------------------------------------------------------------------------
    for i, m in enumerate(plan.metrics):
        p = f"metrics[{i}]"
        if m.column is None:
            continue
        spec = column_of(m.column, f"{p}.column")
        if spec is None:
            continue
        if m.op in _NUMERIC_ONLY_METRICS and spec.kind not in NUMERIC_KINDS:
            add("TYPE_MISMATCH", f"{p}.column")
        elif m.op in _ORDERED_METRICS and spec.kind not in ORDERED_KINDS:
            add("TYPE_MISMATCH", f"{p}.column")
        elif m.op == "pct_of_total" and spec.kind not in NUMERIC_KINDS:
            add("TYPE_MISMATCH", f"{p}.column")
        elif m.op == "count" and spec.kind == ColumnKind.TEXT:
            pass  # counting non-empty cells of a text column is harmless
        if m.round is not None and m.op in _ORDERED_METRICS and spec.kind == ColumnKind.DATE:
            add("TYPE_MISMATCH", f"{p}.round")

    # ---- derive (new computed columns) ---------------------------------------------------
    dnames = [d.name for d in plan.derive]
    if len(set(dnames)) != len(dnames):
        add("DUPLICATE_NAME", "derive")
    for i, d in enumerate(plan.derive):
        p = f"derive[{i}]"
        if schema.get(d.name) is not None:
            add("DUPLICATE_NAME", f"{p}.name")           # must not look like a real column alias
        spec = column_of(d.column, f"{p}.column")
        if spec is not None and spec.kind not in NUMERIC_KINDS:
            add("TYPE_MISMATCH", f"{p}.column")
        if d.other is not None:
            ospec = column_of(d.other, f"{p}.other")
            if ospec is not None and ospec.kind not in NUMERIC_KINDS:
                add("TYPE_MISMATCH", f"{p}.other")
        if d.op == "div" and d.value is not None and d.value == 0:
            add("BAD_FILTER_VALUE", f"{p}.value")

    # ---- output names --------------------------------------------------------------------
    names = list(plan.group_by) + [m.name for m in plan.metrics]
    if len(set(names)) != len(names):
        add("DUPLICATE_NAME", "metrics")

    # ---- order_by ------------------------------------------------------------------------
    for i, o in enumerate(plan.order_by):
        if o.by not in names:
            add("BAD_ORDER_REF", f"order_by[{i}].by")

    if issues:
        raise PlanRejected(issues)


def parse_and_validate(raw, schema: TableSchema, *, n_rows: int | None = None,
                       limits: Limits = DEFAULT_LIMITS) -> ComputePlan:
    """The one call the Agent loop makes on LLM output."""
    plan = parse_plan(raw, limits)
    validate_plan(plan, schema, n_rows=n_rows, limits=limits)
    return plan
