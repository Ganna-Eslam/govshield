"""table_load: every format gets a good file, a broken file and a file over the limit."""
import io
from dataclasses import replace

import pandas as pd
import pytest
from openpyxl import Workbook

from conftest import EXAMPLES
from core.exceptions import FileSizeLimitError, FileValidationError, PasswordProtectedFileError
from govshield_data import TableSchema, execute_plan, parse_and_validate
from govshield_data import table_load as tl
from govshield_data.table_load import TableLoadError, table_load, table_load_bytes

CSV_AR = "الاسم,القسم,الراتب,التليفون\nموظف 1,المبيعات,9000,01012345678\nموظف 2,المحاسبة,,01198765432\n"


def xlsx_bytes(sheets: dict[str, list[list]]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def same_as_engine_reader(df, raw: bytes):
    ref = pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False)
    pd.testing.assert_frame_equal(df, ref, check_dtype=False)


# ------------------------------------------------------------------ CSV: good files

@pytest.mark.parametrize("enc", ["utf-8", "utf-8-sig", "cp1256"])
def test_csv_arabic_encodings(enc):
    t = table_load_bytes("t.csv", CSV_AR.encode(enc))
    assert t.encoding == enc
    assert list(t.df.columns) == ["الاسم", "القسم", "الراتب", "التليفون"]
    assert t.df.loc[0, "التليفون"] == "01012345678"          # leading zero kept: value stays text
    assert t.df.loc[1, "الراتب"] == ""                        # empty cell is "", never NaN
    assert (t.n_rows, t.n_cols) == (2, 4)


def test_csv_same_shape_as_engine_reader():
    raw = (EXAMPLES / "employees_ar.csv").read_bytes()
    t = table_load(str(EXAMPLES / "employees_ar.csv"))
    same_as_engine_reader(t.df, raw)


@pytest.mark.parametrize("sep", [";", "\t", "|"])
def test_csv_other_delimiters(sep):
    t = table_load_bytes("t.csv", f"a{sep}b\n1{sep}2\n3{sep}4\n".encode())
    assert t.delimiter == sep and list(t.df.columns) == ["a", "b"]


def test_csv_quoted_comma_in_number():
    t = table_load_bytes("t.csv", 'name,salary\nx,"12,500.50"\ny,9000\n'.encode())
    assert t.df.loc[0, "salary"] == "12,500.50"


def test_txt_tab_separated():
    t = table_load_bytes("t.txt", "a\tb\n1\t2\n".encode())
    assert t.file_type == "txt" and t.delimiter == "\t"


def test_blank_rows_and_empty_trailing_column_removed():
    t = table_load_bytes("t.csv", "a,b,\n1,2,\n,,\n3,4,\n".encode())
    assert list(t.df.columns) == ["a", "b"] and t.n_rows == 2
    assert t.warnings


# ------------------------------------------------------------------ CSV: broken files

@pytest.mark.parametrize("raw, why", [
    ("a,a\n1,2\n", "same header"),
    ("a,\n1,2\n", "no header"),
    ("a,b\n", "no rows"),
    ("   \n\n", "no data"),
])
def test_csv_refused(raw, why):
    with pytest.raises(TableLoadError, match=why):
        table_load_bytes("t.csv", raw.encode())


def test_txt_without_separator_refused():
    with pytest.raises(TableLoadError, match="not a table"):
        table_load_bytes("t.txt", "just a sentence\nand another\n".encode())


def test_renamed_binary_refused():
    with pytest.raises(FileValidationError):
        table_load_bytes("t.csv", b"%PDF-1.7 not a csv")


def test_xlsx_renamed_to_csv_refused():
    with pytest.raises(FileValidationError):
        table_load_bytes("t.csv", xlsx_bytes({"S": [["a"], [1]]}))


def test_unsupported_extension_refused():
    with pytest.raises(FileValidationError):
        table_load_bytes("t.docx", b"PK\x03\x04")


# ------------------------------------------------------------------ CSV: over the limit

def test_csv_too_many_rows_refused_not_truncated(monkeypatch):
    monkeypatch.setattr(tl, "POLICY", replace(tl.POLICY, max_csv_rows=5))
    raw = ("a\n" + "".join(f"{i}\n" for i in range(6))).encode()
    with pytest.raises(TableLoadError, match="6 rows, the limit is 5"):
        table_load_bytes("t.csv", raw)
    assert table_load_bytes("t.csv", raw[: raw.rindex(b"5\n")]).n_rows == 5


