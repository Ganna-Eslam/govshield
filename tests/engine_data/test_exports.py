"""The files an answer can come as are built here from the computed result (no model code, no extra library)."""
import base64
import io
import zipfile
import xml.etree.ElementTree as ET

import pandas as pd

from govshield_data.code_runner import run_code
from govshield_data.exports import REQUESTABLE, build_files, svg_chart

COLS = ["المحافظة", "متوسط الراتب"]
ROWS = [["القاهرة", "7195.5"], ["الجيزة", "7208"], ["<b>x</b>", "3"]]
CHARTS = [{"chart": "bar", "title": "متوسط", "columns": COLS, "rows": ROWS},
          {"chart": "pie", "title": "p", "columns": COLS, "rows": ROWS},
          {"chart": "line", "title": "l", "columns": COLS, "rows": ROWS},
          {"chart": "kpi", "title": "k", "columns": ["v"], "rows": [["12345"]]}]


def _files(**kw):
    args = dict(title="تقرير", columns=COLS, rows=ROWS, charts=CHARTS, report="ملخص\nسطر")
    args.update(kw)
    return {f["format"]: base64.b64decode(f["b64"]) for f in build_files(args["title"], args["columns"], args["rows"],
                                                                         args["charts"], args["report"])}


def test_every_format_is_built():
    assert set(_files()) == {"csv", "xlsx", "json", "html", "docx", "md", "txt"}
    assert {"pdf", "png", "svg"} <= set(REQUESTABLE)


def test_csv_has_bom_and_arabic_and_xlsx_numbers_are_numbers():
    f = _files()
    assert f["csv"].startswith(b"\xef\xbb\xbf") and "القاهرة".encode() in f["csv"]
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(f["xlsx"]))
    assert wb.worksheets[0]["B2"].value == 7195.5 and wb.worksheets[0]["B3"].value == 7208
    assert wb.worksheets[0].sheet_view.rightToLeft is True


def test_docx_is_a_valid_package_with_the_text_and_table():
    z = zipfile.ZipFile(io.BytesIO(_files()["docx"]))
    assert {"[Content_Types].xml", "_rels/.rels", "word/document.xml"} <= set(z.namelist())
    xml = z.read("word/document.xml").decode("utf-8")
    ET.fromstring(xml)                                          # well-formed
    assert "تقرير" in xml and "القاهرة" in xml and "ملخص" in xml and "<w:tbl>" in xml and "<w:bidi/>" in xml


def test_html_escapes_values_and_has_no_script():
    h = _files()["html"].decode("utf-8")
    assert "<b>x</b>" not in h and "&lt;b&gt;x&lt;/b&gt;" in h
    assert "<script" not in h.lower() and h.count("<svg") == 4 and 'dir="rtl"' in h


def test_dashboard_only_answer_still_gets_a_csv_and_report_only_answer_works():
    f = build_files("t", [], [], CHARTS[:1], "")
    assert any(x["format"] == "csv" for x in f)
    g = build_files("t", [], [], [], "نص فقط")
    assert {x["format"] for x in g} >= {"docx", "html", "md", "txt"}


def test_bad_chart_data_does_not_break_anything():
    assert svg_chart({"chart": "bar", "rows": [["a", "x"]], "columns": ["a", "b"]}) == ""
    assert build_files("t", ["a"], [["1"]], [{"chart": "pie", "rows": [["a", "nan"]], "columns": ["a", "b"]}], "")


def test_runner_passes_output_title_and_report_through():
    df = pd.DataFrame({"col_1": ["A", "B"], "col_2": [1, 2]})
    out = run_code("result = df\noutput = 'XLSX'\ntitle = 'ت'\nreport = 'ملخص ' + str(df['col_2'].sum())", df)
    assert out["ok"] and out["output"] == "xlsx" and out["title"] == "ت" and out["report"] == "ملخص 3"
    only = run_code("report = 'text only'", df)                 # text alone is a valid answer
    assert only["ok"] and only["columns"] == [] and only["report"] == "text only"
