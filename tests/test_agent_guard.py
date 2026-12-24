"""Phase 2 / أسبوع 2: Policy Guard للـ Agent (مصفوفة ثابتة، الافتراضي ممنوع)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine-data"))
import _paths  # noqa: F401,E402
from aliases import build_aliases  # noqa: E402
from column_classifier import classify_table  # noqa: E402
from guard import MATRIX, GuardDenied, check_decision, check_use  # noqa: E402

T = {
    "nid": ["29801011234567", "29905151234561", "30001011234569", "29512121234563"],
    "dept": ["a", "b", "a", "b"],
    "salary": [5000, 6000, 7000, 8000],
    "hired": ["2020-01-01", "2021-02-03", "2022-03-04", "2023-04-05"],
}


def setup():
    infos = classify_table(T)
    am = build_aliases(T, infos)
    return am, {am.col_alias[n]: i for n, i in infos.items()}


def test_matrix_is_read_only():
    with pytest.raises(TypeError):
        MATRIX["MEASURE"] = frozenset({"SELECT_RAW"})


def test_select_raw_denied_everywhere():
    for kind in MATRIX:
        with pytest.raises(GuardDenied):
            check_use(kind, "SELECT_RAW", categorical=True)


def test_good_plan_passes():
    am, infos = setup()
    check_decision({"uses": [{"column": "c3", "op": "SUM"}, {"column": "c2", "op": "GROUP_BY"},
                             {"column": "c4", "op": "MAX"}, {"column": "c1", "op": "COUNT"}]}, am, infos)


@pytest.mark.parametrize("use", [
    {"column": "c1", "op": "GROUP_BY"},      # تجميع بالهوية
    {"column": "c1", "op": "FILTER"},
    {"column": "c3", "op": "SELECT_RAW"},
    {"column": "c3", "op": "DROP"},          # عملية مش معروفة
    {"column": "c9", "op": "SUM"},           # alias مش موجود
    {"column": "c2", "op": "SUM"},           # جمع على نص
])
def test_bad_use_denied(use):
    am, infos = setup()
    with pytest.raises(GuardDenied):
        check_decision({"uses": [use]}, am, infos)


def test_malformed_decisions_denied():
    am, infos = setup()
    for bad in (None, {}, {"uses": []}, {"uses": [{"column": "c3", "op": "SUM", "sql": "x"}]},
                {"uses": "c3"}):
        with pytest.raises(GuardDenied):
            check_decision(bad, am, infos)


def test_group_by_needs_categorical_text():
    with pytest.raises(GuardDenied):
        check_use("TEXT", "GROUP_BY", categorical=False)
    check_use("TEXT", "GROUP_BY", categorical=True)
