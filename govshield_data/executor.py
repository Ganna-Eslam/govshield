"""Local compute engine: runs a validated ComputePlan on the ORIGINAL table, on this machine.

Pure Python + Decimal. Order of work: validate -> load only the columns the plan uses -> filter ->
group -> aggregate -> sort -> limit. Nothing here logs, prints or raises with a cell value.
"""
from __future__ import annotations

import statistics
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext

import pandas as pd

from .errors import Issue, PlanRejected
from .limits import DEFAULT_LIMITS, Limits
from .plan import ComputePlan, Filter, Metric
from .result import ComputeResult, ResultColumn, ResultWarning
from .schema_map import NUMERIC_KINDS, ColumnKind, TableSchema
from .validator import validate_plan
from .values import is_null, normalize_text, parse_date, parse_number

_PREC = 50
_DEFAULT_ROUND = {"avg": 2, "pct_of_total": 2}


def _quant(d: Decimal | None, places: int | None) -> Decimal | None:
    if d is None or places is None:
        return d
    return d.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def _text_of(v) -> str | None:
    if is_null(v):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _scalar_text(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v)


class _Table:
    """Parsed view of the columns a plan touches."""

    def __init__(self, df: pd.DataFrame, schema: TableSchema, aliases: set[str]):
        self.n = len(df)
        self.warnings: list[ResultWarning] = []
        self._vals: dict[str, list] = {}
        self._keys: dict[str, list] = {}
        self.kind: dict[str, ColumnKind] = {}
        for alias in sorted(aliases):
            spec = schema.get(alias)
            if spec.real_name not in df.columns:
                raise PlanRejected([Issue("MISSING_COLUMN", alias)])
            col = df[spec.real_name]
            if isinstance(col, pd.DataFrame):
                raise PlanRejected([Issue("AMBIGUOUS_COLUMN", alias)])
            self.kind[alias] = spec.kind
            self._vals[alias] = self._parse(alias, spec.kind, col.tolist())

    def _parse(self, alias: str, kind: ColumnKind, cells: list) -> list:
        if kind in NUMERIC_KINDS:
            parse = parse_number
        elif kind == ColumnKind.DATE:
            parse = parse_date
        else:
            return [_text_of(c) for c in cells]
        out, bad = [], 0
        for c in cells:
            if is_null(c):
                out.append(None)
                continue
            v = parse(c)
            if v is None:
                bad += 1
            out.append(v)
        if bad:
            self.warnings.append(ResultWarning("unparseable_cells", alias, bad))
        return out

    def values(self, alias: str) -> list:
        return self._vals[alias]

    def keys(self, alias: str) -> list:
        """Comparison keys: normalized text for categories, the value itself otherwise."""
        if alias not in self._keys:
            vals = self._vals[alias]
            if self.kind[alias] in NUMERIC_KINDS or self.kind[alias] == ColumnKind.DATE:
                self._keys[alias] = vals
            else:
                self._keys[alias] = [None if v is None else normalize_text(v) for v in vals]
        return self._keys[alias]


def _filter_rows(t: _Table, filters: list[Filter]) -> list[int]:
    rows = list(range(t.n))
    for f in filters:
        kind = t.kind[f.column]
        keys = t.keys(f.column)
        if f.op == "is_null":
            rows = [i for i in rows if keys[i] is None]
            continue
        if f.op == "not_null":
            rows = [i for i in rows if keys[i] is not None]
            continue
        if kind in NUMERIC_KINDS:
            conv = parse_number
        elif kind == ColumnKind.DATE:
            conv = parse_date
        else:
            conv = lambda v: normalize_text(_scalar_text(v))
        if f.op in ("in", "not_in"):
            wanted = {conv(v) for v in f.values}
            inside = f.op == "in"
            rows = [i for i in rows if keys[i] is not None and ((keys[i] in wanted) == inside)]
        elif f.op == "between":
            lo, hi = sorted((conv(f.values[0]), conv(f.values[1])))
            rows = [i for i in rows if keys[i] is not None and lo <= keys[i] <= hi]
        else:
            ref = conv(f.value)
            test = {
                "eq": lambda a: a == ref, "ne": lambda a: a != ref,
                "gt": lambda a: a > ref, "gte": lambda a: a >= ref,
                "lt": lambda a: a < ref, "lte": lambda a: a <= ref,
            }[f.op]
            # SQL rule: a missing cell never satisfies a comparison (not even "ne").
            rows = [i for i in rows if keys[i] is not None and test(keys[i])]
    return rows


