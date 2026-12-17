"""Regressions found before Week 3: limit, order_by, placeholders, median, tool_choice."""
import pandas as pd
import pytest

from govshield_data.errors import PlanRejected
from govshield_data.llm import AnthropicProvider, MockLLM
from govshield_data.output_guard import OutputPolicy, run_protected
from govshield_data.planner import request_plan
from govshield_data.schema_map import TableSchema
from govshield_data.validator import parse_and_validate

SCHEMA = TableSchema.from_columns([("name", "category"), ("dep", "category"), ("sal", "currency")])
DF = pd.DataFrame({
    "name": [f"e{i}" for i in range(13)],
    "dep": ["A"] * 5 + ["B"] * 6 + ["C"] * 2,
    "sal": [5000, 6000, 7000, 8000, 9000, 10000, 11000, 12000, 13000, 14000, 15000, 40000, 41000],
})


def run(metrics, policy=OutputPolicy(), **parts):
    plan = parse_and_validate({"version": 1, "metrics": metrics, **parts}, SCHEMA)
    return run_protected(plan, SCHEMA, DF, policy)


def codes(result):
    return {n.code for n in result.notices}


@pytest.mark.parametrize("limit", [1, 2])
def test_limit_does_not_hide_a_small_group_from_the_guard(limit):
    r = run([{"op": "pct_of_total", "column": "col_3", "as": "share"}], group_by=["col_2"],
            order_by=[{"by": "col_2", "direction": "asc"}], limit=limit)
    assert "shares_removed" in codes(r) and "groups_hidden" in codes(r)
    assert [c.name for c in r.columns] == ["col_2"]
    assert len(r.rows) == limit


def test_limit_counts_visible_rows_only():
    # C (hidden) has the highest total: "top 1" must give the best VISIBLE group, not nothing.
    r = run([{"op": "sum", "column": "col_3", "as": "t"}], group_by=["col_2"],
            order_by=[{"by": "t", "direction": "desc"}], limit=1)
    assert [row[0] for row in r.rows] == ["B"]


@pytest.mark.parametrize("op", ["max", "median"])
def test_order_by_a_removed_column_reveals_no_ranking(op):
    r = run([{"op": op, "column": "col_3", "as": "x"}], group_by=["col_2"],
            order_by=[{"by": "x", "direction": "desc"}])
    assert [row[0] for row in r.rows] == ["A", "B"]          # by label, not by the hidden value
    assert "order_ignored" in codes(r)


@pytest.mark.parametrize("filters", [[], [{"column": "col_2", "op": "eq", "value": "A"}]])
def test_median_is_removed_by_default(filters):
    r = run([{"op": "median", "column": "col_3", "as": "m"}], filters=filters)
    assert "m" not in [c.name for c in r.columns]
    assert "extremes_removed" in codes(r)


def test_median_shown_only_for_groups_above_the_chosen_size():
    r = run([{"op": "median", "column": "col_3", "as": "m"}], OutputPolicy(extremes_min_size=6),
            group_by=["col_2"])
    assert [row[1] is None for row in r.rows] == [True, False]


def _detect_name(text):
    i = text.find("e12")
    return [] if i < 0 else [{"type": "NAME", "start": i, "end": i + 3}]


def _ask(value, op="ne"):
    answer = {"version": 1, "filters": [{"column": "col_1", "op": op, "value": value}],
              "metrics": [{"op": "sum", "column": "col_3", "as": "t"}]}
    llm = MockLLM([answer])
    return llm, request_plan("total without e12", SCHEMA, llm, _detect_name)


def test_placeholder_is_restored_locally_and_never_sent():
    llm, query = _ask("[NAME_1]")
    assert query.plan.filters[0].value == "e12"
    assert "e12" not in llm.everything_sent
    assert "e12" not in repr(query)


@pytest.mark.parametrize("value", ["[NAME_2]", "NAME_1", "[name_1]"])
def test_unresolved_placeholder_is_refused_not_answered_wrongly(value):
    with pytest.raises(PlanRejected) as e:
        _ask(value)
    assert "UNRESOLVED_PLACEHOLDER" in str(e.value.issues)


def test_request_does_not_force_tool_use():
    class Session:
        def post(self, url, headers, json, timeout):
            self.body = json

            class R:
                status_code = 200

                def json(self):
                    return {"content": [{"type": "tool_use", "name": "submit_plan", "input": {"version": 1}}]}
            return R()

    s = Session()
    AnthropicProvider("k", "m", session=s).complete("sys", "user", {"type": "object"})
    assert s.body["tool_choice"] == {"type": "auto"}
