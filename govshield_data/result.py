"""What the engine returns. RAW: it has not been through output protection (Week 2)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class ResultColumn:
    name: str            # a group_by alias or a metric name, never a real column name
    role: str            # "group" | "metric"


@dataclass(frozen=True)
class ResultWarning:
    code: str            # unparseable_cells | division_by_zero | truncated
    column: str = ""     # alias or metric name
    count: int = 0


@dataclass
class ComputeResult:
    """RAW engine output. Never show it: pass it through output_guard.protect_result first."""
    columns: list[ResultColumn]
    rows: list[tuple] = field(repr=False)
    rows_in: int
    rows_matched: int
    # Kept for the output guard only. group_sizes[i] = matched rows behind rows[i];
    # supports[i][j] = non-empty values behind metric j of rows[i].
    group_sizes: list[int] = field(default_factory=list, repr=False)
    supports: list[tuple] = field(default_factory=list, repr=False)
    warnings: list[ResultWarning] = field(default_factory=list)

    def to_raw_dict(self) -> dict:
        """For tests and local debugging only. The name is long on purpose."""
        def cell(v):
            if isinstance(v, Decimal):
                return format(v, "f")          # exact text, no float in between
            if isinstance(v, date):
                return v.isoformat()
            return v
        return {
            "columns": [{"name": c.name, "role": c.role} for c in self.columns],
            "rows": [[cell(v) for v in r] for r in self.rows],
            "stats": {"rows_in": self.rows_in, "rows_matched": self.rows_matched},
            "warnings": [{"code": w.code, "column": w.column, "count": w.count} for w in self.warnings],
        }