def _non_null(vals: list, rows) -> list:
    return [v for v in (vals[i] for i in rows) if v is not None]


def _aggregate(m: Metric, t: _Table, rows: list[int], pct_total: Decimal | int | None,
               warn: list[ResultWarning]):
    if m.op == "count":
        return len(rows) if m.column is None else len(_non_null(t.values(m.column), rows))
    if m.op == "pct_of_total":
        part = len(rows) if m.column is None else sum(_non_null(t.values(m.column), rows), Decimal(0))
        if not pct_total:
            warn.append(ResultWarning("division_by_zero", m.name, 1))
            return None
        return _quant(Decimal(part) * 100 / Decimal(pct_total), m.round if m.round is not None else 2)
    vals = _non_null(t.values(m.column), rows)
    if not vals:
        return None
    if m.op == "sum":
        out = sum(vals, Decimal(0))
    elif m.op == "avg":
        out = sum(vals, Decimal(0)) / Decimal(len(vals))
    elif m.op == "min":
        return min(vals)
    elif m.op == "max":
        return max(vals)
    else:  # median
        out = statistics.median(vals)
    return _quant(out, m.round if m.round is not None else _DEFAULT_ROUND.get(m.op))


def _sort_rows(rows: list[tuple], idx: int, descending: bool) -> list[tuple]:
    present = [r for r in rows if r[idx] is not None]
    missing = [r for r in rows if r[idx] is None]
    present.sort(key=lambda r: r[idx].casefold() if isinstance(r[idx], str) else r[idx],
                 reverse=descending)
    return present + missing           # missing values go last in both directions


def execute_plan(plan: ComputePlan, schema: TableSchema, df: pd.DataFrame,
                 limits: Limits = DEFAULT_LIMITS, *, limit_rows: bool = True) -> ComputeResult:
    if plan.kind != "aggregate":
        raise PlanRejected([Issue("WRONG_KIND")])           # a table plan goes through execute_table
    validate_plan(plan, schema, n_rows=len(df), limits=limits)

    used = set(plan.group_by) | {f.column for f in plan.filters} | {m.column for m in plan.metrics if m.column}
    t = _Table(df, schema, used)
    warnings = list(t.warnings)

    rows = _filter_rows(t, plan.filters)

    # ---- group ---------------------------------------------------------------------------
    groups: dict[tuple, list[int]] = {}
    shown: dict[tuple, tuple] = {}
    if plan.group_by:
        key_cols = [t.keys(a) for a in plan.group_by]
        val_cols = [t.values(a) for a in plan.group_by]
        for i in rows:
            k = tuple(c[i] for c in key_cols)
            if k not in groups:
                groups[k] = []
                shown[k] = tuple(c[i] for c in val_cols)     # first spelling seen is displayed
            groups[k].append(i)
    else:
        groups[()] = rows
        shown[()] = ()

    # ---- totals for pct_of_total (over every matched row, before any limit) ----------------
    totals: dict[int, Decimal | int] = {}
    with localcontext() as ctx:
        ctx.prec, ctx.rounding = _PREC, ROUND_HALF_UP
        for j, m in enumerate(plan.metrics):
            if m.op == "pct_of_total":
                totals[j] = len(rows) if m.column is None else sum(_non_null(t.values(m.column), rows), Decimal(0))

        out: list[tuple] = []
        dz: dict[str, int] = {}
        for k, members in groups.items():
            cells = list(shown[k])
            support = []
            for j, m in enumerate(plan.metrics):
                w: list[ResultWarning] = []
                cells.append(_aggregate(m, t, members, totals.get(j), w))
                support.append(len(members) if m.column is None else len(_non_null(t.values(m.column), members)))
                if w:
                    dz[m.name] = dz.get(m.name, 0) + 1
            cells.append(tuple(support))        # trailing bookkeeping, stripped below
            cells.append(len(members))
            out.append(tuple(cells))
        warnings += [ResultWarning("division_by_zero", name, n) for name, n in dz.items()]

    columns = ([ResultColumn(a, "group") for a in plan.group_by]
               + [ResultColumn(m.name, "metric") for m in plan.metrics])
    names = [c.name for c in columns]

    # ---- sort (stable passes, last key first) and limit ------------------------------------
    order = [(names.index(o.by), o.direction == "desc") for o in plan.order_by]
    if not order:
        order = [(i, False) for i in range(len(plan.group_by))]
    for idx, desc in reversed(order):
        out = _sort_rows(out, idx, desc)

    cap = plan.limit or limits.max_output_rows
    if limit_rows and len(out) > cap:
        warnings.append(ResultWarning("truncated", "", len(out) - cap))
        out = out[:cap]

    return ComputeResult(columns=columns, rows=[r[:-2] for r in out], rows_in=t.n, rows_matched=len(rows),
                         group_sizes=[r[-1] for r in out], supports=[r[-2] for r in out], warnings=warnings)


