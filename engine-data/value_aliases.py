"""Aliases للقيم الفئوية: قيمة من الجدول مكتوبة في السؤال (اسم قسم، مدينة...) مبتروحش للـ LLM.

السؤال "متوسط الراتب في قسم المالية" بيتبعت "متوسط الراتب في قسم [COL_1_VALUE_1]".
الخطة اللي بترجع فيها نفس العلامة، وبترجع للقيمة الأصلية محلياً (restore_placeholders).

حدود: المطابقة بالكلمة كاملة (مع و/ف/ب/ك/ل وفرق الهمزات والتاء المربوطة). قيمة مكتوبة غلط أو
بالاختصار مش هتتمسك. القيم اللي حرف واحد أو أرقام بس أو "نعم/لا" مبتتبدلش.
"""
from __future__ import annotations

import re

import _paths  # noqa: F401
from govshield_data import ColumnKind
from govshield_data.values import is_null

MAX_VALUES = 500                       # لكل عمود
_SKIP = {"لا", "نعم", "في", "من", "yes", "no", "in", "on", "or"}
_PLACEHOLDER = re.compile(r"(\[[A-Za-z0-9_]+_\d+\])")
_LETTER = r"[^\W_]"


def _fold(s: str) -> str:
    """تطبيع بنفس الطول (عشان أماكن الحروف تفضل مظبوطة على النص الأصلي)."""
    return "".join(c.lower() if len(c.lower()) == 1 else c for c in s).translate(str.maketrans("أإآىة", "ااايه"))


def _pattern(value: str) -> re.Pattern:
    v = re.escape(_fold(value)).replace(r"\ ", r"\s+")
    forms = rf"(?:[وف]?[بكل]?)({v})"
    if value.startswith("ال") and len(value) > 3:          # "للمالية" = ل + المالية
        forms = rf"(?:{forms}|[وف]?ل(ل{re.escape(_fold(value[2:]))}))"
    return re.compile(rf"(?<!{_LETTER}){forms}(?!{_LETTER})")


def _values(df, schema):
    for alias in schema.aliases():
        spec = schema.get(alias)
        if spec.kind not in (ColumnKind.CATEGORY, ColumnKind.TEXT):
            continue
        uniq = dict.fromkeys(str(v).strip() for v in df[spec.real_name].tolist() if not is_null(v))
        for v in list(uniq)[:MAX_VALUES]:
            if len(v) >= 2 and v.lower() not in _SKIP and not v.replace(".", "").isdigit():
                yield alias, v


def alias_values(text: str, df, schema) -> tuple[str, dict[str, str]]:
    """بترجّع (السؤال بعد التبديل، {العلامة: القيمة الأصلية}). القاموس بيفضل على الجهاز."""
    mapping: dict[str, str] = {}
    counters: dict[str, int] = {}
    for alias, value in sorted(_values(df, schema), key=lambda x: -len(x[1])):   # الأطول الأول
        rx, token, parts = _pattern(value), None, _PLACEHOLDER.split(text)
        for i in range(0, len(parts), 2):                  # مبنلمسش العلامات الموجودة
            part = parts[i]
            spans = [m.span(m.lastindex) for m in rx.finditer(_fold(part))]
            if not spans:
                continue
            if token is None:
                counters[alias] = counters.get(alias, 0) + 1
                token = f"[{alias.upper()}_VALUE_{counters[alias]}]"
                mapping[token] = value
            for s, e in reversed(spans):
                part = part[:s] + token + part[e:]
            parts[i] = part
        text = "".join(parts)
    return text, mapping
