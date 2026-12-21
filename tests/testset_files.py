"""File Test Set (Omnia, Person 2): 25 realistic synthetic files across CSV, XLSX, DOCX and the guards.

Every value here is invented. Each case says which path runs it and what must happen:
  expect="masked"  -> the file comes out and none of `secrets` is anywhere in it
  expect="blocked" -> nothing comes out and the error is one of `errors`

Run the report:  python tests/testset_files.py
Run the checks:  pytest tests/test_testset_files.py
Rule from the plan: when a case fails, fix the detector in a general way, never for this one case.
"""
from __future__ import annotations

import csv
import html
import io
import os
import re
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field

os.environ.setdefault("GOVSHIELD_NER_MODEL", "none")
os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")
os.environ.setdefault("GOVSHIELD_GLINER_MODEL", "none")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "privacy-engine", "files")):
    if p not in sys.path:
        sys.path.insert(0, p)

NID1, NID2 = "29805121401234", "30102150102345"
MOB1, MOB2 = "01012345678", "01198765432"
MAIL = "mona.sayed@example.com"


@dataclass
class Case:
    id: str
    kind: str                  # csv | xlsx | docx | guard
    path: str                  # mask_file | docx | table_load | validator
    expect: str                # masked | blocked
    build: object = field(repr=False)
    secrets: tuple = ()
    errors: tuple = ()
    note: str = ""


# ------------------------------------------------------------------ builders

def _csv(rows, enc="utf-8-sig", sep=","):
    buf = io.StringIO()
    csv.writer(buf, delimiter=sep).writerows(rows)
    return buf.getvalue().encode(enc)


def _xlsx(fill):
    from openpyxl import Workbook
    wb = Workbook()
    fill(wb)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _docx(fill):
    import docx
    d = docx.Document()
    fill(d)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _png(w=30, h=20):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (w, h), "navy").save(b, "PNG")
    b.seek(0)
    return b


def _add_part(raw, name, content):
    src = zipfile.ZipFile(io.BytesIO(raw))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for i in src.infolist():
            z.writestr(i, src.read(i))
        z.writestr(name, content)
    return out.getvalue()


# CSV --------------------------------------------------------------
def csv_hr_sheet():
    return "employees.csv", _csv([["الاسم", "الرقم القومي", "الموبايل", "القسم"],
                                  ["منى سيد إبراهيم", NID1, MOB1, "الموارد البشرية"],
                                  ["كريم عادل فتحي", NID2, MOB2, "المحاسبة"]])


def csv_windows_arabic():
    return "complaints.csv", _csv([["رقم الشكوى", "المواطن", "التليفون"], ["1023", "محمود حسن علي", MOB1]],
                                  enc="cp1256")


def csv_semicolon_english():
    return "contacts.csv", _csv([["Name", "Email", "Mobile"], ["Mona Sayed", MAIL, MOB2]], sep=";")


def csv_arabic_digits():
    return "ids.csv", _csv([["الاسم", "الرقم القومي"], ["سارة محمود", "٢٩٨٠٥١٢١٤٠١٢٣٤"]])


def csv_free_text_notes():
    return "notes.csv", _csv([["رقم الطلب", "ملاحظات"],
                              ["77", f"العميلة طلبت نتواصل معاها على {MAIL} أو {MOB1} بعد الضهر"]])


def csv_password_column():
    return "accounts.csv", _csv([["المستخدم", "كلمة المرور"], ["mona.s", "Spring#2024x"]])


def csv_unknown_header():
    return "export.csv", _csv([["col_a", "col_b"], ["x", NID1], ["y", NID2]])


# XLSX -------------------------------------------------------------
def xlsx_basic():
    def f(wb):
        ws = wb.active
        ws.append(["الاسم", "الرقم القومي", "الموبايل", "المرتب"])
        ws.append(["هبة عادل", NID1, MOB1, 9000])
    return "staff.xlsx", _xlsx(f)


def xlsx_sheet_named_after_person():
    def f(wb):
        wb.active.title = "منى سيد"
        wb.active.append(["البند", "القيمة"])
        wb.active.append(["إجازة", "3"])
    return "leave.xlsx", _xlsx(f)


def xlsx_comment_and_link():
    from openpyxl.comments import Comment

    def f(wb):
        ws = wb.active
        ws.append(["الملف", "رابط"])
        ws.append(["طلب 5", "افتح"])
        ws["A2"].comment = Comment(f"اتصلي بصاحب الطلب {MOB2}", "HR")
        ws["B2"].hyperlink = f"mailto:{MAIL}"
    return "requests.xlsx", _xlsx(f)


def xlsx_validation_list():
    from openpyxl.worksheet.datavalidation import DataValidation

    def f(wb):
        ws = wb.active
        ws.append(["المسؤول"])
        dv = DataValidation(type="list", formula1='"منى سيد,كريم عادل"', prompt="اختاري المسؤول")
        ws.add_data_validation(dv)
        dv.add("A2")
    return "assign.xlsx", _xlsx(f)


