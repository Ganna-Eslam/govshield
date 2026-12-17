import json

import pandas as pd
import pytest

from govshield_data import (OutputPolicy, TableSchema, parse_and_validate, protect_result, run_protected,
                            execute_plan)


def build(rows):
    df = pd.DataFrame(rows, columns=["dept", "city", "salary", "label"])
    schema = TableSchema.from_columns([("dept", "category"), ("city", "category"), ("salary", "currency"), ("label", "category")])
    return schema, df


def plan(schema, **kw):
    kw.setdefault("metrics", [{"op": "count", "as": "n"}, {"op": "avg", "column": "col_3", "as": "avg"}])
    return parse_and_validate({"version": 1, **kw}, schema)


def sample():
    rows = [("A", "x", 1000 + i, "g") for i in range(6)]            # dept A: 6 people
    rows += [("B", "x", 2000 + i, "g") for i in range(5)]           # dept B: exactly 5
    rows += [("C", "y", 999999, "g") for _ in range(2)]             # dept C: 2 people  -> hidden
    rows += [("D", "y", 5000, "g")]                                 # dept D: 1 person  -> hidden
    return build(rows)


def test_policy_floor_and_validation():
    with pytest.raises(ValueError):
        OutputPolicy(min_group_size=1)
    with pytest.raises(ValueError):
        OutputPolicy(lang="fr")
    OutputPolicy(min_group_size=2)


def test_small_groups_are_hidden_and_explained():
    schema, df = sample()
    out = run_protected(plan(schema, group_by=["col_1"]), schema, df, OutputPolicy(min_group_size=5))
    assert [r[0] for r in out.rows] == ["A", "B"]
    n = {x.code: x for x in out.notices}
    assert n["groups_hidden"].count == 2
    assert "5" in n["groups_hidden"].text and "إخفاء" in n["groups_hidden"].text
    en = run_protected(plan(schema, group_by=["col_1"]), schema, df, OutputPolicy(min_group_size=5, lang="en"))
    assert "hidden" in {x.code: x for x in en.notices}["groups_hidden"].text


def test_threshold_is_configurable_and_boundary_is_inclusive():
    schema, df = sample()
    p = plan(schema, group_by=["col_1"])
    for k, expect in [(2, ["A", "B", "C"]), (5, ["A", "B"]), (6, ["A"]), (7, [])]:
        out = run_protected(p, schema, df, OutputPolicy(min_group_size=k))
        assert [r[0] for r in out.rows] == expect


def test_nothing_about_hidden_groups_leaks():
    schema, df = sample()
    out = run_protected(plan(schema, group_by=["col_1"]), schema, df, OutputPolicy())
    blob = json.dumps(out.to_jsonable(), ensure_ascii=False)
    assert "999999" not in blob and '"C"' not in blob and '"D"' not in blob
    assert not hasattr(out, "group_sizes")


def test_scalar_answer_on_too_few_rows_is_hidden():
    schema, df = sample()
    p = plan(schema, filters=[{"column": "col_1", "op": "eq", "value": "D"}])     # one person
    out = run_protected(p, schema, df, OutputPolicy())
    assert out.rows == [] and [n.code for n in out.notices][0] == "scalar_hidden"
    ok = run_protected(plan(schema, filters=[{"column": "col_1", "op": "eq", "value": "A"}]), schema, df, OutputPolicy())
    assert ok.rows[0][0] == 6


def test_cell_resting_on_few_values_is_hidden():
    # 6 rows in the group, but only 1 salary filled in: the average IS that person's salary
    rows = [("A", "x", None, "g")] * 5 + [("A", "x", 7777, "g")]
    schema, df = build(rows)
    out = run_protected(plan(schema, group_by=["col_1"]), schema, df, OutputPolicy())
    assert out.rows == [("A", 6, None)]
    assert "7777" not in json.dumps(out.to_jsonable())
    assert any(n.code == "cells_hidden" for n in out.notices)


def test_percentage_columns_are_dropped_when_something_is_hidden():
    schema, df = sample()
    p = plan(schema, group_by=["col_1"], metrics=[{"op": "count", "as": "n"}, {"op": "pct_of_total", "column": "col_3", "as": "share"}])
    out = run_protected(p, schema, df, OutputPolicy())
    assert [c.name for c in out.columns] == ["col_1", "n"]
    assert all(len(r) == 2 for r in out.rows)
    assert any(n.code == "shares_removed" for n in out.notices)
    # nothing hidden -> shares stay
    out = run_protected(p, schema, df, OutputPolicy(min_group_size=2))
    assert [r[0] for r in out.rows] == ["A", "B", "C"]      # D (1 row) is still hidden -> shares removed again
    assert [c.name for c in out.columns] == ["col_1", "n"]
    only_big = run_protected(plan(schema, filters=[{"column": "col_1", "op": "in", "values": ["A", "B"]}], group_by=["col_1"],
                                  metrics=[{"op": "pct_of_total", "column": "col_3", "as": "share"}]), schema, df, OutputPolicy())
    assert [c.name for c in only_big.columns] == ["col_1", "share"]


