"""Table questions tab: the logic behind the Streamlit screen, with a mock LLM (no network)."""
import io
import json
import os
import pathlib
import sys

import pytest
from openpyxl import load_workbook

from conftest import EXAMPLES
from govshield_data import MockLLM, PlanRejected, QuestionBlocked

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import table_qa                                  # noqa: E402
from ui_i18n import t as _t                      # noqa: E402

NID = "29801011234567"


@pytest.fixture(scope="module")
def detect():
    os.environ.setdefault("GOVSHIELD_NER_MODEL", "none")
    os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")
    sys.path.insert(0, str(ROOT / "privacy-engine" / "detection"))
    import detect as mod
    return mod.detect


@pytest.fixture
def table(detect):
    raw = (EXAMPLES / "employees_ar.csv").read_bytes()
    loaded = table_qa.load_table("employees_ar.csv", raw)
    kinds = table_qa.guess_kinds(loaded.df)
    return loaded.df, kinds, table_qa.build_schema(loaded.df, kinds, detect)


def en(key, **kw):
    return _t(key, lang="en", **kw)


# ------------------------------------------------------------------ columns

def test_id_column_never_reaches_the_llm_view(table):
    df, kinds, schema = table
    view = {c["name"]: c for c in table_qa.columns_view(schema)}
    assert view["الرقم القومي"]["kind"] == "id" and not view["الرقم القومي"]["sent"]
    assert view["القسم"]["sent"] and view["القسم"]["label_sent"]
    assert NID not in json.dumps(schema.public_view(), ensure_ascii=False)


def test_user_can_correct_a_kind(table, detect):
    df, kinds, _ = table
    i = list(df.columns).index("المدينة")
    kinds = list(kinds)
    kinds[i] = "id"                                  # user decides the city is identifying
    schema = table_qa.build_schema(df, kinds, detect)
    assert f"col_{i + 1}" not in schema.public_view()


# ------------------------------------------------------------------ question -> plan

def test_llm_sees_only_aliases_kinds_and_masked_question(table, detect):
    df, _, schema = table
    plan = {"version": 1, "metrics": [{"op": "count", "as": "n"}]}
    llm = MockLLM([plan])
    planned = table_qa.ask(f"كام موظف زي صاحب الرقم {NID}؟", schema, detect, len(df), provider=llm)
    sent = llm.everything_sent
    assert NID not in sent and "[NID_1]" in sent
    for cell in df["الاسم"]:                          # no row value is ever sent
        assert cell not in sent
    assert planned.plan.metrics[0].name == "n"


def test_manual_plan_goes_through_the_same_checks(table, detect):
    df, _, schema = table
    ok = table_qa.manual_plan("عدد", '{"version": 1, "metrics": [{"op": "count", "as": "n"}]}',
                              schema, detect, len(df))
    assert ok.plan.metrics[0].op == "count"
    with pytest.raises(PlanRejected) as e:
        table_qa.manual_plan("x", "{not json", schema, detect, len(df))
    assert table_qa.error_key(e.value) == ("qa.err_plan", {"code": "INVALID_JSON"})
    nid_alias = next(c["alias"] for c in table_qa.columns_view(schema) if c["name"] == "الرقم القومي")
    with pytest.raises(PlanRejected) as e:              # id columns cannot be computed on
        table_qa.manual_plan("x", json.dumps({"version": 1, "metrics": [
            {"op": "count", "column": nid_alias, "as": "n"}]}), schema, detect, len(df))
    assert "SECRET_COLUMN" in table_qa.error_key(e.value)[1]["code"]


def test_errors_map_to_translations_without_values():
    key, kw = table_qa.error_key(QuestionBlocked("RESIDUAL_SENSITIVE"))
    assert key == "qa.err_question" and kw == {"code": "RESIDUAL_SENSITIVE"}
    assert en(key, **kw).endswith("(RESIDUAL_SENSITIVE).")
    key, kw = table_qa.error_key(ValueError("29801011234567 leaked?"))
    assert key == "qa.err_other" and NID not in en(key, **kw)


# ------------------------------------------------------------------ review

def test_plan_described_with_real_names(table, detect):
    df, _, schema = table
    alias = {c["name"]: c["alias"] for c in table_qa.columns_view(schema)}
    raw = {"version": 1, "filters": [{"column": alias["المدينة"], "op": "in", "values": ["القاهرة", "الجيزة"]}],
           "group_by": [alias["القسم"]],
           "metrics": [{"op": "avg", "column": alias["الراتب"], "as": "avg_salary", "round": 2}],
           "order_by": [{"by": "avg_salary", "direction": "desc"}], "limit": 5}
    planned = table_qa.manual_plan("x", json.dumps(raw), schema, detect, len(df))
    lines = table_qa.describe_plan(planned.plan, schema, en)
    assert lines == ["Filter: المدينة is one of: القاهرة, الجيزة", "Group by: القسم",
                     "Average of الراتب -> `avg_salary`", "Sort by avg_salary (descending)",
                     "First 5 row(s) only"]
    ar = table_qa.describe_plan(planned.plan, schema, lambda k, **kw: _t(k, lang="ar", **kw))
    assert ar[1] == "تجميع حسب: القسم"


# ------------------------------------------------------------------ run, guard, export

def test_run_uses_the_output_guard(table, detect):
    df, _, schema = table
    alias = {c["name"]: c["alias"] for c in table_qa.columns_view(schema)}
    total = table_qa.manual_plan("x", json.dumps({"version": 1, "metrics": [{"op": "count", "as": "n"}]}),
                                 schema, detect, len(df))
    out = table_qa.result_frame(table_qa.run(total.plan, schema, df, "en", detect), schema)
    assert out.to_dict("records") == [{"n": 8}]

    by_dept = table_qa.manual_plan("x", json.dumps({"version": 1, "group_by": [alias["القسم"]],
                                                    "metrics": [{"op": "count", "as": "n"}]}),
                                   schema, detect, len(df))
    res = table_qa.run(by_dept.plan, schema, df, "en", detect)
    assert res.notices                                  # departments under 5 people are hidden
    assert all(int(n) >= 5 for n in table_qa.result_frame(res, schema)["n"])
    assert "القسم" in table_qa.result_frame(res, schema).columns   # real name on the local screen


def test_export_blocks_formula_injection():
    import pandas as pd
    df = pd.DataFrame({"=cmd": ['=HYPERLINK("http://x","click")', "+1", "@SUM(A1)", "normal", "-5"],
                       "n": [1, 2, 3, 4, 5]})
    csv_text = table_qa.export_csv(df).decode("utf-8-sig")
    assert "'=HYPERLINK" in csv_text and "'=cmd" in csv_text and "\n'+1," in csv_text
    ws = load_workbook(io.BytesIO(table_qa.export_xlsx(df))).active
    values = [c.value for c in ws["A"]]
    assert values[1].startswith("'=") and all(c.data_type == "s" for c in ws["A"])
    assert ws["B2"].value == 1                           # numbers stay numbers
