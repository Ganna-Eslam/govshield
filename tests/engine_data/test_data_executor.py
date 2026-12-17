import json
import time
from datetime import date
from decimal import Decimal

import pandas as pd
import pytest

from conftest import EXAMPLES
from govshield_data import Limits, PlanRejected, TableSchema, execute_plan, parse_and_validate

D = Decimal


def run(raw, schema, df, **kw):
    plan = parse_and_validate(raw, schema, n_rows=len(df), limits=kw.get("limits", Limits()))
    return execute_plan(plan, schema, df, **kw)


def P(metrics, **kw):
    return {"version": 1, "metrics": metrics, **kw}


@pytest.fixture
def emp():
    df = pd.read_csv(EXAMPLES / "employees_ar.csv", dtype=str, keep_default_na=False)
    schema = TableSchema.from_columns([
        ("الاسم", "text"), ("القسم", "category"), ("المدينة", "category"), ("الراتب", "currency"),
        ("تاريخ التعيين", "date"), ("نسبة الأداء", "percent"), ("الرقم القومي", "id")])
    return schema, df


# Salaries after parsing: 12500.50, 9000, 15000, 11000, (null), 10250.25, 13000, 8500
def test_scalar_aggregates(emp):
    schema, df = emp
    r = run(P([{"op": "count", "as": "rows"}, {"op": "count", "column": "col_4", "as": "with_salary"},
               {"op": "sum", "column": "col_4", "as": "total"}, {"op": "avg", "column": "col_4", "as": "avg"},
               {"op": "min", "column": "col_4", "as": "lo"}, {"op": "max", "column": "col_4", "as": "hi"},
               {"op": "median", "column": "col_4", "as": "med"}]), schema, df)
    assert r.rows == [(8, 7, D("79250.75"), D("11321.54"), D("8500"), D("15000"), D("11000"))]
    assert r.rows_in == 8 and r.rows_matched == 8


def test_group_by_with_null_salary_and_share(emp):
    schema, df = emp
    r = run(P([{"op": "count", "as": "n"}, {"op": "sum", "column": "col_4", "as": "total"},
               {"op": "pct_of_total", "column": "col_4", "as": "share"}], group_by=["col_2"]), schema, df)
    got = {row[0]: row[1:] for row in r.rows}
    assert got["المبيعات"] == (4, D("40250.75"), D("50.79"))
    assert got["المحاسبة"] == (3, D("39000"), D("49.21"))
    assert got["الموارد البشرية"] == (1, None, D("0.00"))          # only null salary: sum is None, share is 0
    assert [row[0] for row in r.rows] == sorted(got)               # deterministic default order


def test_filters_and_dates(emp):
    schema, df = emp
    r = run(P([{"op": "count", "as": "n"}], filters=[
        {"column": "col_5", "op": "between", "values": ["2021-01-01", "31/12/2022"]},
        {"column": "col_3", "op": "in", "values": ["القاهرة", "الجيزة"]}]), schema, df)
    assert r.rows == [(4,)]          # emp 1 (01/03/2021), 2 (15/07/2022), 6 (12/12/2022), 7 (2021-09-09)
    r = run(P([{"op": "max", "column": "col_5", "as": "latest"}]), schema, df)
    assert r.rows == [(date(2024, 4, 3),)]
    assert r.to_raw_dict()["rows"] == [["2024-04-03"]]


def test_null_semantics_in_filters(emp):
    schema, df = emp
    count = lambda f: run(P([{"op": "count", "as": "n"}], filters=[f]), schema, df).rows[0][0]
    assert count({"column": "col_4", "op": "is_null"}) == 1
    assert count({"column": "col_4", "op": "not_null"}) == 7
    assert count({"column": "col_4", "op": "gt", "value": 0}) == 7
    assert count({"column": "col_4", "op": "ne", "value": 9000}) == 6          # the null row is not "different from 9000"
    assert count({"column": "col_6", "op": "is_null"}) == 1                    # "-" counts as empty


