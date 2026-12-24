"""Policy Guard للـ Agent (أسبوع 2): أي قرار بيطلعه الـ LLM بيعدي على مصفوفة مسموح/ممنوع ثابتة.

القاعدة: الافتراضي ممنوع. المصفوفة ثابتة في الكود (frozen) ومبتتغيرش من JSON ولا من الـ LLM.
العمليات: COUNT SUM AVG MIN MAX MEDIAN GROUP_BY FILTER SORT SELECT_RAW.
SELECT_RAW (طلب صفوف أصلية) ممنوع دايماً على كل الأنواع.
"""
from __future__ import annotations

from types import MappingProxyType

import _paths  # noqa: F401
from column_classifier import CODE, CURRENCY, DATE, IDENTIFIER, MEASURE, PERCENT, TEXT

OPS = frozenset({"COUNT", "SUM", "AVG", "MIN", "MAX", "MEDIAN", "GROUP_BY", "FILTER", "SORT", "SELECT_RAW"})
_NUMERIC_OPS = frozenset({"COUNT", "SUM", "AVG", "MIN", "MAX", "MEDIAN", "FILTER", "SORT", "GROUP_BY"})

MATRIX = MappingProxyType({
    MEASURE: _NUMERIC_OPS - {"GROUP_BY"},
    CURRENCY: _NUMERIC_OPS - {"GROUP_BY"},
    PERCENT: _NUMERIC_OPS - {"GROUP_BY"},
    DATE: frozenset({"COUNT", "MIN", "MAX", "GROUP_BY", "FILTER", "SORT"}),
    CODE: frozenset({"COUNT", "GROUP_BY", "FILTER"}),         # الأكواد بتتجمع بيها بس لو فئوية (تحت)
    TEXT: frozenset({"COUNT", "GROUP_BY", "FILTER"}),         # نفس الشرط
    IDENTIFIER: frozenset({"COUNT"}),                         # عدّ بس: لا تجميع ولا فلترة ولا ترتيب
})
NEEDS_CATEGORICAL = frozenset({"GROUP_BY", "FILTER"})


class GuardDenied(ValueError):
    """القرار اتمنع. الرسالة فيها السبب بدون قيم."""


def check_use(kind: str, op: str, *, categorical: bool = False, sensitive: bool = False) -> None:
    op = str(op).upper()
    if op not in OPS:
        raise GuardDenied(f"unknown operation {op!r}")
    if op == "SELECT_RAW":
        raise GuardDenied("raw rows can never be returned")
    allowed = MATRIX.get(kind)
    if allowed is None or op not in allowed:
        raise GuardDenied(f"{op} is not allowed on a {kind} column")
    if sensitive and op != "COUNT":
        raise GuardDenied(f"{op} is not allowed on a column with sensitive values")
    if kind in (TEXT, CODE) and op in NEEDS_CATEGORICAL and not categorical:
        raise GuardDenied(f"{op} needs a categorical column")


def check_decision(decision: dict, alias_map, infos_by_alias: dict) -> None:
    """decision = {"uses": [{"column": "c3", "op": "SUM"}, ...]} من الـ LLM. أي استخدام ممنوع = رفض كله."""
    if not isinstance(decision, dict) or not isinstance(decision.get("uses"), list) or not decision["uses"]:
        raise GuardDenied("decision must contain a non-empty 'uses' list")
    if len(decision["uses"]) > 50:
        raise GuardDenied("too many column uses")
    for u in decision["uses"]:
        if not isinstance(u, dict) or set(u) - {"column", "op"}:
            raise GuardDenied("each use must be {column, op}")
        col = u.get("column")
        if col not in alias_map.alias_col:
            raise GuardDenied("unknown column alias")
        info = infos_by_alias[col]
        check_use(info.kind, u.get("op", ""), categorical=col in alias_map.categorical,
                  sensitive=bool(info.sensitive_types))
