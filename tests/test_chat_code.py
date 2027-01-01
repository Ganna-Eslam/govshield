import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (os.path.join(BASE, "local-service"), BASE):
    if p not in sys.path:
        sys.path.insert(0, p)

import chat_code  # noqa: E402

CSV = ("name,salary,dept\nAhmed,5000,A\nSara,7000,A\nOmar,9000,B\n").encode("utf-8")


def tables():
    df = chat_code.load_table("t.csv", CSV)
    assert df is not None
    return [df]


def test_load_table_types_numbers():
    df = tables()[0]
    assert str(df["salary"].dtype).startswith("int")
    assert list(df.columns) == ["name", "salary", "dept"]


def test_not_a_table_is_none():
    assert chat_code.load_table("x.csv", b"\x00\x01\x02") is None


def test_extract_code_takes_first_block():
    text = "Here:\n```python\nresult = 1\n```\nand\n```python\nresult = 2\n```"
    assert chat_code.extract_code(text) == "result = 1"
    assert chat_code.extract_code("no code here") is None


def test_last_expression_and_print_become_result():
    r = chat_code.run("df.groupby('dept')['salary'].mean()", tables())
    assert r["ok"] and r["rows"] == [["A", "6000.0"], ["B", "9000.0"]]
    p = chat_code.run("print(df['salary'].sum())", tables())
    assert p["ok"] and p["rows"] == [["21000"]]


def test_imports_outside_the_list_are_refused():
    for src in ("import os\nresult = 1", "import requests\nresult = 1", "result = open('x').read()"):
        r = chat_code.run(src, tables())
        assert r["ok"] is False and r["code"].isupper()


def test_reading_files_is_refused():
    r = chat_code.run("df2 = pd.read_csv('a.csv')\nresult = df2", tables())
    assert r["ok"] is False


def test_extra_tables_are_df2():
    two = tables() + tables()
    r = chat_code.run("result = len(df2)", two)
    assert r["ok"] and r["rows"] == [["3"]]


def test_no_table_and_hint():
    assert chat_code.run("result = 1", [])["code"] == "NO_TABLE"
    assert "df2" in chat_code.hint_for(tables() + tables())
    assert "named df" in chat_code.hint_for(tables())


def test_tokens_in_code_become_real_values():
    vault = {"[[PERSON_AB12]]": "Mona Samir", "[[CITY_CD34]]": 'Ta"nta'}
    code = 'df.loc[df["name"] == "[[PERSON_AB12]]", "city"] = "[[CITY_CD34]]"\nresult = df'
    out = chat_code.restore_tokens(code, vault.get)
    assert "Mona Samir" in out and "[[PERSON_AB12]]" not in out
    compile(out, "x", "exec")                       # a quote inside the value cannot break the string
    assert chat_code.restore_tokens("x = '[[UNKNOWN_FF]]'", vault.get) == "x = '[[UNKNOWN_FF]]'"


def test_change_by_name_runs_on_the_real_table():
    t = tables()
    code = chat_code.restore_tokens(
        'df.loc[df["name"] == "[[PERSON_AB12]]", "dept"] = "Z"\nresult = df', {"[[PERSON_AB12]]": "Sara"}.get)
    r = chat_code.run(code, t)
    assert r["ok"] and ["Sara", "7000", "Z"] in r["rows"]


def test_token_written_as_a_regex_gets_a_regex_safe_value():
    vault = {"[[PERSON_58097FD5A955]]": "Mona (Samir) S."}
    code = 'mask = df["name"].str.contains(r"\\[\\[PERSON_58097FD5A955\\]\\]", regex=True)\nresult = df[mask]'
    out = chat_code.restore_tokens(code, vault.get)
    assert "PERSON_58097FD5A955" not in out
    import re as _re
    pat = _re.search(r"contains\((.*?), regex", out).group(1)
    assert _re.search(eval(pat), "Mona (Samir) S.")          # the pattern matches the real value literally


def test_regex_token_on_the_real_table():
    t = tables()
    code = ('mask = df["name"].str.contains(r"\\[\\[PERSON_AB12\\]\\]", regex=True, na=False)\n'
            'df.loc[mask, "dept"] = "Z"\nresult = df')
    r = chat_code.run(chat_code.restore_tokens(code, {"[[PERSON_AB12]]": "Sara"}.get), t)
    assert r["ok"] and ["Sara", "7000", "Z"] in r["rows"]


def test_a_change_is_kept_for_the_next_request_but_a_filter_is_not():
    t = tables()
    r = chat_code.run('df.loc[df["name"] == "Sara", "dept"] = "Z"\nresult = df', t)
    new = r["_new_df"]
    assert str(new["salary"].dtype).startswith("int") and new.loc[1, "dept"] == "Z"
    f = chat_code.run('result = df[df["salary"] > 5000]', t)
    assert f["ok"] and "_new_df" not in f
    s = chat_code.run('result = df.groupby("dept")["salary"].sum()', t)
    assert "_new_df" not in s


def test_newest_table_is_df_and_same_name_replaces():
    entry = {}
    a, b, c = tables()[0], tables()[0], tables()[0]
    chat_code.remember(entry, a, "x.csv")
    chat_code.remember(entry, b, "y.csv")
    chat_code.remember(entry, c, "x.csv")
    assert entry["tables"][0] is c and len(entry["tables"]) == 2
    assert entry["table_names"] == ["x.csv", "y.csv"]


def test_small_helper_functions_are_allowed():
    code = ("names = {'منى': 'Mona', 'سمير': 'Samir'}\n"
            "def tr(s):\n    return ' '.join(names.get(w, w) for w in str(s).split())\n"
            "df['name'] = df['name'].apply(tr)\nresult = df")
    r = chat_code.run(code, tables())
    assert r["ok"], r


def test_functions_stay_tightly_limited():
    for src in ("def __hidden(x):\n    return x\nresult = 1",
                "def f(__builtins__):\n    return 1\nresult = 1",
                "async def f():\n    return 1\nresult = 1"):
        r = chat_code.run(src, tables())
        assert r["ok"] is False, src


def test_endless_recursion_is_stopped():
    r = chat_code.run("def f(x):\n    return f(x)\nresult = f(1)", tables())
    assert r["ok"] is False


def test_every_sheet_of_a_workbook_is_a_table():
    import io
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.append(["a", "b"]); wb.active.append([1, 2])
    s2 = wb.create_sheet("second"); s2.append(["c"]); s2.append([5]); s2.append([6])
    buf = io.BytesIO(); wb.save(buf)
    frames = chat_code.load_tables("book.xlsx", buf.getvalue())
    assert [f.shape for f in frames] == [(1, 2), (2, 1)]
    entry = {}
    chat_code.remember_many(entry, frames, "book.xlsx")
    chat_code.remember_many(entry, frames, "book.xlsx")          # the same file again replaces, it does not pile up
    assert len(entry["tables"]) == 2
    r = chat_code.run("result = pd.DataFrame({'n': [len(df), len(df2)]})", entry["tables"])
    assert r["ok"] and r["rows"] == [["1"], ["2"]]