def test_percent_column_parsed_as_shown(emp):
    schema, df = emp
    r = run(P([{"op": "avg", "column": "col_6", "as": "perf"}]), schema, df)
    assert r.rows == [(D("78.14"),)]          # 85,72,91,64,78,88,69 -> 547/7


def test_order_limit_truncation_warning(emp):
    schema, df = emp
    r = run(P([{"op": "sum", "column": "col_4", "as": "total"}], group_by=["col_3"],
              order_by=[{"by": "total", "direction": "desc"}], limit=2), schema, df)
    assert len(r.rows) == 2
    assert r.rows[0][1] >= r.rows[1][1]
    assert any(w.code == "truncated" and w.count == 1 for w in r.warnings)


def test_missing_values_sort_last_in_both_directions(emp):
    schema, df = emp
    for d in ("asc", "desc"):
        r = run(P([{"op": "sum", "column": "col_4", "as": "total"}], group_by=["col_2"],
                  order_by=[{"by": "total", "direction": d}]), schema, df)
        assert r.rows[-1][1] is None


def test_arabic_spelling_variants_group_together():
    df = pd.DataFrame({"city": ["الإسكندرية", "الاسكندرية", "الإسكندريه", "القاهرة"], "v": [1, 2, 3, 4]})
    schema = TableSchema.from_columns([("city", "category"), ("v", "number")])
    r = run(P([{"op": "sum", "column": "col_2", "as": "s"}], group_by=["col_1"]), schema, df)
    # alef-with-hamza and plain alef are one group; ة/ه stay apart (documented rule)
    assert sorted(row[1] for row in r.rows) == [D(3), D(3), D(4)]


# ---------- numbers ----------
def test_decimal_exactness():
    df = pd.DataFrame({"v": [0.1, 0.2, 0.3]})
    schema = TableSchema.from_columns([("v", "number")])
    r = run(P([{"op": "sum", "column": "col_1", "as": "s"}]), schema, df)
    assert r.rows[0][0] == D("0.6")                       # float math gives 0.6000000000000001
    assert r.to_raw_dict()["rows"][0][0] == "0.6"


def test_money_strings_in_arabic_and_english():
    df = pd.DataFrame({"v": ["١٬٢٥٠٫٥٠", "1,250.50", "EGP 99.99", "(100)", "٠٫٠١", "bad", None]})
    schema = TableSchema.from_columns([("v", "currency")])
    r = run(P([{"op": "sum", "column": "col_1", "as": "s"}, {"op": "count", "column": "col_1", "as": "n"}]), schema, df)
    assert r.rows == [(D("2501.00"), 5)]        # 1250.50 + 1250.50 + 99.99 - 100 + 0.01
    assert [(w.code, w.column, w.count) for w in r.warnings] == [("unparseable_cells", "col_1", 1)]


def test_rounding_is_half_up_and_configurable():
    df = pd.DataFrame({"v": ["1", "2", "2"]})            # avg 1.666..., 
    schema = TableSchema.from_columns([("v", "number")])
    r = run(P([{"op": "avg", "column": "col_1", "as": "a"}, {"op": "avg", "column": "col_1", "as": "b", "round": 0},
               {"op": "avg", "column": "col_1", "as": "c", "round": 4}]), schema, df)
    assert r.rows == [(D("1.67"), D("2"), D("1.6667"))]
    df = pd.DataFrame({"v": ["0.125", "0.125"]})
    r = run(P([{"op": "avg", "column": "col_1", "as": "a", "round": 2}]), schema, df)
    assert r.rows == [(D("0.13"),)]                       # half up, not banker's rounding


