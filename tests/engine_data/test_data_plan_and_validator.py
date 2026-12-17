import json

import pytest

from govshield_data import (ColumnKind, Limits, PlanRejected, TableSchema, parse_and_validate,
                            parse_plan)

SCHEMA = TableSchema.from_columns([
    ("name", "text"), ("city", "category"), ("salary", "currency"), ("hired", "date"),
    ("national_id", "id"), ("password", "secret"), ("score", "percent"),
])
# col_1 text, col_2 category, col_3 currency, col_4 date, col_5 id, col_6 secret, col_7 percent


def plan(**over):
    base = {"version": 1, "metrics": [{"op": "count", "as": "n"}]}
    base.update(over)
    return base


def codes(exc: PlanRejected):
    return {i.code for i in exc.issues}


def reject(raw, **kw):
    with pytest.raises(PlanRejected) as e:
        parse_and_validate(raw, SCHEMA, **kw)
    return e.value


def test_valid_plan_passes():
    p = parse_and_validate(plan(
        filters=[{"column": "col_3", "op": "gte", "value": "1000"},
                 {"column": "col_2", "op": "in", "values": ["القاهرة", "الجيزة"]},
                 {"column": "col_4", "op": "between", "values": ["2024-01-01", "2024-12-31"]}],
        group_by=["col_2"],
        metrics=[{"op": "avg", "column": "col_3", "as": "avg_salary", "round": 1},
                 {"op": "pct_of_total", "as": "share"}],
        order_by=[{"by": "avg_salary", "direction": "desc"}], limit=5), SCHEMA, n_rows=100)
    assert p.limit == 5


# ---------- plan.py: shape ----------
@pytest.mark.parametrize("bad_op", ["delete", "exec", "sum; drop table", "SUM", "stddev", "__import__"])
def test_unknown_metric_ops_are_rejected(bad_op):
    e = reject(plan(metrics=[{"op": bad_op, "column": "col_3", "as": "x"}]))
    assert "DISALLOWED_OPERATION" in codes(e)


def test_unknown_filter_op_rejected():
    assert "DISALLOWED_OPERATION" in codes(reject(plan(filters=[{"column": "col_2", "op": "like", "value": "%"}])))


def test_extra_fields_rejected_everywhere():
    assert "UNKNOWN_FIELD" in codes(reject(plan(sql="select *")))
    assert "UNKNOWN_FIELD" in codes(reject(plan(metrics=[{"op": "count", "as": "n", "expr": "1+1"}])))
    assert "UNKNOWN_FIELD" in codes(reject(plan(filters=[{"column": "col_2", "op": "eq", "value": "a", "x": 1}])))


@pytest.mark.parametrize("name", ["Col_1", "1col", "col-1", "col 1", "col_1; DROP", "../x", "", "a" * 33, "عمود"])
def test_alias_pattern_blocks_anything_that_is_not_a_plain_name(name):
    e = reject(plan(group_by=[name]))
    assert "BAD_NAME" in codes(e)


def test_wrong_version_missing_metrics_and_empty_plan():
    assert reject({"version": 2, "metrics": [{"op": "count", "as": "n"}]})
    assert "MISSING_FIELD" in codes(reject({"metrics": [{"op": "count", "as": "n"}]}))
    assert "EMPTY_PLAN" in codes(reject({"version": 1, "metrics": []}))


def test_metric_needs_column_and_filter_value_shapes():
    assert reject(plan(metrics=[{"op": "sum", "as": "s"}]))
    assert reject(plan(filters=[{"column": "col_3", "op": "gt"}]))
    assert reject(plan(filters=[{"column": "col_3", "op": "between", "values": [1]}]))
    assert reject(plan(filters=[{"column": "col_2", "op": "in", "values": []}]))
    assert reject(plan(filters=[{"column": "col_2", "op": "is_null", "value": "x"}]))


def test_json_text_input_rules():
    assert parse_plan(json.dumps(plan())).version == 1
    assert "INVALID_JSON" in codes(reject("not json"))
    assert "INVALID_JSON" in codes(reject('{"version": 1, "limit": NaN, "metrics": []}'))
    assert "SCHEMA_ERROR" in codes(reject("[1,2,3]"))
    assert "PLAN_TOO_LARGE" in codes(reject(json.dumps(plan(filters=[{"column": "col_2", "op": "eq", "value": "x" * 20_000}]))))


def test_strict_types():
    assert reject(plan(limit="5"))              # a string is not an int
    assert reject(plan(limit=0))
    assert reject(plan(metrics=[{"op": "avg", "column": "col_3", "as": "a", "round": 9}]))
    assert reject(plan(filters=[{"column": "col_2", "op": "eq", "value": {"$ne": 1}}]))


# ---------- validator.py: the plan against this table ----------
def test_unknown_alias():
    assert "UNKNOWN_ALIAS" in codes(reject(plan(group_by=["col_99"])))
    assert "UNKNOWN_ALIAS" in codes(reject(plan(metrics=[{"op": "sum", "column": "salary", "as": "s"}])))  # real name, not alias


