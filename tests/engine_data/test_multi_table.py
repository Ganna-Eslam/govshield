"""Several tables in advanced mode: df, df2, df3 ... are merged locally; the model sees aliases and kinds only."""
import json

import pandas as pd

from govshield_data import MockLLM, TableSchema
from govshield_data.code_agent import prefixed_schema, run_advanced
from govshield_data.code_runner import run_code
from govshield_data.question_gate import GatedQuestion

SECRET = "Zagazig-77"
MERGE = ("m = df.merge(df2, left_on='col_1', right_on='t2_col_1', how='left')\n"
         "result = m.groupby('t2_col_2')['col_3'].sum().reset_index()")


def _main():
    return pd.DataFrame({"emp": ["E1", "E2", "E3", "E4"], "dept": ["a", "a", "b", "b"], "pay": ["10", "20", "30", "40"]})


def _other():
    return pd.DataFrame({"emp": ["E1", "E2", "E3", "E4"], "city": [SECRET, "Mansoura-5", "Mansoura-5", SECRET]})


def _schemas():
    s1 = TableSchema.from_columns([("emp", "id"), ("dept", "category"), ("pay", "number")])
    s2 = prefixed_schema(TableSchema.from_columns([("emp", "id"), ("city", "category")]), "t2_")
    return s1, s2


def _llm(code):
    def respond(system, user, schema):
        if system.startswith("You plan"):
            return {"steps": ["merge", "sum"]}
        return {"code": code}
    return MockLLM(respond)


def test_runner_exposes_df2_and_merge_works():
    a = pd.DataFrame({"col_1": ["x", "y"], "col_2": [1.0, 2.0]})
    b = pd.DataFrame({"t2_col_1": ["x", "y"], "t2_col_2": ["p", "q"]})
    out = run_code("result = df.merge(df2, left_on='col_1', right_on='t2_col_1')[['t2_col_2', 'col_2']]", a, {"df2": b})
    assert out["ok"] and out["rows"] == [["p", "1.0"], ["q", "2.0"]]


def test_missing_table_is_a_runtime_error_not_a_crash():
    out = run_code("result = df2", pd.DataFrame({"col_1": [1]}))
    assert out["ok"] is False and out["code"] == "RUNTIME_NAMEERROR"


def test_agent_merges_two_tables_and_the_model_sees_no_values():
    s1, s2 = _schemas()
    llm = _llm(MERGE)
    g = GatedQuestion("total pay per city", {})
    res = run_advanced(g, s1, _main(), llm, extras=[("df2", s2, _other())])
    assert sorted(map(tuple, res.rows)) == [("Mansoura-5", "50.0"), (SECRET, "50.0")]
    sent = json.dumps(llm.calls, ensure_ascii=False)
    assert "other_tables" in sent and "t2_col_2" in sent
    for secret in (SECRET, "E1", "Mansoura"):
        assert secret not in sent


def test_id_columns_are_listed_by_alias_and_kind_only():
    s1, s2 = _schemas()
    view = s1.public_view(include_ids=True)
    assert view["col_1"] == {"kind": "id"} and "col_1" not in s1.public_view()
    secret = TableSchema.from_columns([("pw", "secret")])
    assert secret.public_view(include_ids=True) == {}


def test_prefixed_schema_keeps_kinds_and_names():
    _, s2 = _schemas()
    assert s2.aliases() == ["t2_col_1", "t2_col_2"] and s2.get("t2_col_2").real_name == "city"
