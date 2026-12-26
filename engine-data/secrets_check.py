"""أي سر تقني (مفتاح، توكن، باسورد، connection string، مفتاح خاص) في أي خلية أو عنوان عمود = الملف كله يتمنع.

القاعدة الموحدة: docs/SECRETS_RULE.md. الرسالة فيها رقم العمود بس، مفيهاش قيمة.
"""
from __future__ import annotations

import _paths  # noqa: F401
from _detect import safe_detect
from column_classifier import _is_null


class SecretInTable(ValueError):
    pass


def _as_dict(columns) -> dict:
    if hasattr(columns, "columns") and hasattr(columns, "__getitem__"):
        return {str(c): columns[c].tolist() for c in columns.columns}
    return {str(k): list(v) for k, v in columns.items()}


def scan_for_secrets(columns) -> None:
    for i, (name, vals) in enumerate(_as_dict(columns).items(), 1):
        if any(d.type == "SECRET" for d in safe_detect(str(name))):
            raise SecretInTable(f"secret found in header of column {i}")
        seen = set()
        for v in vals:
            if _is_null(v) or isinstance(v, (bool, int, float)):
                continue
            s = str(v)
            if s in seen:
                continue
            seen.add(s)
            if any(d.type == "SECRET" for d in safe_detect(s)):
                raise SecretInTable(f"secret found in a cell of column {i}")
