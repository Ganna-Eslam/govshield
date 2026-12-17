"""Rejection errors. They carry a code and a path, never a value from the plan or the table."""
from __future__ import annotations

from dataclasses import dataclass

# code -> fixed message. Messages are static on purpose: an error must never echo a cell,
# a filter value or a column name, because errors end up in logs and in the LLM's next prompt.
MESSAGES = {
    "PLAN_TOO_LARGE": "The plan is larger than the allowed size.",
    "INVALID_JSON": "The plan is not valid JSON.",
    "UNKNOWN_FIELD": "The plan has a field that is not part of the schema.",
    "MISSING_FIELD": "The plan is missing a required field.",
    "DISALLOWED_OPERATION": "This operation or option is not allowed.",
    "BAD_NAME": "A name does not match the allowed pattern.",
    "SCHEMA_ERROR": "A field has the wrong type or an invalid value.",
    "UNKNOWN_ALIAS": "The plan refers to a column alias that does not exist.",
    "SECRET_COLUMN": "Identifier and secret columns cannot be used in a plan.",
    "TYPE_MISMATCH": "The operation does not fit the type of this column.",
    "BAD_FILTER_VALUE": "A filter value cannot be read as this column's type.",
    "DUPLICATE_NAME": "An output name is used more than once.",
    "BAD_ORDER_REF": "order_by must point to a group_by alias or a metric name.",
    "LIMIT_EXCEEDED": "The plan is more complex than the configured limits allow.",
    "TABLE_TOO_LARGE": "The table has more rows than the configured limit.",
    "MISSING_COLUMN": "A column named in the schema is not present in the table.",
    "AMBIGUOUS_COLUMN": "The table has two columns with the same name.",
    "UNRESOLVED_PLACEHOLDER": "A filter value is a placeholder that cannot be matched to the question.",
    "EMPTY_PLAN": "The plan has nothing to compute.",
}


@dataclass(frozen=True)
class Issue:
    code: str
    path: str = ""          # e.g. "metrics[1].column"

    @property
    def message(self) -> str:
        return MESSAGES.get(self.code, MESSAGES["SCHEMA_ERROR"])

    def to_dict(self) -> dict:
        return {"code": self.code, "path": self.path, "message": self.message}


class PlanRejected(Exception):
    """The plan (or the table it would run on) failed validation. Nothing was executed."""

    def __init__(self, issues: list[Issue]):
        self.issues = list(issues)
        super().__init__("; ".join(f"{i.code}@{i.path}" if i.path else i.code for i in self.issues))

    def to_list(self) -> list[dict]:
        return [i.to_dict() for i in self.issues]
