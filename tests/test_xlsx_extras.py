"""XLSX places beyond cells: data validation, conditional formatting, tables, charts, pictures,
pivot tables. Before xlsx_extras a workbook with any of them was refused as a leak."""
import io
import os
import re
import sys
import zipfile
from types import SimpleNamespace

import pytest

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "privacy-engine", "files"))

from openpyxl import Workbook, load_workbook                       # noqa: E402
from openpyxl.chart import BarChart, Reference                      # noqa: E402
from openpyxl.drawing.image import Image as XLImage                 # noqa: E402
from openpyxl.formatting.rule import FormulaRule, Rule              # noqa: E402
from openpyxl.styles.differential import DifferentialStyle          # noqa: E402
from openpyxl.worksheet.datavalidation import DataValidation        # noqa: E402
from openpyxl.worksheet.table import Table                          # noqa: E402
from PIL import Image                                               # noqa: E402

import xlsx_extras                                                  # noqa: E402
from file_masker import mask_file, unmask_file                      # noqa: E402

NAME = "أحمد محمد"
NID = "29801011234567"
EMAIL = "ahmed.mohamed@example.com"


def build(path, sheet="Data"):
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    ws.append(["الاسم", "الرقم القومي", "المرتب"])
    ws.append([NAME, NID, 5000])
    ws.append(["منى سيد", "29512345678901", 7000])
    ws["E1"] = f"=SUM(Clients_{NID}[المرتب])"

    dv = DataValidation(type="list", formula1=f'"{NAME},منى سيد"', prompt=f"اختار {NAME}",
                        promptTitle="Client", error=f"Call {EMAIL}", errorTitle="Error")
    ws.add_data_validation(dv)
    dv.add("A5")

    ws.conditional_formatting.add("B2:B3", FormulaRule(formula=[f'$B2="{NID}"']))
    rule = Rule(type="containsText", operator="containsText", text=NAME, dxf=DifferentialStyle())
    rule.formula = [f'NOT(ISERROR(SEARCH("{NAME}",A2)))']
    ws.conditional_formatting.add("A2:A3", rule)

    ws.add_table(Table(displayName=f"Clients_{NID}", ref="A1:C3"))

    chart = BarChart()
    chart.title = f"مرتب {NAME}"
    chart.add_data(Reference(ws, min_col=3, min_row=1, max_row=3), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=3))
    chart.x_axis.title = f"Clients of {EMAIL}"
    ws.add_chart(chart, "G2")

    png = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(png, "PNG")
    png.seek(0)
    ws.add_image(XLImage(png), "G20")
    wb.save(path)


def add_chart_cache(path):
    """Excel stores a copy of the category cells inside the chart: add one like Excel does."""
    src = zipfile.ZipFile(path)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for i in src.infolist():
            data = src.read(i)
            if i.filename == "xl/charts/chart1.xml":
                cache = (f'<strCache><ptCount val="2"/><pt idx="0"><v>{NAME}</v></pt>'
                         '<pt idx="1"><v>منى سيد</v></pt></strCache>').encode()
                data, n = re.subn(rb"<cat><numRef>(<f>[^<]+</f>)</numRef></cat>",
                                  rb"<cat><strRef>\1" + cache + rb"</strRef></cat>", data)
                assert n == 1
            z.writestr(i, data)
    with open(path, "wb") as f:
        f.write(out.getvalue())


def everything(path):
    """Every XML part, with entities decoded: openpyxl writes Arabic as &#1575;..."""
    import html
    with zipfile.ZipFile(path) as z:
        parts = [z.read(n).decode("utf-8", "ignore") for n in z.namelist() if not n.endswith(".png")]
    return "\n".join(p + "\n" + html.unescape(p) for p in parts)


def test_everything_sees_arabic_written_as_entities(tmp_path):
    src = tmp_path / "in.xlsx"
    build(src)
    assert NAME in everything(src)          # without unescape this would pass for the wrong reason


@pytest.fixture
def masked(tmp_path):
    src, dst = tmp_path / "in.xlsx", tmp_path / "out.xlsx"
    build(src)
    add_chart_cache(src)
    r = mask_file(str(src), str(dst))
    return src, dst, r


