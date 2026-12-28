"""Hard limits for compute plans. Every number here is a default the team can change in one place."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    max_plan_bytes: int = 16_384      # size of the raw JSON the LLM may send
    max_table_rows: int = 200_000     # rows the local engine accepts
    max_filters: int = 10
    max_metrics: int = 8
    max_group_by: int = 3
    max_order_by: int = 4
    max_in_values: int = 100          # entries in an `in` / `not_in` list
    max_value_len: int = 200          # characters in one filter value
    max_output_rows: int = 1_000      # rows a result may hold (plan.limit is capped by this)
    max_derive: int = 8
    max_panels: int = 6
    max_table_output_rows: int = 50_000   # rows a "table" result may hold
    max_complexity: int = 24          # filters + metrics + 2*group_by + order_by


DEFAULT_LIMITS = Limits()
