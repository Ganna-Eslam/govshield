"""Advanced mode: the checker refuses dangerous code, the runner runs the rest in a child process."""
import pandas as pd
import pytest

from govshield_data.code_check import check_code
from govshield_data.code_runner import run_code


def _df():
    return pd.DataFrame({"col_1": ["A", "A", "B", "B", "B"], "col_2": [10, 20, 30, 40, 50]})


def _codes(src):
    return [i.code for i in check_code(src)]


GOOD = "result = df.groupby('col_1')['col_2'].mean().reset_index()"


def test_good_code_passes_and_runs():
    assert check_code(GOOD) == []
    out = run_code(GOOD, _df())
    assert out["ok"] and out["columns"] == ["col_1", "col_2"] and out["rows"] == [["A", "15.0"], ["B", "40.0"]]


def test_allowed_imports_work_and_return_a_series_and_scalars():
    out = run_code("import pandas as pd\nimport statistics\nfrom math import sqrt\n"
                   "result = pd.DataFrame({'sd': [statistics.pstdev(df['col_2'].tolist())], 'r': [sqrt(16)]})", _df())
    assert out["ok"] and out["rows"][0][1] == "4.0"
    assert run_code("result = df['col_2'].sum()", _df())["rows"] == [["150"]]
    assert run_code("result = df['col_2'].describe()", _df())["ok"]


@pytest.mark.parametrize("src,code", [
    ("import os\nresult = 1", "FORBIDDEN_IMPORT"),
    ("import subprocess\nresult = 1", "FORBIDDEN_IMPORT"),
    ("import pandas.io.common\nresult = 1", "FORBIDDEN_IMPORT"),
    ("from os import system\nresult = 1", "FORBIDDEN_IMPORT"),
    ("from pandas import *\nresult = 1", "FORBIDDEN_IMPORT"),
    ("from . import x\nresult = 1", "FORBIDDEN_IMPORT"),
    ("result = open('x').read()", "FORBIDDEN_NAME"),
    ("result = eval('1')", "FORBIDDEN_NAME"),
    ("result = __import__('os')", "FORBIDDEN_NAME"),
    ("result = df.__class__", "FORBIDDEN_ATTRIBUTE"),
    ("result = pd.read_csv('x.csv')", "FORBIDDEN_ATTRIBUTE"),
    ("df.to_csv('x.csv')\nresult = 1", "FORBIDDEN_ATTRIBUTE"),
    ("result = df.query('col_2 > 1')", "FORBIDDEN_ATTRIBUTE"),
    ("result = '{0.__class__}'.format(df)", "FORBIDDEN_ATTRIBUTE"),
    ("result = df.style", "FORBIDDEN_ATTRIBUTE"),
    ("def f():\n    pass\nresult = 1", "FORBIDDEN_SYNTAX_FUNCTIONDEF"),
    ("class A: pass\nresult = 1", "FORBIDDEN_SYNTAX_CLASSDEF"),
    ("while True: pass\nresult = 1", "FORBIDDEN_SYNTAX_WHILE"),
    ("try:\n    pass\nexcept Exception:\n    pass\nresult = 1", "FORBIDDEN_SYNTAX_TRY"),
    ("x = 1", "NO_RESULT"),
    ("", "EMPTY_CODE"),
    ("result = (", "SYNTAX_ERROR"),
    ("result = 1\n" + "# x" * 4000, "CODE_TOO_LONG"),
])
def test_dangerous_code_is_refused_before_anything_runs(src, code):
    assert code in _codes(src)
    out = run_code(src, _df())
    assert out["ok"] is False


def test_no_network_no_secret_env_and_errors_carry_no_values(monkeypatch):
    monkeypatch.setenv("GOVSHIELD_LLM_API_KEY", "gsk_secret_value_that_must_not_reach_the_child")
    out = run_code("result = df['col_2'].astype(int) / 0 + int('abc')", _df())
    assert out["ok"] is False and out["code"].startswith("RUNTIME_") and "abc" not in str(out)
    out = run_code("result = df['no_such_column']", _df())
    assert out["ok"] is False and "no_such_column" not in str(out) and out["line"] == 1


def test_sandbox_escape_attempts_fail_at_runtime_or_check():
    for src in ["result = [c for c in ().__class__.__mro__]",
                "import re\nresult = re.sys.modules",
                "import collections\nresult = collections.os",
                "import datetime\nresult = datetime.sys"]:
        assert run_code(src, _df())["ok"] is False


def test_time_limit_and_output_cap():
    assert run_code("result = sum(1 for _ in range(10**12))", _df(), timeout=2)["code"] == "TIMEOUT"
    big = pd.DataFrame({"col_1": range(5000), "col_2": range(5000)})
    out = run_code("result = df", big)
    assert out["ok"] and len(out["rows"]) == 1000 and out["truncated"] is True


def test_original_table_is_not_changed_by_the_code():
    d = _df()
    run_code("df['col_2'] = 0\nresult = df", d)
    assert d["col_2"].tolist() == [10, 20, 30, 40, 50]


def test_arabic_values_survive_the_round_trip():
    d = pd.DataFrame({"col_1": ["القاهرة", "الجيزة"], "col_2": [1.0, 2.0]})
    out = run_code("result = df[df['col_2'] > 1]", d)
    assert out["ok"] and out["rows"] == [["الجيزة", "2.0"]]


def test_chart_and_panels_come_back_as_small_tables():
    out = run_code("result = df.groupby('col_1')['col_2'].sum().reset_index()\nchart = 'pie'", _df())
    assert out["ok"] and out["charts"][0]["chart"] == "pie" and out["charts"][0]["rows"] == [["A", "30"], ["B", "120"]]
    src = ("panels = [{'title': 'total', 'chart': 'kpi', 'data': pd.DataFrame({'v': [df['col_2'].sum()]})},\n"
           "          {'title': 'by group', 'chart': 'bar', 'data': df.groupby('col_1')['col_2'].mean().reset_index()}]")
    out = run_code(src, _df())                       # no `result` at all: panels alone are an answer
    assert out["ok"] and out["rows"] == [] and [c["chart"] for c in out["charts"]] == ["kpi", "bar"]
    assert out["charts"][1]["title"] == "by group"


def test_bad_chart_kind_is_ignored_not_an_error():
    out = run_code("result = df\nchart = 'bubble'", _df())
    assert out["ok"] and out["charts"] == []


def test_panels_put_in_result_are_charts_not_a_text_column():
    src = ("g = df.groupby('col_1')['col_2'].mean().reset_index()\n"
           "result = [{'title': 'a', 'chart': 'bar', 'data': g}, {'title': 'b', 'chart': 'pie', 'data': g}]")
    out = run_code(src, _df())
    assert out["ok"] and out["columns"] == [] and out["rows"] == [] and len(out["charts"]) == 2


def test_list_of_records_becomes_real_columns():
    out = run_code("result = [{'a': 1, 'b': 2}, {'a': 3, 'b': 4}]", _df())
    assert out["ok"] and out["columns"] == ["a", "b"] and out["rows"] == [["1", "2"], ["3", "4"]]
