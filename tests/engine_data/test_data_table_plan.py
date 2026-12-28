"""kind "table": new computed columns, row by row, on the original table (local only)."""
from decimal import Decimal

import pandas as pd
import pytest

from govshield_data import Limits, PlanRejected, TableSchema, execute_plan, parse_and_validate
from govshield_data.executor import execute_table


def codes(raw, schema, n=None):
    with pytest.raises(PlanRejected) as e:
        parse_and_validate(raw, schema, n_rows=n)
    return {i.code for i in e.value.issues}


@pytest.fixture
def tbl():
    df = pd.DataFrame({"الاسم": ["أ", "ب", "ج", "د"], "المدينة": ["القاهرة", "الجيزة", "القاهرة", "الجيزة"],
                       "الراتب": ["1000", "2000", "", "4000"], "الخصم": ["100", "0", "50", "400"]})
    schema = TableSchema.from_columns([("الاسم", "text"), ("المدينة", "category"),
                                       ("الراتب", "currency"), ("الخصم", "currency")])
    return schema, df


def T(derive, **kw):
    return {"version": 1, "kind": "table", "derive": derive, **kw}


def run(raw, schema, df):
    plan = parse_and_validate(raw, schema, n_rows=len(df))
    return execute_table(plan, schema, df)


def test_percent_raise_keeps_all_rows_and_columns(tbl):
    schema, df = tbl
    out, warns = run(T([{"name": "new_salary", "op": "pct_up", "column": "col_3", "value": 20}]), schema, df)
    assert list(out.columns) == ["الاسم", "المدينة", "الراتب", "الخصم", "new_salary"]
    assert out["new_salary"].tolist() == ["1200.00", "2400.00", None, "4800.00"]   # empty salary stays empty
    assert out["الاسم"].tolist() == ["أ", "ب", "ج", "د"]


def test_pct_down_add_sub_mul(tbl):
    schema, df = tbl
    out, _ = run(T([
        {"name": "a", "op": "pct_down", "column": "col_3", "value": 10, "round": 0},
        {"name": "b", "op": "add", "column": "col_3", "value": 5},
        {"name": "c", "op": "sub", "column": "col_3", "other": "col_4"},
        {"name": "d", "op": "mul", "column": "col_3", "value": 1.5}]), schema, df)
    assert out["a"].tolist() == ["900", "1800", None, "3600"]
    assert out["b"].tolist() == ["1005.00", "2005.00", None, "4005.00"]
    assert out["c"].tolist() == ["900.00", "2000.00", None, "3600.00"]
    assert out["d"].tolist() == ["1500.00", "3000.00", None, "6000.00"]


def test_filter_selects_rows(tbl):
    schema, df = tbl
    out, _ = run(T([{"name": "x", "op": "pct_up", "column": "col_3", "value": 10}],
                   filters=[{"column": "col_2", "op": "eq", "value": "القاهرة"}]), schema, df)
    assert out["الاسم"].tolist() == ["أ", "ج"] and out["x"].tolist() == ["1100.00", None]


def test_division_by_zero_leaves_empty_and_warns(tbl):
    schema, df = tbl
    out, warns = run(T([{"name": "r", "op": "div", "column": "col_3", "other": "col_4", "round": 1}]), schema, df)
    assert out["r"].tolist() == ["10.0", None, None, "10.0"]
    assert [w.code for w in warns] == ["division_by_zero"] and warns[0].count == 1


def test_original_frame_untouched(tbl):
    schema, df = tbl
    before = df.copy()
    run(T([{"name": "x", "op": "mul", "column": "col_3", "value": 2}]), schema, df)
    pd.testing.assert_frame_equal(df, before)


def test_limit_caps_rows(tbl):
    schema, df = tbl
    out, warns = run(T([{"name": "x", "op": "add", "column": "col_3", "value": 1}], limit=2), schema, df)
    assert len(out) == 2 and any(w.code == "truncated" for w in warns)