def _derive_value(d, a: Decimal | None, b: Decimal | None) -> Decimal | None:
    if a is None:
        return None
    if d.op in ("pct_up", "pct_down"):
        f = Decimal(str(d.value)) / 100
        return a * (1 + f if d.op == "pct_up" else 1 - f)
    if d.other is not None and b is None:
        return None
    r = b if d.other is not None else Decimal(str(d.value))
    if d.op == "mul":
        return a * r
    if d.op == "add":
        return a + r
    if d.op == "sub":
        return a - r
    return None if r == 0 else a / r                         # div: a zero divisor leaves the cell empty


def execute_table(plan: ComputePlan, schema: TableSchema, df: pd.DataFrame,
                  limits: Limits = DEFAULT_LIMITS) -> tuple[pd.DataFrame, list[ResultWarning]]:
    """kind "table": the matched rows of the ORIGINAL table (all its columns) plus the derived columns.
    Local only: the caller must never send this frame to the LLM. Returns (frame, warnings)."""
    if plan.kind != "table":
        raise PlanRejected([Issue("WRONG_KIND")])
    validate_plan(plan, schema, n_rows=len(df), limits=limits)

    used = {f.column for f in plan.filters} | {d.column for d in plan.derive} | {d.other for d in plan.derive if d.other}
    t = _Table(df, schema, used)
    warnings = list(t.warnings)
    rows = _filter_rows(t, plan.filters)
    cap = min(plan.limit or limits.max_table_output_rows, limits.max_table_output_rows)
    if len(rows) > cap:
        warnings.append(ResultWarning("truncated", "", len(rows) - cap))
        rows = rows[:cap]

    out = df.iloc[rows].copy()
    zero_div: dict[str, int] = {}
    with localcontext() as ctx:
        ctx.prec, ctx.rounding = _PREC, ROUND_HALF_UP
        for d in plan.derive:
            a_vals = t.values(d.column)
            b_vals = t.values(d.other) if d.other else None
            places = d.round if d.round is not None else 2
            col = []
            for i in rows:
                b = b_vals[i] if b_vals is not None else None
                v = _derive_value(d, a_vals[i], b)
                if v is None and a_vals[i] is not None and d.op == "div" and (b_vals is None or b == 0):
                    zero_div[d.name] = zero_div.get(d.name, 0) + 1
                col.append(None if v is None else format(_quant(v, places), "f"))
            out[d.name] = pd.Series(col, index=out.index, dtype=object)
    warnings += [ResultWarning("division_by_zero", name, n) for name, n in zero_div.items()]
    return out.reset_index(drop=True), warnings
