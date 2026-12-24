"""أسماء مستعارة للأعمدة وللقيم الفئوية + منع أي سر تقني في أي خلية.

الـ LLM مبيشوفش غير Schema من build_aliases().schema(): alias + نوع + (للأعمدة الفئوية) aliases القيم.
أسماء الأعمدة نفسها ممكن تكون حساسة ("الرقم القومي")، فكل الأعمدة بتتحول لـ alias.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import _paths  # noqa: F401
from column_classifier import CODE, IDENTIFIER, TEXT, ColumnInfo, _is_null
from _detect import safe_detect

MAX_ALIAS_VALUES = 30


class SecretInTable(ValueError):
    """فيه سر تقني (مفتاح/توكن/كلمة سر/connection string) في خلية أو عنوان: الملف بيتمنع كله.
    الرسالة فيها رقم العمود بس، مفيهاش قيمة."""


def scan_for_secrets(columns) -> None:
    cols = _as_dict(columns)
    for i, (name, vals) in enumerate(cols.items(), 1):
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


def _as_dict(columns) -> dict:
    if hasattr(columns, "columns") and hasattr(columns, "__getitem__"):
        return {str(c): columns[c].tolist() for c in columns.columns}
    return {str(k): list(v) for k, v in columns.items()}


@dataclass
class AliasMap:
    col_alias: dict = field(default_factory=dict)         # اسم حقيقي -> c1
    alias_col: dict = field(default_factory=dict)         # c1 -> اسم حقيقي
    value_alias: dict = field(default_factory=dict)       # c1 -> {قيمة حقيقية: c1_v1}
    kinds: dict = field(default_factory=dict)             # c1 -> نوع
    categorical: set = field(default_factory=set)

    def schema(self) -> list:
        """اللي الـ LLM بيشوفه: مفيهوش أسماء أعمدة ولا قيم حقيقية."""
        out = []
        for a in self.alias_col:
            item = {"alias": a, "kind": self.kinds[a]}
            if a in self.value_alias:
                item["values"] = list(self.value_alias[a].values())
            out.append(item)
        return out

    def real_value(self, col_alias: str, value_alias: str):
        for real, al in self.value_alias.get(col_alias, {}).items():
            if al == value_alias:
                return real
        return None


def build_aliases(columns, infos: dict, *, check_secrets: bool = True) -> AliasMap:
    cols = _as_dict(columns)
    if check_secrets:
        scan_for_secrets(cols)
    am = AliasMap()
    for i, (name, vals) in enumerate(cols.items(), 1):
        a = f"c{i}"
        info: ColumnInfo = infos[name]
        am.col_alias[name], am.alias_col[a], am.kinds[a] = a, name, info.kind
        exposable = (info.kind in (TEXT, CODE) and info.categorical and not info.sensitive_types
                     and info.kind != IDENTIFIER and info.n_unique <= MAX_ALIAS_VALUES)
        if exposable:
            mapping = {}
            for v in vals:
                if _is_null(v):
                    continue
                key = str(v)
                if key not in mapping:
                    mapping[key] = f"{a}_v{len(mapping) + 1}"
            am.value_alias[a] = mapping
            am.categorical.add(a)
    return am