def xlsx_conditional_rule():
    from openpyxl.formatting.rule import FormulaRule

    def f(wb):
        ws = wb.active
        ws.append(["الرقم القومي"])
        ws.append([NID2])
        ws.conditional_formatting.add("A2:A9", FormulaRule(formula=[f'$A2="{NID2}"']))
    return "flags.xlsx", _xlsx(f)


def xlsx_table_named_with_id():
    from openpyxl.worksheet.table import Table

    def f(wb):
        ws = wb.active
        ws.append(["البند", "المبلغ"])
        ws.append(["إيجار", 3000])
        ws.add_table(Table(displayName=f"Client_{NID1}", ref="A1:B2"))
    return "client.xlsx", _xlsx(f)


def xlsx_chart_and_picture():
    from openpyxl.chart import BarChart, Reference
    from openpyxl.drawing.image import Image as XLImage

    def f(wb):
        ws = wb.active
        ws.append(["الموظف", "الساعات"])
        ws.append(["منى سيد", 40])
        ws.append(["كريم عادل", 35])
        ch = BarChart()
        ch.title = "ساعات منى سيد"
        ch.add_data(Reference(ws, min_col=2, min_row=1, max_row=3), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=2, max_row=3))
        ws.add_chart(ch, "D2")
        ws.add_image(XLImage(_png()), "D20")
    return "hours.xlsx", _xlsx(f)


# DOCX -------------------------------------------------------------
def docx_letter():
    def f(d):
        d.add_paragraph("السيد مدير الإدارة،")
        d.add_paragraph(f"نفيدكم بأن المواطنة منى سيد إبراهيم، رقم قومي {NID1}، تقدمت بطلب نقل.")
        d.add_paragraph(f"للتواصل: {MOB1} أو {MAIL}")
    return "letter.docx", _docx(f)


def docx_table_and_header():
    def f(d):
        d.sections[0].header.paragraphs[0].text = f"سري - ملف {NID2}"
        t = d.add_table(rows=2, cols=2)
        t.cell(0, 0).text, t.cell(0, 1).text = "الاسم", "الموبايل"
        t.cell(1, 0).text, t.cell(1, 1).text = "كريم عادل", MOB2
    return "form.docx", _docx(f)


def docx_split_runs():
    def f(d):
        p = d.add_paragraph("الرقم: ")
        for part in ("2980", "5121", "401234"):
            p.add_run(part).italic = True
    return "split.docx", _docx(f)


def docx_comment():
    def f(d):
        p = d.add_paragraph("فقرة محتاجة مراجعة")
        d.add_comment(p.runs, text=f"كلمي صاحبة الطلب على {MOB2}", author="Hend Reviewer", initials="HR")
    return "review.docx", _docx(f)


def docx_tracked_deletion():
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    def f(d):
        p = d.add_paragraph("الرقم الحالي اتشال")
        dele = OxmlElement("w:del")
        dele.set(qn("w:id"), "1")
        dele.set(qn("w:author"), "Old Editor")
        r = OxmlElement("w:r")
        dt = OxmlElement("w:delText")
        dt.text = f" {NID2}"
        r.append(dt)
        dele.append(r)
        p._p.append(dele)
    return "tracked.docx", _docx(f)


def docx_private_key():
    def f(d):
        d.add_paragraph("-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\n-----END OPENSSH PRIVATE KEY-----")
    return "keys.docx", _docx(f)


def docx_macro():
    name, raw = docx_letter()
    return "macro.docx", _add_part(raw, "word/vbaProject.bin", "x")


# guards -----------------------------------------------------------
def guard_renamed_exe():
    return "invoice.csv", b"MZ\x90\x00" + b"\x00" * 64


def guard_encrypted_office():
    return "salaries.xlsx", b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1" + b"\0" * 600


def guard_zip_bomb():
    big = b"0" * (110 * 1024 * 1024)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", "<x/>")
        z.writestr("xl/worksheets/sheet1.xml", big)
    return "bomb.xlsx", out.getvalue()


def table_duplicate_headers():
    return "dup.csv", _csv([["المرتب", "المرتب"], ["1", "2"]])