def test_whole_workbook_masked_and_verified(masked):
    _, dst, r = masked
    text = everything(dst)
    for v in (NAME, NID, EMAIL):
        assert v not in text
    stats = {k[0]: v for k, v in r["stats"].items() if len(k) == 1}
    assert stats["data_validations_masked"] == 1
    assert stats["conditional_rules_masked"] == 2
    assert stats["table_names_replaced"] == 1
    assert stats["chart_texts_masked"] >= 2
    assert stats["chart_caches_dropped"] >= 1
    assert stats["pictures_blanked"] == 1


def test_data_validation(masked):
    _, dst, _ = masked
    dv = load_workbook(dst)["Data"].data_validations.dataValidation[0]
    items = dv.formula1.strip('"').split(",")
    assert items[0].startswith("[[PERSON_") and items[1].startswith("[[PERSON_")
    assert "[[PERSON_" in dv.prompt and "[[EMAIL_" in dv.error


def test_conditional_formatting(masked):
    _, dst, _ = masked
    rules = [r for cf in load_workbook(dst)["Data"].conditional_formatting for r in cf.rules]
    joined = " ".join(f for r in rules for f in (r.formula or [])) + " ".join(r.text or "" for r in rules)
    assert "[[NID_" in joined and "[[PERSON_" in joined


def test_table_renamed_and_formula_follows(masked):
    _, dst, _ = masked
    ws = load_workbook(dst)["Data"]
    assert list(ws.tables.keys()) == ["Table_1"]
    assert ws["E1"].value == "=SUM(Table_1[المرتب])"


def test_chart_cache_dropped_and_titles_masked(masked):
    _, dst, _ = masked
    with zipfile.ZipFile(dst) as z:
        chart = z.read("xl/charts/chart1.xml").decode()
    assert "strCache" not in chart and "[[PERSON_" in chart and "[[EMAIL_" in chart


def test_picture_blanked_same_size(masked):
    _, dst, _ = masked
    with zipfile.ZipFile(dst) as z:
        media = [n for n in z.namelist() if n.startswith("xl/media/")]
        with Image.open(io.BytesIO(z.read(media[0]))) as im:
            assert im.size == (40, 30) and im.convert("RGB").getpixel((3, 3)) == (255, 255, 255)


def test_round_trip_restores_texts(masked, tmp_path):
    _, dst, r = masked
    back = tmp_path / "back.xlsx"
    unmask_file(str(dst), str(back), map_file=r["map_file"], key_file=r["key_file"])
    ws = load_workbook(back)["Data"]
    dv = ws.data_validations.dataValidation[0]
    assert dv.formula1 == f'"{NAME},منى سيد"' and dv.prompt == f"اختار {NAME}" and dv.error == f"Call {EMAIL}"
    rules = [r for cf in ws.conditional_formatting for r in cf.rules]
    assert any(f'"{NID}"' in f for r in rules for f in (r.formula or []))
    assert ws["A2"].value == NAME


def test_chart_follows_renamed_sheet(tmp_path):
    src, dst = tmp_path / "in.xlsx", tmp_path / "out.xlsx"
    build(src, sheet=NAME)                     # the sheet name itself is a person's name
    mask_file(str(src), str(dst))
    wb = load_workbook(dst)
    assert wb.sheetnames == ["Sheet_1"]
    with zipfile.ZipFile(dst) as z:
        chart = z.read("xl/charts/chart1.xml").decode()
    assert "Sheet_1" in chart and NAME not in chart


def test_pivot_tables_removed_only_when_masking():
    ws = SimpleNamespace(_pivots=[object(), object()])
    stats = __import__("collections").Counter()
    xlsx_extras._pivots(ws, stats)
    assert ws._pivots == [] and stats[("pivot_tables_removed",)] == 2


def test_plain_workbook_untouched(tmp_path):
    src, dst = tmp_path / "in.xlsx", tmp_path / "out.xlsx"
    wb = Workbook()
    wb.active.append(["القسم", "العدد"])
    wb.active.append(["المبيعات", 4])
    wb.save(src)
    r = mask_file(str(src), str(dst))
    assert not [k for k in r["stats"] if len(k) == 1]
