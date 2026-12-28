"""The compute plan: the only thing the LLM is allowed to produce.

It is data, not code. Every field is a closed set of choices or a short alias. There is no
expression language, no free text that gets evaluated, and unknown fields are rejected.
"""
from __future__ import annotations

import json
from typing import Annotated, Literal, Union

from pydantic import (BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt,
                      StrictStr, StringConstraints, ValidationError, model_validator)

from .errors import Issue, PlanRejected
from .limits import DEFAULT_LIMITS, Limits

Alias = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,31}$")]
Scalar = Union[StrictBool, StrictInt, StrictFloat, StrictStr]

FilterOp = Literal["eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in", "between", "is_null", "not_null"]
MetricOp = Literal["count", "sum", "avg", "min", "max", "median", "pct_of_total"]
DeriveOp = Literal["mul", "add", "sub", "div", "pct_up", "pct_down"]

_SINGLE = {"eq", "ne", "gt", "gte", "lt", "lte"}
_LIST = {"in", "not_in"}
_NONE = {"is_null", "not_null"}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Filter(_Strict):
    column: Alias
    op: FilterOp
    value: Scalar | None = None
    values: list[Scalar] | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _shape(self):
        if self.op in _SINGLE:
            ok = self.value is not None and self.values is None
        elif self.op in _LIST:
            ok = self.value is None and self.values is not None and len(self.values) >= 1
        elif self.op == "between":
            ok = self.value is None and self.values is not None and len(self.values) == 2
        else:
            ok = self.value is None and self.values is None
        if not ok:
            raise ValueError("wrong value shape for this operator")
        return self


class Metric(_Strict):
    op: MetricOp
    column: Alias | None = None
    name: Alias = Field(alias="as")
    round: int | None = Field(default=None, ge=0, le=6)

    @model_validator(mode="after")
    def _needs_column(self):
        if self.op in {"sum", "avg", "min", "max", "median"} and self.column is None:
            raise ValueError("this metric needs a column")
        if self.op == "count" and self.round is not None:
            raise ValueError("count cannot be rounded")
        return self


class Derive(_Strict):
    """A new column computed row by row from ONE numeric column and a number or another numeric column.
    mul/add/sub/div: column OP (value | other).  pct_up: column * (1 + value/100).  pct_down: * (1 - value/100)."""
    name: Alias
    op: DeriveOp
    column: Alias
    value: StrictInt | StrictFloat | None = None
    other: Alias | None = None
    round: int | None = Field(default=None, ge=0, le=6)

    @model_validator(mode="after")
    def _operand(self):
        if (self.value is None) == (self.other is None):
            raise ValueError("exactly one of value / other")
        if self.op in ("pct_up", "pct_down") and self.value is None:
            raise ValueError("a percentage needs a number")
        return self


class OrderBy(_Strict):
    by: Alias
    direction: Literal["asc", "desc"] = "asc"


class Panel(_Strict):
    """One chart of a dashboard: ONE metric, optionally by ONE group. Its numbers go through the same
    output protection as any other answer (small groups are hidden)."""
    chart: Literal["bar", "line", "pie", "kpi"]
    group_by: list[Alias] = Field(default_factory=list, max_length=1)
    metrics: list[Metric] = Field(min_length=1, max_length=1)
    order_by: list[OrderBy] = Field(default_factory=list, max_length=1)
    limit: int | None = Field(default=None, ge=1, le=50)

    @model_validator(mode="after")
    def _chart_shape(self):
        if (self.chart == "kpi") != (not self.group_by):
            raise ValueError("kpi has no group_by; the other charts need one")
        return self


class ComputePlan(_Strict):
    """kind "aggregate" (default): filters + group_by + metrics -> a protected summary.
    kind "table": filters + derive -> a copy of the table, rows kept, with new computed columns.
    kind "dashboard": filters + panels -> several protected charts from one question."""
    version: Literal[1]
    kind: Literal["aggregate", "table", "dashboard"] = "aggregate"
    filters: list[Filter] = Field(default_factory=list, max_length=32)
    group_by: list[Alias] = Field(default_factory=list, max_length=8)
    metrics: list[Metric] = Field(default_factory=list, max_length=32)
    derive: list[Derive] = Field(default_factory=list, max_length=16)
    panels: list[Panel] = Field(default_factory=list, max_length=12)
    order_by: list[OrderBy] = Field(default_factory=list, max_length=8)
    limit: int | None = Field(default=None, ge=1, le=100_000)

    @model_validator(mode="after")
    def _kind_shape(self):
        if self.kind == "aggregate":
            if not self.metrics:
                raise ValueError("EMPTY_PLAN")
            if self.derive or self.panels:
                raise ValueError("derive needs kind table, panels need kind dashboard")
        elif self.kind == "table":
            if not self.derive:
                raise ValueError("EMPTY_PLAN")
            if self.metrics or self.group_by or self.order_by or self.panels:
                raise ValueError("a table plan has no metrics, group_by, order_by or panels")
        else:
            if not self.panels:
                raise ValueError("EMPTY_PLAN")
            if self.metrics or self.group_by or self.order_by or self.derive or self.limit is not None:
                raise ValueError("a dashboard plan has only filters and panels")
        return self

    def panel_plan(self, i: int) -> "ComputePlan":
        """Panel i as an ordinary aggregate plan (shared filters + the panel's own part)."""
        p = self.panels[i]
        return ComputePlan(version=1, filters=list(self.filters), group_by=list(p.group_by),
                           metrics=list(p.metrics), order_by=list(p.order_by), limit=p.limit)


def _reject_constant(name: str):
    raise ValueError("NaN/Infinity are not valid JSON numbers")


def _code_for(err: dict) -> str:
    t, loc = err.get("type", ""), err.get("loc", ())
    if t == "extra_forbidden":
        return "UNKNOWN_FIELD"
    if t == "missing":
        return "MISSING_FIELD"
    if t == "literal_error":
        return "DISALLOWED_OPERATION"
    if t == "string_pattern_mismatch":
        return "BAD_NAME"
    if t in ("too_short",) and loc and loc[-1] == "metrics":
        return "EMPTY_PLAN"
    if t == "value_error" and "EMPTY_PLAN" in str(err.get("msg", "")):
        return "EMPTY_PLAN"
    return "SCHEMA_ERROR"


def _path(loc: tuple) -> str:
    out = ""
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += ("." if out else "") + str(part)
    return out


def parse_plan(raw: str | bytes | dict, limits: Limits = DEFAULT_LIMITS) -> ComputePlan:
    """Turn what the LLM returned into a ComputePlan, or raise PlanRejected (no values in errors)."""
    if isinstance(raw, (str, bytes)):
        size = len(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
        if size > limits.max_plan_bytes:
            raise PlanRejected([Issue("PLAN_TOO_LARGE")])
        try:
            data = json.loads(raw, parse_constant=_reject_constant)
        except (ValueError, RecursionError):
            raise PlanRejected([Issue("INVALID_JSON")]) from None
    else:
        data = raw
    if not isinstance(data, dict):
        raise PlanRejected([Issue("SCHEMA_ERROR")])
    try:
        return ComputePlan.model_validate(data)
    except ValidationError as e:
        issues = []
        for err in e.errors():
            code, loc = _code_for(err), tuple(err.get("loc", ()))
            if code == "UNKNOWN_FIELD":
                loc = loc[:-1]            # the unknown field's name is LLM text: keep it out of the error
            issues.append(Issue(code, _path(loc)))
        raise PlanRejected(issues) from None
