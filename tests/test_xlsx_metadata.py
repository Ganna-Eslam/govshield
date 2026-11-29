"""Regression test: XLSX comments and workbook properties must not leak. Run: python tests/test_xlsx_metadata.py"""
import os
import sys
import tempfile

os.environ.setdefault("GOVSHIELD_NER_MODEL", "none")
os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")
sys.stdout.reconfigure(encoding="utf-8")
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "privacy-engine", "files"))

from openpyxl import Workbook, load_workbook  # noqa: E402
from openpyxl.comments import Comment  # noqa: E402
from file_masker import mask_file, unmask_file  # noqa: E402

NAME = "أحمد محمد"
NID = "29012345678901"
CREATOR = "Hassan Kamel"
COMMENT = f"call {NAME} on {NID}"


def test_xlsx_metadata(tmp):
    src = os.path.join(tmp, "m.xlsx")
    masked = os.path.join(tmp, "m.masked.xlsx")
    restored = os.path.join(tmp, "m.restored.xlsx")

    wb = Workbook()
    ws = wb.active
    ws.title = "Visible"
    ws.append(["الاسم", "المرتب"])
    ws.append(["سارة علي", 5000])
    ws["B2"].comment = Comment(COMMENT, CREATOR)
    hid = wb.create_sheet("Hidden")
    hid.append(["الاسم", "الرقم القومي"])
    hid.append([NAME, NID])
    hid.sheet_state = "hidden"
    wb.properties.creator = CREATOR
    wb.properties.lastModifiedBy = CREATOR
    wb.properties.title = f"Report for {NAME}"
    wb.save(src)

    mask_file(src, masked)
    m = load_workbook(masked)
    for w in m.worksheets:
        for row in w.iter_rows():
            for c in row:
                assert NAME not in str(c.value) and NID not in str(c.value), f"cell leak {w.title}!{c.coordinate}"
                if c.comment:
                    assert NAME not in c.comment.text and NID not in c.comment.text, "comment leak"
                    assert c.comment.author != CREATOR, "comment author leak"
    p = m.properties
    assert p.title is None, f"title leak: {p.title!r}"
    assert p.lastModifiedBy is None, f"lastModifiedBy leak: {p.lastModifiedBy!r}"
    assert p.creator != CREATOR, f"creator leak: {p.creator!r}"
    assert dict((w.title, w.sheet_state) for w in m.worksheets)["Hidden"] == "hidden"

    unmask_file(masked, restored)
    r = load_workbook(restored)
    assert r["Visible"]["B2"].comment.text == COMMENT, "comment did not round-trip"
    assert r["Hidden"]["A2"].value == NAME and r["Hidden"]["B2"].value == NID, "hidden sheet did not round-trip"
    print("XLSX metadata OK")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        test_xlsx_metadata(tmp)
    print("PASSED")