def test_rejections(tbl):
    schema, _ = tbl
    assert "TYPE_MISMATCH" in codes(T([{"name": "x", "op": "mul", "column": "col_2", "value": 2}]), schema)   # category
    assert "UNKNOWN_ALIAS" in codes(T([{"name": "x", "op": "mul", "column": "col_9", "value": 2}]), schema)
    assert "DUPLICATE_NAME" in codes(T([{"name": "col_3", "op": "mul", "column": "col_3", "value": 2}]), schema)
    assert "DUPLICATE_NAME" in codes(T([{"name": "x", "op": "mul", "column": "col_3", "value": 2},
                                       {"name": "x", "op": "add", "column": "col_3", "value": 1}]), schema)
    assert "BAD_FILTER_VALUE" in codes(T([{"name": "x", "op": "div", "column": "col_3", "value": 0}]), schema)
    assert "SCHEMA_ERROR" in codes(T([{"name": "x", "op": "pct_up", "column": "col_3", "other": "col_4"}]), schema)
    assert "SCHEMA_ERROR" in codes(T([{"name": "x", "op": "add", "column": "col_3"}]), schema)               # no operand
    assert "EMPTY_PLAN" in codes(T([]), schema)
    assert "DISALLOWED_OPERATION" in codes(T([{"name": "x", "op": "eval", "column": "col_3", "value": 1}]), schema)
    assert "SCHEMA_ERROR" in codes({"version": 1, "kind": "table", "derive": [
        {"name": "x", "op": "add", "column": "col_3", "value": 1}], "metrics": [{"op": "count", "as": "n"}]}, schema)
    assert "SCHEMA_ERROR" in codes({"version": 1, "derive": [{"name": "x", "op": "add", "column": "col_3", "value": 1}],
                                    "metrics": [{"op": "count", "as": "n"}]}, schema)       # derive needs kind table


def test_secret_and_id_columns_refused():
    df = pd.DataFrame({"n": ["1"], "id": ["29001010101010"]})
    schema = TableSchema.from_columns([("n", "number"), ("id", "id")])
    assert "SECRET_COLUMN" in codes(T([{"name": "x", "op": "add", "column": "col_2", "value": 1}]), schema)


def test_execute_plan_refuses_a_table_plan(tbl):
    schema, df = tbl
    plan = parse_and_validate(T([{"name": "x", "op": "add", "column": "col_3", "value": 1}]), schema, n_rows=4)
    with pytest.raises(PlanRejected):
        execute_plan(plan, schema, df)


def test_old_aggregate_plans_unchanged(tbl):
    schema, df = tbl
    plan = parse_and_validate({"version": 1, "metrics": [{"op": "sum", "column": "col_3", "as": "t"}]}, schema, n_rows=4)
    assert plan.kind == "aggregate"
    assert execute_plan(plan, schema, df).rows == [(Decimal("7000"),)]


# ------------------------------------------------------------------ kind "dashboard"
def D(panels, **kw):
    return {"version": 1, "kind": "dashboard", "panels": panels, **kw}


KPI = {"chart": "kpi", "metrics": [{"op": "avg", "column": "col_3", "as": "avg_salary"}]}
BAR = {"chart": "bar", "group_by": ["col_2"], "metrics": [{"op": "sum", "column": "col_3", "as": "total"}]}


def test_dashboard_plan_parses_and_every_panel_is_a_normal_aggregate(tbl):
    schema, df = tbl
    plan = parse_and_validate(D([KPI, BAR], filters=[{"column": "col_2", "op": "ne", "value": "x"}]), schema, n_rows=4)
    assert plan.kind == "dashboard" and len(plan.panels) == 2
    sub = plan.panel_plan(1)
    assert sub.kind == "aggregate" and sub.group_by == ["col_2"] and len(sub.filters) == 1
    assert execute_plan(sub, schema, df).rows  # runs through the normal engine


def test_dashboard_rejections(tbl):
    schema, _ = tbl
    assert "EMPTY_PLAN" in codes(D([]), schema)
    assert "SCHEMA_ERROR" in codes(D([{"chart": "bar", "metrics": KPI["metrics"]}]), schema)             # bar needs a group
    assert "SCHEMA_ERROR" in codes(D([{"chart": "kpi", "group_by": ["col_2"], "metrics": KPI["metrics"]}]), schema)
    assert "DISALLOWED_OPERATION" in codes(D([{"chart": "radar", "metrics": KPI["metrics"]}]), schema)
    assert "SCHEMA_ERROR" in codes(D([KPI], metrics=[{"op": "count", "as": "n"}]), schema)                # top-level metrics
    bad = {"chart": "bar", "group_by": ["col_3"], "metrics": [{"op": "sum", "column": "col_3", "as": "t"}]}
    c = codes(D([KPI, bad]), schema)
    assert "TYPE_MISMATCH" in c                                                                           # grouping by a currency
    assert "LIMIT_EXCEEDED" in codes(D([KPI] * 7), schema)


def test_dashboard_error_path_names_the_panel(tbl):
    schema, _ = tbl
    bad = {"chart": "bar", "group_by": ["col_9"], "metrics": KPI["metrics"]}
    with pytest.raises(PlanRejected) as e:
        parse_and_validate(D([KPI, bad]), schema)
    assert any(i.path.startswith("panels[1]") for i in e.value.issues)
