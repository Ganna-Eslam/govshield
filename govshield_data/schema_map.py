"""The table as the LLM may see it: aliases and kinds only, never real column names or values.

Column kinds come from Person 1's column classifier. Until it is wired in, `TableSchema` is built
by hand or with `from_columns`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class ColumnKind(str, Enum):
    NUMBER = "number"
    CURRENCY = "currency"
    PERCENT = "percent"
    DATE = "date"
    CATEGORY = "category"     # a small set of repeated labels: city, department, status
    TEXT = "text"             # free text
    ID = "id"                 # national ID, phone, account, anything that points at one person
    SECRET = "secret"         # password, key, token


NUMERIC_KINDS = frozenset({ColumnKind.NUMBER, ColumnKind.CURRENCY, ColumnKind.PERCENT})
ORDERED_KINDS = NUMERIC_KINDS | {ColumnKind.DATE}
GROUPABLE_KINDS = frozenset({ColumnKind.CATEGORY, ColumnKind.DATE})
BLOCKED_KINDS = frozenset({ColumnKind.ID, ColumnKind.SECRET})


@dataclass(frozen=True)
class ColumnSpec:
    alias: str
    kind: ColumnKind
    # repr=False: a column name can itself be sensitive, and specs get printed in logs and tracebacks.
    real_name: str = field(repr=False, default="")
    # A header the LLM may see so it can map "average salary" to a column. Only set after the
    # header itself passed detect(); None means the LLM sees the kind only.
    label: str | None = field(repr=False, default=None)


def _safe_detect(detect, text: str) -> bool:
    """True if the text has a detection OR detect failed (closed-fail: unknown means unsafe)."""
    try:
        return bool(detect(text))
    except Exception:
        return True


class TableSchema:
    def __init__(self, columns: list[ColumnSpec]):
        aliases = [c.alias for c in columns]
        if len(set(aliases)) != len(aliases):
            raise ValueError("duplicate alias in schema")
        self._by_alias = {c.alias: c for c in columns}

    @classmethod
    def from_columns(cls, columns: list[tuple[str, ColumnKind | str]]) -> "TableSchema":
        """Build from (real_name, kind) pairs. Aliases are col_1, col_2, ... in order."""
        return cls([ColumnSpec(f"col_{i}", ColumnKind(k), real)
                    for i, (real, k) in enumerate(columns, start=1)])

    @classmethod
    def from_dataframe(cls, df, classify) -> "TableSchema":
        """classify(name, values) -> ColumnKind|str. Plug in Hend's classifier here."""
        names = list(df.columns)
        if len(set(names)) != len(names):
            raise ValueError("duplicate column names")
        return cls.from_columns([(n, classify(n, df[n].tolist())) for n in names])

    def with_safe_labels(self, detect, max_len: int = 60) -> "TableSchema":
        """Expose a header to the LLM only if detect() finds nothing in it."""
        out = []
        for c in self._by_alias.values():
            ok = (c.kind not in BLOCKED_KINDS and 0 < len(c.real_name.strip()) <= max_len
                  and not _safe_detect(detect, c.real_name))
            out.append(ColumnSpec(c.alias, c.kind, c.real_name, c.real_name.strip() if ok else None))
        return TableSchema(out)

    def get(self, alias: str) -> ColumnSpec | None:
        return self._by_alias.get(alias)

    def aliases(self) -> list[str]:
        return list(self._by_alias)

    def public_view(self, include_ids: bool = False) -> dict[str, dict]:
        """The only description of the table an external LLM is allowed to receive:
        alias -> {"kind": ..., "label": ...}. No secret columns, no values. id columns are left out too, unless
        include_ids: advanced mode lists them by alias and kind only (never a label), so tables can be joined on them."""
        out = {}
        for a, c in self._by_alias.items():
            if c.kind == ColumnKind.SECRET or (c.kind in BLOCKED_KINDS and not include_ids):
                continue
            if c.kind == ColumnKind.ID and include_ids:
                out[a] = {"kind": c.kind.value}
                continue
            out[a] = {"kind": c.kind.value, **({"label": c.label} if c.label else {})}
        return out

    def __repr__(self) -> str:
        return f"TableSchema({len(self._by_alias)} columns)"
