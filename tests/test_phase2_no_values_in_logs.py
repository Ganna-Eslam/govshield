"""معيار قبول الخطة: مفيش قيمة حساسة في اللوجات ولا في رسائل الأخطاء (وحدات الشخص 1 في تحليل الجداول)."""
import logging
import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine-data"))
import _paths  # noqa: F401,E402
from classifier_adapter import check_table, hend_classify, unsure_columns  # noqa: E402
from column_classifier import classify_table  # noqa: E402
from differencing import DifferencingBlocked, DifferencingGuard  # noqa: E402
from govshield_data import ComputePlan, OutputPolicy, TableSchema, run_protected  # noqa: E402
from secrets_check import SecretInTable  # noqa: E402

NIDS = [f"2980101123{4000 + i}" for i in range(12)]
SECRET = "Sup3rS3cret-Value-91"
DF = pd.DataFrame({"الاسم": [f"موظف سري {i}" for i in range(12)], "القسم": ["أ"] * 10 + ["ب"] * 2,
                   "الراتب": [8000 + 137 * i for i in range(12)], "الرقم القومي": NIDS})
VALUES = NIDS + [f"موظف سري {i}" for i in range(12)] + [SECRET, "8137", "8274"]


def mk(**kw):
    base = {"version": 1, "metrics": [{"op": "avg", "column": "col_3", "as": "a"}]}
    base.update(kw)
    return ComputePlan.model_validate(base)


def test_no_value_reaches_logs_stdout_or_exceptions(caplog, capsys):
    messages = []
    with caplog.at_level(logging.DEBUG):
        classify_table(DF)
        unsure_columns(DF)
        check_table(DF)
        schema = TableSchema.from_dataframe(DF, hend_classify)
        guard = DifferencingGuard(min_group=5)
        guard.check_and_record(mk(), schema, DF)
        run_protected(mk(group_by=["col_2"]), schema, DF, OutputPolicy())
        with pytest.raises(DifferencingBlocked) as e1:
            guard.check_and_record(mk(filters=[{"column": "col_2", "op": "eq", "value": "أ"},
                                               {"column": "col_3", "op": "lt", "value": 9300}]), schema, DF)
        messages.append(str(e1.value))
        bad = DF.copy()
        bad.loc[2, "القسم"] = f"password: {SECRET}"
        with pytest.raises(SecretInTable) as e2:
            check_table(bad)
        messages.append(str(e2.value))
    out = capsys.readouterr()
    logged = caplog.text + out.out + out.err + " ".join(messages)
    assert not [v for v in VALUES if v in logged]