CASES = [
    Case("csv-hr-sheet", "csv", "mask_file", "masked", csv_hr_sheet, (NID1, NID2, MOB1, MOB2, "منى سيد إبراهيم")),
    Case("csv-windows-1256", "csv", "mask_file", "masked", csv_windows_arabic, (MOB1,)),
    Case("csv-semicolon-english", "csv", "mask_file", "masked", csv_semicolon_english, (MAIL, MOB2)),
    Case("csv-arabic-digits", "csv", "mask_file", "masked", csv_arabic_digits, ("٢٩٨٠٥١٢١٤٠١٢٣٤",)),
    Case("csv-free-text-notes", "csv", "mask_file", "masked", csv_free_text_notes, (MAIL, MOB1)),
    Case("csv-password-column", "csv", "mask_file", "blocked", csv_password_column,
         errors=("SecretBlocked",), note="default policy refuses a secret"),
    Case("csv-unknown-header", "csv", "mask_file", "masked", csv_unknown_header, (NID1, NID2),
         note="no recognised header: values found from the text"),
    Case("xlsx-basic", "xlsx", "mask_file", "masked", xlsx_basic, (NID1, MOB1, "هبة عادل")),
    Case("xlsx-sheet-name", "xlsx", "mask_file", "masked", xlsx_sheet_named_after_person, ("منى سيد",)),
    Case("xlsx-comment-link", "xlsx", "mask_file", "masked", xlsx_comment_and_link, (MOB2, MAIL)),
    Case("xlsx-validation-list", "xlsx", "mask_file", "masked", xlsx_validation_list, ("منى سيد", "كريم عادل")),
    Case("xlsx-conditional-rule", "xlsx", "mask_file", "masked", xlsx_conditional_rule, (NID2,)),
    Case("xlsx-table-name", "xlsx", "mask_file", "masked", xlsx_table_named_with_id, (NID1,)),
    Case("xlsx-chart-picture", "xlsx", "mask_file", "masked", xlsx_chart_and_picture, ("منى سيد", "كريم عادل")),
    Case("docx-letter", "docx", "docx", "masked", docx_letter, (NID1, MOB1, MAIL)),
    Case("docx-table-header", "docx", "docx", "masked", docx_table_and_header, (NID2, MOB2)),
    Case("docx-split-runs", "docx", "docx", "masked", docx_split_runs, (NID1,)),
    Case("docx-comment", "docx", "docx", "masked", docx_comment, (MOB2, "Hend Reviewer")),
    Case("docx-tracked-deletion", "docx", "docx", "masked", docx_tracked_deletion, (NID2, "Old Editor")),
    Case("docx-private-key", "docx", "docx", "blocked", docx_private_key, errors=("DocxBlocked",)),
    Case("docx-macro", "docx", "docx", "blocked", docx_macro, errors=("DocxBlocked",)),
    Case("guard-renamed-exe", "guard", "validator", "blocked", guard_renamed_exe, errors=("FileValidationError",)),
    Case("guard-encrypted-office", "guard", "validator", "blocked", guard_encrypted_office,
         errors=("PasswordProtectedFileError",)),
    Case("guard-zip-bomb", "guard", "validator", "blocked", guard_zip_bomb, errors=("BombDetectedError",)),
    Case("table-duplicate-headers", "guard", "table_load", "blocked", table_duplicate_headers,
         errors=("TableLoadError",)),
]


# ------------------------------------------------------------------ runner

def _views(xml: str) -> str:
    """Raw XML, entities decoded (openpyxl writes Arabic as &#1575;...), and tags removed
    (Word can split one value over several runs)."""
    decoded = html.unescape(xml)
    return "\n".join((xml, decoded, re.sub(r"<[^>]+>", "", decoded)))


def _all_text(data: bytes) -> str:
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return "\n".join(_views(z.read(n).decode("utf-8", "ignore")) for n in z.namelist())
    for enc in ("utf-8-sig", "cp1256"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "ignore")


def run_case(case: Case) -> dict:
    """-> {"outcome": "masked"|"blocked", "error": name or "", "leaked": [secrets still present]}"""
    name, raw = case.build()
    try:
        if case.path == "validator":
            from guards.file_validator import validate_file_before_read
            validate_file_before_read(name, raw)
            out = raw
        elif case.path == "table_load":
            from govshield_data.table_load import table_load_bytes
            table_load_bytes(name, raw)
            out = raw
        elif case.path == "docx":
            from docx_masker import protect_docx_bytes     # also puts privacy-engine on sys.path
            out = protect_docx_bytes(raw).data
        else:
            from file_masker import mask_file
            with tempfile.TemporaryDirectory() as tmp:
                src, dst = os.path.join(tmp, name), os.path.join(tmp, "masked_" + name)
                with open(src, "wb") as f:
                    f.write(raw)
                mask_file(src, dst)
                with open(dst, "rb") as f:
                    out = f.read()
    except Exception as exc:
        return {"outcome": "blocked", "error": type(exc).__name__, "leaked": []}
    text = _all_text(out)
    return {"outcome": "masked", "error": "", "leaked": [s for s in case.secrets if s in text]}


def passed(case: Case, r: dict) -> bool:
    if case.expect == "blocked":
        return r["outcome"] == "blocked" and r["error"] in case.errors
    return r["outcome"] == "masked" and not r["leaked"]


if __name__ == "__main__":
    from docx_masker import protect_docx_bytes  # noqa: F401  (puts privacy-engine on sys.path)
    ok = 0
    print("| # | Case | Path | Expected | Got | Result |")
    print("| --- | --- | --- | --- | --- | --- |")
    for i, c in enumerate(CASES, 1):
        r = run_case(c)
        good = passed(c, r)
        ok += good
        got = r["outcome"] + (f" ({r['error']})" if r["error"] else "") + \
            (f" LEAKED {len(r['leaked'])}" if r["leaked"] else "")
        print(f"| {i} | {c.id} | {c.path} | {c.expect} | {got} | {'✅' if good else '❌'} |")
    print(f"\n{ok}/{len(CASES)} passed")
