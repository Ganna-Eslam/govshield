"""Regression test: XLSX hyperlinks, header/footer, sheet names, formula literals,
named ranges and custom properties. Run: python tests/test_xlsx_hidden_places.py"""
import os
import sys
import tempfile

os.environ.setdefault("GOVSHIELD_NER_MODEL", "none")
os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")
sys.stdout.reconfigure(encoding="utf-8")
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "privacy-engine", "files"))

from openpyxl import Workbook, load_workbook  # noqa: E402
from file_masker import mask_file, unmask_file  # noqa: E402

NAME = "أحمد محمد"
EMAIL = "ahmed.mohamed@example.com"


def build(path):
    notes = []
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["الاسم", "Link", "Note"])
    ws.append(["سارة علي", "open", f'="Contact {NAME}"'])
    ws["B2"].hyperlink = f"mailto:{EMAIL}"
    ws.oddHeader.center.text = f"Prepared for {NAME}"
    ws.oddFooter.left.text = f"Contact {EMAIL}"
    wb.create_sheet(NAME)
    try:
        from openpyxl.workbook.defined_name import DefinedName
        dn = DefinedName("ClientName", attr_text=f'"{NAME}"')
        try:
            wb.defined_names["ClientName"] = dn
        except TypeError:
            wb.defined_names.append(dn)
    except Exception as e:
        notes.append(f"defined name not created: {e}")
    try:
        from openpyxl.packaging.custom import StringProperty
        wb.custom_doc_props.append(StringProperty(name="Client", value=NAME))
    except Exception as e:
        notes.append(f"custom property not created: {e}")
    wb.save(path)
    return notes


def read(path):
    m = load_workbook(path)
    ws = m["Data"]
    link = ws["B2"].hyperlink
    res = {
        "hyperlink target": link.target if link else None,
        "header (center)": ws.oddHeader.center.text,
        "footer (left)": ws.oddFooter.left.text,
        "sheet names": m.sheetnames,
        "formula C2": ws["C2"].value,
        "defined names": {k: v.attr_text for k, v in m.defined_names.items()},
        "custom properties": [(p.name, p.value) for p in m.custom_doc_props.props],
    }
    return res


def test_hidden_places(tmp):
    src, masked, back = (os.path.join(tmp, n) for n in ("h.xlsx", "h.masked.xlsx", "h.restored.xlsx"))
    notes = build(src)
    assert not notes, f"test setup incomplete (test would be vacuous): {notes}"

    mask_file(src, masked)
    res = read(masked)
    for k, v in res.items():
        assert NAME not in str(v) and EMAIL not in str(v), f"LEAK in {k}: {v!r}"
    assert res["custom properties"] == [], f"custom properties not cleared: {res['custom properties']}"
    assert res["sheet names"] == ["Data", "Sheet_2"], res["sheet names"]

    unmask_file(masked, back)
    r = read(back)
    assert r["hyperlink target"] == f"mailto:{EMAIL}", r["hyperlink target"]
    assert r["header (center)"] == f"Prepared for {NAME}", r["header (center)"]
    assert r["footer (left)"] == f"Contact {EMAIL}", r["footer (left)"]
    assert r["formula C2"] == f'="Contact {NAME}"', r["formula C2"]
    assert r["defined names"] == {"ClientName": f'"{NAME}"'}, r["defined names"]
    print("XLSX hidden places OK")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        test_hidden_places(tmp)
    print("PASSED")