def test_identifier_looking_labels_are_hidden():
    rows = [("A", "x", 1, "29801011234567")] * 6 + [("A", "x", 1, "01012345678")] * 6 + \
           [("A", "x", 1, "ahmed@example.com")] * 6 + [("A", "x", 1, "جيزة")] * 6
    schema, df = build(rows)
    out = run_protected(plan(schema, group_by=["col_4"]), schema, df, OutputPolicy())
    assert [r[0] for r in out.rows] == ["جيزة"]
    assert {n.code: n.count for n in out.notices}["labels_hidden"] == 3


def test_custom_label_scanner_can_use_detect():
    schema, df = build([("A", "x", 1, "Ahmed Ali")] * 6 + [("A", "x", 1, "Cairo")] * 6)
    out = run_protected(plan(schema, group_by=["col_4"]), schema, df,
                        OutputPolicy(label_is_sensitive=lambda s: s == "Ahmed Ali"))
    assert [r[0] for r in out.rows] == ["Cairo"]


def test_row_and_column_caps():
    rows = [(f"d{i:02d}", "x", 1, "g") for i in range(30) for _ in range(6)]
    schema, df = build(rows)
    out = run_protected(plan(schema, group_by=["col_1"]), schema, df, OutputPolicy(max_rows=10))
    assert len(out.rows) == 10 and {n.code: n.count for n in out.notices}["rows_capped"] == 20
    wide = plan(schema, group_by=["col_1", "col_2"], metrics=[{"op": "count", "as": f"m{i}"} for i in range(6)])
    out = run_protected(wide, schema, df, OutputPolicy(max_columns=4))
    assert len(out.columns) == 4 and all(len(r) == 4 for r in out.rows)


def test_everything_hidden_message():
    schema, df = sample()
    out = run_protected(plan(schema, group_by=["col_1"]), schema, df, OutputPolicy(min_group_size=50))
    assert out.rows == [] and any(n.code == "all_hidden" for n in out.notices)


def test_raw_result_does_not_print_rows():
    schema, df = sample()
    raw = execute_plan(plan(schema, group_by=["col_1"]), schema, df)
    assert "999999" not in repr(raw) and "rows=" not in repr(raw)
    assert protect_result(raw, plan(schema, group_by=["col_1"])).rows


# ---------- review round: shares next to a hidden CELL, min/max, ----------
def test_share_is_dropped_when_only_a_cell_is_hidden():
    # Both groups have 6 rows, so no row is hidden. B has only 2 salaries: its share cell is hidden.
    # If A's share were shown, B's share would be 100 - A's. So the whole share column must go.
    rows = [("A", "x", 1000, "g")] * 6 + [("B", "x", 500, "g")] * 2 + [("B", "x", None, "g")] * 4
    schema, df = build(rows)
    p = plan(schema, group_by=["col_1"], metrics=[{"op": "count", "as": "n"}, {"op": "pct_of_total", "column": "col_3", "as": "share"}])
    out = run_protected(p, schema, df, OutputPolicy())
    assert [c.name for c in out.columns] == ["col_1", "n"]
    assert [r[1] for r in out.rows] == [6, 6]
    codes = {n.code for n in out.notices}
    assert "shares_removed" in codes and "groups_hidden" not in codes
    blob = json.dumps(out.to_jsonable())
    assert "85.71" not in blob and "14.29" not in blob
    # control: every cell is supported -> the shares stay
    rows = [("A", "x", 1000, "g")] * 6 + [("B", "x", 500, "g")] * 6
    schema, df = build(rows)
    ok = run_protected(plan(schema, group_by=["col_1"], metrics=[{"op": "pct_of_total", "column": "col_3", "as": "share"}]),
                       schema, df, OutputPolicy())
    assert [c.name for c in ok.columns] == ["col_1", "share"] and [str(r[1]) for r in ok.rows] == ["66.67", "33.33"]


def test_min_max_removed_by_default_and_shown_only_above_the_extremes_threshold():
    rows = [("A", "x", 1000 + i, "g") for i in range(12)] + [("B", "x", 2000 + i, "g") for i in range(6)]
    schema, df = build(rows)
    p = plan(schema, group_by=["col_1"], metrics=[{"op": "count", "as": "n"}, {"op": "max", "column": "col_3", "as": "top"},
                                                  {"op": "min", "column": "col_3", "as": "low"}])
    out = run_protected(p, schema, df, OutputPolicy())
    assert [c.name for c in out.columns] == ["col_1", "n"]
    assert any(n.code == "extremes_removed" and n.count == 2 for n in out.notices)
    assert "1011" not in json.dumps(out.to_jsonable())
    allowed = run_protected(p, schema, df, OutputPolicy(extremes_min_size=10))
    by = {r[0]: r for r in allowed.rows}
    assert by["A"][2:] == (1011, 1000) or [str(v) for v in by["A"][2:]] == ["1011", "1000"]
    assert by["B"][2:] == (None, None)                       # 6 values < 10: hidden
    assert any(n.code == "extremes_hidden" and n.count == 2 for n in allowed.notices)
    with pytest.raises(ValueError):
        OutputPolicy(min_group_size=5, extremes_min_size=3)