def test_csv_too_big_refused():
    big = b"a\n" + b"1\n" * (26 * 1024 * 1024 // 2)
    with pytest.raises(FileSizeLimitError):
        table_load_bytes("t.csv", big)


# ------------------------------------------------------------------ XLSX

def test_xlsx_values_kept_as_text():
    import datetime as dt
    raw = xlsx_bytes({"رواتب_سرية": [
        ["الاسم", "الراتب", "التاريخ", "التليفون", "نشط"],
        ["موظف 1", 9000, dt.datetime(2024, 1, 15), "01012345678", True],
        ["موظف 2", 12500.5, None, "01198765432", False],
    ]})
    t = table_load_bytes("t.xlsx", raw)
    assert t.sheet == "Sheet_1"                       # the real sheet name is never exposed
    assert t.df.loc[0].tolist() == ["موظف 1", "9000", "2024-01-15", "01012345678", "TRUE"]
    assert t.df.loc[1, "الراتب"] == "12500.5" and t.df.loc[1, "التاريخ"] == ""
    assert all(isinstance(v, str) for v in t.df.to_numpy().ravel())


def test_xlsx_pick_second_sheet():
    raw = xlsx_bytes({"one": [["a"], [1]], "two": [["b"], [2], [3]]})
    t = table_load_bytes("t.xlsx", raw, sheet_index=1)
    assert t.sheet == "Sheet_2" and t.sheet_count == 2 and list(t.df.columns) == ["b"]
    with pytest.raises(TableLoadError, match="does not exist"):
        table_load_bytes("t.xlsx", raw, sheet_index=5)


def test_xlsx_duplicate_header_refused():
    with pytest.raises(TableLoadError, match="same header"):
        table_load_bytes("t.xlsx", xlsx_bytes({"S": [["a", "a"], [1, 2]]}))


def test_xlsx_too_many_rows_refused(monkeypatch):
    monkeypatch.setattr(tl, "POLICY", replace(tl.POLICY, max_xlsx_rows_per_sheet=3))
    with pytest.raises(TableLoadError, match="limit is 3"):
        table_load_bytes("t.xlsx", xlsx_bytes({"S": [["a"]] + [[i] for i in range(10)]}))


def test_xlsx_too_many_sheets_refused(monkeypatch):
    monkeypatch.setattr(tl, "POLICY", replace(tl.POLICY, max_xlsx_sheets=2))
    with pytest.raises(TableLoadError, match="3 sheets"):
        table_load_bytes("t.xlsx", xlsx_bytes({f"s{i}": [["a"], [1]] for i in range(3)}))


def test_xlsx_password_protected_refused():
    with pytest.raises(PasswordProtectedFileError):
        table_load_bytes("t.xlsx", b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1" + b"\0" * 600)


def test_xlsx_corrupt_refused():
    with pytest.raises((FileValidationError, TableLoadError)):
        table_load_bytes("t.xlsx", b"PK\x03\x04" + b"garbage" * 50)


# ------------------------------------------------------------------ privacy

def test_errors_and_repr_hold_no_values():
    secret = "29801011234567"
    t = table_load_bytes("t.csv", f"nid\n{secret}\n".encode())
    assert secret not in repr(t)
    with pytest.raises(TableLoadError) as e:
        table_load_bytes("t.csv", f"{secret},{secret}\n1,2\n".encode())
    assert secret not in str(e.value)


# ------------------------------------------------------------------ contract with the engine

def test_output_runs_through_execute_plan():
    t = table_load(str(EXAMPLES / "employees_ar.csv"))
    schema = TableSchema.from_columns([
        ("الاسم", "text"), ("القسم", "category"), ("المدينة", "category"), ("الراتب", "currency"),
        ("تاريخ التعيين", "date"), ("نسبة الأداء", "percent"), ("الرقم القومي", "id")])
    raw = {"version": 1, "metrics": [{"op": "count", "as": "n"}]}
    plan = parse_and_validate(raw, schema, n_rows=len(t.df))
    assert execute_plan(plan, schema, t.df).rows == [(8,)]
