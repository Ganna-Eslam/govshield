"""Conservative stand-in for Person 1's column classifier, so the engine runs end to end now.

Swap it out: TableSchema.from_dataframe(df, hend_classifier). Same signature: (name, values) -> kind.
When unsure it picks the SAFER kind (id/secret/text), never the more permissive one.
"""
from __future__ import annotations

import re

from .schema_map import ColumnKind
from .values import is_null, normalize_text, parse_date, parse_number

_SECRET_NAME = re.compile(r"password|passwd|pwd|secret|token|api.?key|private.?key|كلمة.?(ال)?(مرور|سر)|رمز|مفتاح|باسورد", re.I)
_ID_NAME = re.compile(r"\bid\b|national|ssn|passport|iban|account|phone|mobile|tel|email|mail|card|"
                      r"الرقم.?القومي|رقم.?قومي|بطاقة|جواز|هاتف|موبايل|تليفون|محمول|بريد|حساب|ايبان|رقم.?الهوية", re.I)


def classify_column(name: str, values: list, sample: int = 2000) -> ColumnKind:
    if _SECRET_NAME.search(name):
        return ColumnKind.SECRET
    if _ID_NAME.search(name):
        return ColumnKind.ID
    vals = [v for v in values[:sample] if not is_null(v)]
    if not vals:
        return ColumnKind.TEXT
    n = len(vals)
    strs = [str(v).strip() for v in vals]
    flat = [normalize_text(s).replace(" ", "").replace("-", "") for s in strs]
    if sum(bool(re.fullmatch(r"\+?\d{9,}", f)) for f in flat) / n >= 0.5:
        return ColumnKind.ID                                  # long digit strings point at a person/account
    if sum(bool(re.search(r"@\S+\.\w+", s)) for s in strs) / n >= 0.5:
        return ColumnKind.ID
    if sum("%" in s or "٪" in s for s in strs) / n >= 0.5 and sum(parse_number(v) is not None for v in vals) / n >= 0.9:
        return ColumnKind.PERCENT
    if sum(parse_number(v) is not None for v in vals) / n >= 0.9:
        if any(re.search(r"[^\d\s.,٫٬+\-−()]", s) for s in strs):
            return ColumnKind.CURRENCY                         # has a currency word/symbol
        return ColumnKind.NUMBER
    if sum(parse_date(v) is not None for v in vals) / n >= 0.9:
        return ColumnKind.DATE
    uniq = len({normalize_text(s) for s in strs})
    if uniq <= 50 and uniq / n <= 0.5:
        return ColumnKind.CATEGORY
    return ColumnKind.TEXT
