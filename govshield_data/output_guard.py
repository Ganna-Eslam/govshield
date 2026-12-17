"""Output protection: the only door between ComputeResult (raw) and a person or an LLM.

What it does to a result, in order:
  1. hides groups with fewer rows than `min_group_size`, and a scalar answer built on too few rows;
  2. hides single metric cells that rest on fewer than `min_group_size` non-empty values;
  3. hides rows whose group label looks like an identifier (phone, national ID, email, card ...);
  4. drops percentage columns if anything was hidden (shares would give the hidden part away);
  5. sorts by visible values only, then applies the plan's limit and caps rows and columns;
  6. adds plain-language notices (Arabic or English) saying what was hidden and why.
It never reveals a group's real size.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Callable

import pandas as pd

from .executor import _sort_rows, execute_plan
from .limits import DEFAULT_LIMITS, Limits
from .plan import ComputePlan
from .result import ComputeResult, ResultColumn
from .schema_map import TableSchema
from .values import normalize_text

MIN_ALLOWED_GROUP_SIZE = 2


@dataclass(frozen=True)
class OutputPolicy:
    min_group_size: int = 5
    max_rows: int = 50
    max_columns: int = 10
    # min/max/median can be one real person's value even in a big group. Default: the column is removed.
    # Set a number N (>= min_group_size) to show them only for groups with at least N values.
    extremes_min_size: int | None = None
    lang: str = "ar"                                   # "ar" | "en"
    label_is_sensitive: Callable[[str], bool] | None = None   # e.g. wraps Hend's detect()

    def __post_init__(self):
        if self.min_group_size < MIN_ALLOWED_GROUP_SIZE:
            raise ValueError(f"min_group_size must be at least {MIN_ALLOWED_GROUP_SIZE}")
        if self.extremes_min_size is not None and self.extremes_min_size < self.min_group_size:
            raise ValueError("extremes_min_size must be at least min_group_size")
        if self.max_rows < 1 or self.max_columns < 1:
            raise ValueError("max_rows and max_columns must be positive")
        if self.lang not in ("ar", "en"):
            raise ValueError("lang must be 'ar' or 'en'")


_ID_PATTERNS = [
    re.compile(r"\d{9,}"),                                      # national ID, account, card, long phone
    re.compile(r"(?:\+?20|0)?1[0125]\d{8}"),                    # Egyptian mobile
    re.compile(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", re.I),            # email
    re.compile(r"[a-z]{2}\d{2}[a-z0-9]{10,30}", re.I),          # IBAN-like
    re.compile(r"(?:https?://|www\.)\S+", re.I),                # URL
    re.compile(r"(?:\d{1,3}\.){3}\d{1,3}"),                     # IPv4
]


def default_label_scan(label: str) -> bool:
    flat = normalize_text(label).replace(" ", "").replace("-", "")
    return any(p.search(flat) for p in _ID_PATTERNS)


_TEXT = {
    "groups_hidden": (
        "تم إخفاء {n} من المجموعات لأن عدد السجلات في كل منها أقل من الحد الأدنى ({k}) لحماية الخصوصية.",
        "{n} group(s) were hidden because each has fewer than {k} records (privacy minimum)."),
    "scalar_hidden": (
        "تم إخفاء النتيجة لأن عدد السجلات المطابقة أقل من الحد الأدنى ({k}) لحماية الخصوصية.",
        "The result was hidden because fewer than {k} records match (privacy minimum)."),
    "cells_hidden": (
        "تم إخفاء {n} من القيم لأنها مبنية على أقل من {k} قيم غير فارغة.",
        "{n} value(s) were hidden because they rest on fewer than {k} non-empty values."),
    "labels_hidden": (
        "تم إخفاء {n} من الصفوف لأن عنوانها يشبه بيانات تعريفية (رقم أو بريد أو رابط).",
        "{n} row(s) were hidden because their label looks like an identifier (number, email, link)."),
    "shares_removed": (
        "تم حذف أعمدة النسبة المئوية لأن بعض المجموعات أو القيم مخفية، والنسب كانت ستكشف الجزء المخفي.",
        "Percentage columns were removed because some groups or values are hidden and the shares would reveal them."),
    "extremes_removed": (
        "تم حذف أعمدة أقل/أعلى/وسيط القيم لأنها قد تكشف قيمة شخص بعينه.",
        "Min/max/median columns were removed because they can reveal one person's value."),
    "extremes_hidden": (
        "تم إخفاء {n} من قيم أقل/أعلى/وسيط لأن المجموعة أصغر من {k}.",
        "{n} min/max/median value(s) were hidden because the group is smaller than {k}."),
    "rows_capped": (
        "النتيجة طويلة، تم عرض أول {k} صف وإخفاء {n} صف.",
        "The result is long: the first {k} rows are shown and {n} row(s) are not."),
    "columns_capped": (
        "تم عرض أول {k} أعمدة فقط وإخفاء {n}.",
        "Only the first {k} columns are shown; {n} column(s) are not."),
    "order_ignored": (
        "تم تجاهل الترتيب حسب عمود محذوف لحماية الخصوصية.",
        "Sorting by a removed column was ignored to protect privacy."),
    "all_hidden": (
        "كل الصفوف مخفية بسبب حماية الخصوصية، جرّب تجميعاً أكبر (مثلاً قسم بدل فرع).",
        "Every row is hidden for privacy. Try a broader grouping (for example department instead of branch)."),
    "unparseable_cells": (
        "{n} خلية لم يمكن قراءتها كقيمة صالحة وتم تجاهلها.",
        "{n} cell(s) could not be read as a valid value and were ignored."),
    "division_by_zero": (
        "تعذّر حساب النسبة لأن الإجمالي صفر.",
        "A percentage could not be computed because the total is zero."),
    "truncated": (
        "تم قطع النتيجة عند الحد المطلوب في الخطة.",
        "The result was cut at the limit set in the plan."),
}


@dataclass(frozen=True)
class Notice:
    code: str
    count: int
    text: str


@dataclass
class ProtectedResult:
    """Safe to show. Holds no group sizes and no hidden values."""
    columns: list[ResultColumn]
    rows: list[tuple]
    notices: list[Notice] = field(default_factory=list)

    def to_jsonable(self) -> dict:
        def cell(v):
            if isinstance(v, Decimal):
                return format(v, "f")
            if isinstance(v, date):
                return v.isoformat()
            return v
        return {
            "columns": [{"name": c.name, "role": c.role} for c in self.columns],
            "rows": [[cell(v) for v in r] for r in self.rows],
            "notices": [{"code": n.code, "count": n.count, "text": n.text} for n in self.notices],
        }


def protect_result(result: ComputeResult, plan: ComputePlan, policy: OutputPolicy = OutputPolicy(),
                   limits: Limits = DEFAULT_LIMITS) -> ProtectedResult:
    # A result already cut by a limit hides groups from this guard: refuse it (closed-fail).
    if any(w.code == "truncated" for w in result.warnings):
        raise ValueError("protect_result needs an untruncated result: use run_protected")
    k, g = policy.min_group_size, len(plan.group_by)
    scan = policy.label_is_sensitive or default_label_scan
    notes: list[tuple[str, int]] = []
    metric_idx = [g + j for j in range(len(plan.metrics))]

    extreme_idx = [i for i, m in zip(metric_idx, plan.metrics) if m.op in ("min", "max", "median")]
    pct_idx = [i for i, m in zip(metric_idx, plan.metrics) if m.op == "pct_of_total"]
    ext_k = policy.extremes_min_size
    drop: set[int] = set(extreme_idx) if ext_k is None else set()

    keep: list[list] = []
    small = labelled = cells_hidden = ext_hidden = 0
    pct_cell_hidden = False
    for row, size, support in zip(result.rows, result.group_sizes, result.supports):
        if size < k:
            small += 1
            continue
        if any(isinstance(v, str) and scan(v) for v in row[:g]):
            labelled += 1
            continue
        row = list(row)
        for j, ci in enumerate(metric_idx):
            if ci in drop or row[ci] is None:
                continue
            if ci in extreme_idx and support[j] < ext_k:
                row[ci] = None
                ext_hidden += 1
            elif support[j] < k:
                row[ci] = None
                cells_hidden += 1
                pct_cell_hidden = pct_cell_hidden or ci in pct_idx
        keep.append(row)

    columns = list(result.columns)
    names = [c.name for c in columns]
    hidden_rows = small + labelled
    if extreme_idx and ext_k is None:
        notes.append(("extremes_removed", len(extreme_idx)))
    # A share next to a hidden group OR a hidden share cell lets the reader subtract the rest from 100.
    if pct_idx and (hidden_rows or pct_cell_hidden):
        drop |= set(pct_idx)
        notes.append(("shares_removed", len(pct_idx)))

    # The engine sorted on RAW values. Start again from the labels and sort on visible values only.
    for i in reversed(range(g)):
        keep = _sort_rows(keep, i, False)
    order = [(names.index(o.by), o.direction == "desc") for o in plan.order_by]
    ignored = sum(1 for i, _ in order if i in drop)
    for i, desc in reversed(order):
        if i not in drop:
            keep = _sort_rows(keep, i, desc)
    if ignored:
        notes.append(("order_ignored", ignored))

    if drop:
        columns = [c for i, c in enumerate(columns) if i not in drop]
        keep = [[v for i, v in enumerate(r) if i not in drop] for r in keep]

    if small:
        notes.insert(0, ("groups_hidden" if g else "scalar_hidden", small))
    if labelled:
        notes.append(("labels_hidden", labelled))
    if cells_hidden:
        notes.append(("cells_hidden", cells_hidden))
    if ext_hidden:
        notes.append(("extremes_hidden", ext_hidden))

    cap = plan.limit or limits.max_output_rows
    if len(keep) > cap:
        notes.append(("truncated", len(keep) - cap))
        keep = keep[:cap]
    if len(keep) > policy.max_rows:
        notes.append(("rows_capped", len(keep) - policy.max_rows))
        keep = keep[: policy.max_rows]
    if len(columns) > policy.max_columns:
        notes.append(("columns_capped", len(columns) - policy.max_columns))
        columns = columns[: policy.max_columns]
        keep = [r[: policy.max_columns] for r in keep]
    if hidden_rows and not keep:
        notes.append(("all_hidden", 0))

    for w in result.warnings:
        if w.code in ("unparseable_cells", "division_by_zero"):
            notes.append((w.code, w.count))

    capped = {"rows_capped": policy.max_rows, "columns_capped": policy.max_columns}
    notices = []
    for code, n in notes:
        ar, en = _TEXT[code]
        kk = capped.get(code, ext_k if code == "extremes_hidden" else k)
        notices.append(Notice(code, n, (ar if policy.lang == "ar" else en).format(n=n, k=kk)))
    return ProtectedResult(columns, [tuple(r) for r in keep], notices)


def run_protected(plan: ComputePlan, schema: TableSchema, df: pd.DataFrame,
                  policy: OutputPolicy = OutputPolicy(), limits: Limits = DEFAULT_LIMITS) -> ProtectedResult:
    """Execute locally and protect in one call. This is what the API endpoint and the UI should use."""
    raw = execute_plan(plan, schema, df, limits, limit_rows=False)   # the guard must see every group
    return protect_result(raw, plan, policy, limits)