@pytest.mark.parametrize("alias", ["col_5", "col_6"])
def test_id_and_secret_columns_cannot_be_used_anywhere(alias):
    assert "SECRET_COLUMN" in codes(reject(plan(group_by=[alias])))
    assert "SECRET_COLUMN" in codes(reject(plan(filters=[{"column": alias, "op": "eq", "value": "1"}])))
    assert "SECRET_COLUMN" in codes(reject(plan(metrics=[{"op": "count", "column": alias, "as": "c"}])))


def test_type_mismatches():
    assert "TYPE_MISMATCH" in codes(reject(plan(metrics=[{"op": "sum", "column": "col_2", "as": "s"}])))
    assert "TYPE_MISMATCH" in codes(reject(plan(metrics=[{"op": "avg", "column": "col_4", "as": "s"}])))
    assert "TYPE_MISMATCH" in codes(reject(plan(group_by=["col_3"])))          # money is not a group key
    assert "TYPE_MISMATCH" in codes(reject(plan(group_by=["col_1"])))          # nor is free text
    assert "TYPE_MISMATCH" in codes(reject(plan(filters=[{"column": "col_2", "op": "gt", "value": "a"}])))
    parse_and_validate(plan(metrics=[{"op": "max", "column": "col_4", "as": "latest"}]), SCHEMA)  # date max is fine


def test_filter_values_must_fit_column_type():
    assert "BAD_FILTER_VALUE" in codes(reject(plan(filters=[{"column": "col_3", "op": "gt", "value": "lots"}])))
    assert "BAD_FILTER_VALUE" in codes(reject(plan(filters=[{"column": "col_4", "op": "eq", "value": "31/02/2025"}])))
    parse_and_validate(plan(filters=[{"column": "col_3", "op": "gt", "value": "١٠٠٠"}]), SCHEMA)  # Arabic digits ok


def test_names_must_be_unique_and_order_by_must_point_at_an_output():
    assert "DUPLICATE_NAME" in codes(reject(plan(group_by=["col_2"], metrics=[{"op": "count", "as": "col_2"}])))
    assert "DUPLICATE_NAME" in codes(reject(plan(metrics=[{"op": "count", "as": "n"}, {"op": "count", "column": "col_1", "as": "n"}])))
    assert "BAD_ORDER_REF" in codes(reject(plan(order_by=[{"by": "col_3"}])))


def test_limits():
    tight = Limits(max_filters=1, max_metrics=1, max_group_by=1, max_output_rows=10, max_table_rows=50, max_in_values=2)
    f = {"column": "col_2", "op": "eq", "value": "a"}
    assert "LIMIT_EXCEEDED" in codes(reject(plan(filters=[f, f]), limits=tight))
    assert "LIMIT_EXCEEDED" in codes(reject(plan(metrics=[{"op": "count", "as": "a"}, {"op": "count", "as": "b"}]), limits=tight))
    assert "LIMIT_EXCEEDED" in codes(reject(plan(group_by=["col_2", "col_4"]), limits=tight))
    assert "LIMIT_EXCEEDED" in codes(reject(plan(limit=11), limits=tight))
    assert "LIMIT_EXCEEDED" in codes(reject(plan(filters=[{"column": "col_2", "op": "in", "values": ["a", "b", "c"]}]), limits=tight))
    assert "TABLE_TOO_LARGE" in codes(reject(plan(), n_rows=51, limits=tight))


def test_all_problems_are_reported_together():
    e = reject(plan(group_by=["col_99", "col_5"], metrics=[{"op": "sum", "column": "col_2", "as": "s"}]))
    assert {"UNKNOWN_ALIAS", "SECRET_COLUMN", "TYPE_MISMATCH"} <= codes(e)


def test_errors_never_echo_values_or_names():
    marker = "TOP-SECRET-VALUE-123"
    raws = [
        plan(filters=[{"column": "col_3", "op": "gt", "value": marker}]),
        plan(filters=[{"column": "col_2", "op": "like", "value": marker}]),
        plan(group_by=[marker]),
        plan(metrics=[{"op": marker, "as": "x"}]),
        plan(**{marker: 1}),
        json.dumps(plan(limit=marker)),
    ]
    for raw in raws:
        e = reject(raw)
        blob = str(e) + json.dumps(e.to_list(), ensure_ascii=False) + repr(e.issues)
        assert marker not in blob


def test_public_view_hides_names_ids_and_secrets():
    view = SCHEMA.public_view()
    assert {a: v["kind"] for a, v in view.items()} == {
        "col_1": "text", "col_2": "category", "col_3": "currency", "col_4": "date", "col_7": "percent"}
    assert all("label" not in v for v in view.values())          # no label until detect() cleared it
    assert "salary" not in repr(SCHEMA) + str(view) + repr(SCHEMA.get("col_3"))
