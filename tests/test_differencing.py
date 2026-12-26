"""Differencing: سؤالين نتيجتهم بتتطرح بتعرّف مجموعة أصغر من الحد الأدنى."""
import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine-data"))
import _paths  # noqa: F401,E402
from classifier_adapter import hend_classify  # noqa: E402
from differencing import DifferencingBlocked, DifferencingGuard  # noqa: E402
from govshield_data import ComputePlan, TableSchema  # noqa: E402

N = 30
DF = pd.DataFrame({
    "القسم": ["أ"] * 10 + ["ب"] * 10 + ["ج"] * 8 + ["د"] * 2,
    "الراتب": [8000 + 100 * i for i in range(N)],
    "المدينة": (["القاهرة", "الجيزة"] * 15),
})


def schema():
    return TableSchema.from_dataframe(DF, hend_classify)


def plan(**kw):
    base = {"version": 1, "metrics": [{"op": "avg", "column": "col_2", "as": "a"}]}
    base.update(kw)
    return ComputePlan.model_validate(base) if hasattr(ComputePlan, "model_validate") else ComputePlan(**base)


ALL = {}
NOT_D = {"filters": [{"column": "col_1", "op": "ne", "value": "د"}]}                    # الكل ما عدا د (2 صفوف)
NOT_C_D = {"filters": [{"column": "col_1", "op": "in", "values": ["أ", "ب"]}]}           # أ و ب = 20
ONLY_A = {"filters": [{"column": "col_1", "op": "eq", "value": "أ"}]}                   # 10


def test_subtracting_two_aggregates_that_isolate_a_tiny_group_is_blocked():
    g = DifferencingGuard(min_group=5)
    g.check_and_record(plan(**ALL), schema(), DF)                      # كل الـ30
    with pytest.raises(DifferencingBlocked) as e:
        g.check_and_record(plan(**NOT_D), schema(), DF)                # 28: الفرق = قسم د (2) أقل من 5
    assert e.value.code == "DIFFERENCING" and "د" not in str(e.value)


def test_order_does_not_matter():
    g = DifferencingGuard(min_group=5)
    g.check_and_record(plan(**NOT_D), schema(), DF)
    with pytest.raises(DifferencingBlocked):
        g.check_and_record(plan(**ALL), schema(), DF)


def test_big_gap_between_nested_sets_is_allowed():
    g = DifferencingGuard(min_group=5)
    g.check_and_record(plan(**ALL), schema(), DF)                      # 30
    g.check_and_record(plan(**NOT_C_D), schema(), DF)                  # 20: الفرق 10، تمام


def test_unrelated_sets_are_allowed():
    g = DifferencingGuard(min_group=5)
    g.check_and_record(plan(group_by=["col_1"]), schema(), DF)          # أ ب ج (د مخفية لأنها 2)
    g.check_and_record(plan(group_by=["col_3"]), schema(), DF)          # القاهرة/الجيزة: متقاطعين مش متداخلين


def test_group_by_then_filter_that_nests_inside_a_group():
    g = DifferencingGuard(min_group=5)
    g.check_and_record(plan(**ONLY_A), schema(), DF)                    # 10 صفوف (قسم أ)
    flt = {"filters": [{"column": "col_1", "op": "eq", "value": "أ"},
                       {"column": "col_2", "op": "lt", "value": 8800}]}   # 8 من الـ10: الفرق 2
    with pytest.raises(DifferencingBlocked):
        g.check_and_record(plan(**flt), schema(), DF)


def test_repeating_the_same_question_is_fine():
    g = DifferencingGuard(min_group=5)
    for _ in range(3):
        g.check_and_record(plan(**ALL), schema(), DF)


def test_hidden_small_groups_are_not_tracked():
    g = DifferencingGuard(min_group=5)
    g.check_and_record(plan(group_by=["col_1"]), schema(), DF)
    assert len(g._seen) == 3                                            # أ ب ج بس


def test_blocked_question_is_not_recorded_and_reset_clears():
    g = DifferencingGuard(min_group=5)
    g.check_and_record(plan(**ALL), schema(), DF)
    with pytest.raises(DifferencingBlocked):
        g.check_and_record(plan(**NOT_D), schema(), DF)
    assert len(g._seen) == 1
    g.reset()
    g.check_and_record(plan(**NOT_D), schema(), DF)


def test_session_cap_fails_closed():
    g = DifferencingGuard(min_group=5, max_tracked=2)
    g.check_and_record(plan(**ALL), schema(), DF)
    g.check_and_record(plan(**NOT_C_D), schema(), DF)
    with pytest.raises(DifferencingBlocked) as e:
        g.check_and_record(plan(**ONLY_A), schema(), DF)
    assert e.value.code == "TOO_MANY_QUERIES"