def test_division_by_zero_and_empty_inputs():
    df = pd.DataFrame({"g": ["a", "b"], "v": [5, -5]})
    schema = TableSchema.from_columns([("g", "category"), ("v", "number")])
    r = run(P([{"op": "pct_of_total", "column": "col_2", "as": "share"}], group_by=["col_1"]), schema, df)
    assert [row[1] for row in r.rows] == [None, None]     # total is 0
    assert [(w.code, w.count) for w in r.warnings] == [("division_by_zero", 2)]
    # filter matches nothing: SQL-like single row, count 0, others None
    r = run(P([{"op": "count", "as": "n"}, {"op": "sum", "column": "col_2", "as": "s"}, {"op": "avg", "column": "col_2", "as": "a"},
               {"op": "median", "column": "col_2", "as": "m"}], filters=[{"column": "col_2", "op": "gt", "value": 100}]), schema, df)
    assert r.rows == [(0, None, None, None)]
    # empty table
    r = run(P([{"op": "count", "as": "n"}], group_by=["col_1"]), schema, df.iloc[0:0])
    assert r.rows == []


def test_median_even_and_odd():
    schema = TableSchema.from_columns([("v", "number")])
    med = lambda xs: run(P([{"op": "median", "column": "col_1", "as": "m"}]), schema, pd.DataFrame({"v": xs})).rows[0][0]
    assert med([3, 1, 2]) == D(2)
    assert med([4, 1, 3, 2]) == D("2.5")
    assert med([1]) == D(1)


# ---------- safety properties ----------
def test_result_uses_aliases_never_real_names(emp):
    schema, df = emp
    r = run(P([{"op": "count", "as": "n"}], group_by=["col_2"]), schema, df)
    blob = json.dumps(r.to_raw_dict(), ensure_ascii=False)
    for real in ("القسم", "الراتب", "الرقم القومي", "المدينة"):
        assert real not in blob


def test_rejected_plan_executes_nothing(emp):
    schema, df = emp
    bad = TableSchema.from_columns([("x", "number")])      # schema names a column the table does not have
    plan = parse_and_validate(P([{"op": "sum", "column": "col_1", "as": "s"}]), bad)
    with pytest.raises(PlanRejected) as e:
        execute_plan(plan, bad, df)
    assert "x" not in str(e.value)
    # an id column the Agent tried to use never reaches execution
    with pytest.raises(PlanRejected):
        run(P([{"op": "count", "column": "col_7", "as": "n"}]), schema, df)


def test_missing_and_duplicate_columns():
    schema = TableSchema.from_columns([("a", "number")])
    plan = parse_and_validate(P([{"op": "sum", "column": "col_1", "as": "s"}]), schema)
    with pytest.raises(PlanRejected) as e:
        execute_plan(plan, schema, pd.DataFrame({"b": [1]}))
    assert e.value.issues[0].code == "MISSING_COLUMN"
    with pytest.raises(PlanRejected) as e:
        execute_plan(plan, schema, pd.DataFrame([[1, 2]], columns=["a", "a"]))
    assert e.value.issues[0].code == "AMBIGUOUS_COLUMN"


def test_table_size_limit_is_enforced_at_execution():
    schema = TableSchema.from_columns([("a", "number")])
    plan = parse_and_validate(P([{"op": "count", "as": "n"}]), schema)
    with pytest.raises(PlanRejected) as e:
        execute_plan(plan, schema, pd.DataFrame({"a": range(11)}), limits=Limits(max_table_rows=10))
    assert e.value.issues[0].code == "TABLE_TOO_LARGE"


@pytest.mark.parametrize("name", ["plan_avg_salary_by_dept.json", "plan_top_earner_stats.json"])
def test_example_plans_validate_and_run(emp, name):
    schema, df = emp
    r = run(json.loads((EXAMPLES / name).read_text(encoding="utf-8")), schema, df)
    assert r.rows


def test_performance_100k_rows():
    n = 100_000
    df = pd.DataFrame({"g": [f"g{i % 50}" for i in range(n)], "v": [str(i % 977) + ".25" for i in range(n)]})
    schema = TableSchema.from_columns([("g", "category"), ("v", "currency")])
    t = time.perf_counter()
    r = run(P([{"op": "sum", "column": "col_2", "as": "s"}, {"op": "median", "column": "col_2", "as": "m"}, {"op": "count", "as": "n"}],
              group_by=["col_1"], filters=[{"column": "col_2", "op": "gt", "value": 10}]), schema, df)
    assert len(r.rows) == 50
    assert time.perf_counter() - t < 5
