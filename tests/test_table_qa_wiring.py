"""توصيل engine-data بـ table_qa.py (patch: docs/patches/table_qa_wiring.patch). بيتخطّى لو الـpatch لسه ما اتطبّقش."""
import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import table_qa  # noqa: E402

pytestmark = pytest.mark.skipif(not hasattr(table_qa, "hend_classify"), reason="table_qa wiring patch not applied")

from govshield_data import ComputePlan, TableSchema  # noqa: E402

DF = pd.DataFrame({"القسم": ["أ"] * 10 + ["د"] * 2, "الراتب": [8000 + 100 * i for i in range(12)]})


def test_guess_kinds_uses_hend_classifier():
    assert table_qa.guess_kinds(DF) == ["category", "currency"]


def test_secret_in_a_cell_blocks_the_file_before_anything_is_classified():
    bad = DF.copy()
    bad.loc[0, "القسم"] = "password: Sup3rS3cret!"
    with pytest.raises(table_qa.SecretInTable):
        table_qa.guess_kinds(bad)


def test_run_with_guard_blocks_a_differencing_pair():
    schema = TableSchema.from_columns(list(zip(DF.columns, table_qa.guess_kinds(DF))))
    guard = table_qa.DifferencingGuard(min_group=5)
    all_rows = {"version": 1, "metrics": [{"op": "avg", "column": "col_2", "as": "a"}]}
    without_d = {"version": 1, "filters": [{"column": "col_1", "op": "ne", "value": "د"}],
                 "metrics": [{"op": "avg", "column": "col_2", "as": "a"}]}
    mk = ComputePlan.model_validate
    table_qa.run(mk(all_rows), schema, DF, "ar", guard=guard)
    with pytest.raises(table_qa.DifferencingBlocked):
        table_qa.run(mk(without_d), schema, DF, "ar", guard=guard)
