"""Safety-net tests: the masked output is re-scanned for original values.
Run: python tests/test_output_verification.py"""
import os
import sys
import tempfile

os.environ.setdefault("GOVSHIELD_NER_MODEL", "none")
os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")
sys.stdout.reconfigure(encoding="utf-8")
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "privacy-engine", "files"))

from openpyxl import Workbook, load_workbook  # noqa: E402
from openpyxl.worksheet.datavalidation import DataValidation  # noqa: E402
import file_masker  # noqa: E402
from file_masker import mask_file, LeakDetected  # noqa: E402

NAME = "أحمد محمد"


def make_src(path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["الاسم", "المرتب"])
    ws.append([NAME, 5000])
    wb.save(path)


def test_net_catches_unprotected_place(tmp):
    src, dst = os.path.join(tmp, "a.xlsx"), os.path.join(tmp, "a.masked.xlsx")
    make_src(src)
    real = file_masker.process_file

    def leaky(s, d, fn, stats, header_row=1, overrides=None):
        real(s, d, fn, stats, header_row, overrides)
        wb = load_workbook(d)
        dv = DataValidation(type="list", formula1='"a,b"', showInputMessage=True, prompt=NAME)
        wb.active.add_data_validation(dv)
        dv.add("B2")
        wb.save(d)

    file_masker.process_file = leaky
    try:
        try:
            mask_file(src, dst)
            raise AssertionError("leak was NOT detected")
        except LeakDetected as e:
            assert NAME not in str(e), "error message leaks the value"
    finally:
        file_masker.process_file = real
    assert not os.path.exists(dst), "leaky output file was not deleted"
    assert not os.path.exists(dst + ".map.enc"), "mapping file was written"
    assert not os.path.exists(dst + ".key"), "key file was written"
    print("net catches unprotected place OK")


def test_csv_direct(tmp):
    mapping = {"[[PERSON_AAAA]]": NAME}
    bad = os.path.join(tmp, "bad.csv")
    with open(bad, "w", encoding="utf-8-sig", newline="") as f:
        f.write(f'a,b\n"x, {NAME}",1\n')
    try:
        file_masker._verify_output(bad, mapping)
        raise AssertionError("csv leak was NOT detected")
    except LeakDetected:
        pass
    good = os.path.join(tmp, "good.csv")
    with open(good, "w", encoding="utf-8-sig", newline="") as f:
        f.write("a,b\n[[PERSON_AAAA]],1\n")
    file_masker._verify_output(good, mapping)  # must not raise
    print("csv check OK")


def test_source_never_deleted(tmp):
    src = os.path.join(tmp, "s.xlsx")
    make_src(src)
    try:
        mask_file(src, src)
        raise AssertionError("expected ValueError")
    except ValueError:
        pass
    assert os.path.exists(src), "SOURCE FILE WAS DELETED"
    print("source file kept OK")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        test_net_catches_unprotected_place(tmp)
        test_csv_direct(tmp)
        test_source_never_deleted(tmp)
    print("PASSED")
