"""Round-trip tests for file masking. Run: python tests/test_files.py  (أو pytest)

القاعدة: الأسرار (كلمات سر، مفاتيح) مبتتخزنش ومبترجعش. فالـround-trip الكامل بيتعمل على بيانات من غير أسرار،
والأسرار ليها اختباراتها: الملف بيترفض بالسياسة الافتراضية، أو السر بيتشال نهائياً مع سياسة REDACT.
"""
import csv
import os
import sys
import tempfile

os.environ.setdefault("GOVSHIELD_NER_MODEL", "none")
os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")
sys.stdout.reconfigure(encoding="utf-8")
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "privacy-engine", "files"))
sys.path.insert(0, os.path.join(BASE, "privacy-engine", "policy"))
from file_masker import mask_file, unmask_file, load_mapping, SecretBlocked  # noqa: E402
from policy_engine import Policy                                              # noqa: E402

# ---------- بيانات الـround-trip (من غير أسرار) ----------
HEADER = ["الاسم", "الرقم القومي", "رقم الموبايل", "العنوان", "ملاحظات", "المرتب"]
ROWS = [
    ["أحمد محمد", "29012345678901", "01012345678", "12 شارع التحرير، الدقي، الجيزة",
     "كلمني على ahmed@gmail.com", "5000"],
    ["منى سيد", "٢٩٠١٢٣٤٥٦٧٨٩٠١", "010 1234 5678", "برج النيل كورنيش المعادي",
     "العميل ساكن في شارع الهرم وبيدفع كاش", "7000"],
    ["أحمد محمد", "29012345678901", "", "", "مفيش ملاحظات", "5000"],
]
SECRETS_OK = ["أحمد", "منى", "29012345678901", "01012345678", "ahmed@gmail.com",
              "التحرير", "الهرم", "المعادي"]

# ---------- بيانات فيها أسرار ----------
S_HEADER = ["الاسم", "الرقم القومي", "كلمة المرور", "ملاحظات"]
S_ROWS = [
    ["أحمد محمد", "29012345678901", "Hunter2xyz", "كلمني على ahmed@gmail.com"],
    ["منى سيد", "29512345678901", "P@ss-123", "مفيش"],
    ["أحمد محمد", "29012345678901", "abc12345", "password: abc123xyz"],
]
SECRET_VALUES = ["Hunter2xyz", "P@ss-123", "abc12345", "abc123xyz"]


def check_no_leak(text, values=SECRETS_OK):
    leaks = [s for s in values if s in text]
    assert not leaks, f"LEAK: {leaks}"


def _write_csv(path, header, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([header] + rows)


def _write_xlsx(path, header, rows):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(header)
    for r in rows:
        ws.append(r)
    wb.save(path)


def _no_outputs(masked):
    for p in (masked, masked + ".map.enc", masked + ".key"):
        assert not os.path.exists(p), f"unexpected output left behind: {os.path.basename(p)}"


# ======================================================================= round-trip
def test_csv(tmp):
    src, masked, restored = (os.path.join(tmp, n) for n in ("in.csv", "in.masked.csv", "in.restored.csv"))
    _write_csv(src, HEADER, ROWS)
    r = mask_file(src, masked)
    check_no_leak(open(masked, encoding="utf-8-sig").read())
    check_no_leak(open(r["map_file"], "rb").read().decode("latin1"))  # mapping is encrypted
    unmask_file(masked, restored)
    a = list(csv.reader(open(src, encoding="utf-8-sig")))
    b = list(csv.reader(open(restored, encoding="utf-8-sig")))
    assert a == b, "CSV round-trip mismatch"
    print("CSV  OK  | tokens:", r["unique_tokens"])


def test_xlsx(tmp):
    from openpyxl import Workbook, load_workbook
    src, masked, restored = (os.path.join(tmp, n) for n in ("in.xlsx", "in.masked.xlsx", "in.restored.xlsx"))
    wb = Workbook()
    ws = wb.active
    ws.append(HEADER)
    for r in ROWS:
        ws.append(r)
    ws.append(["سيد فتحي", 29012345678902, 1012345679, "", "", 100])  # numeric NID / phone
    ws["F6"] = "=SUM(F2:F5)"
    wb.create_sheet("Sheet2").append(["Name", "Email"])
    wb["Sheet2"].append(["Khaled Ali", "k.ali@example.com"])
    wb.save(src)

    r = mask_file(src, masked)
    m = load_workbook(masked)
    dump = " ".join(str(c.value) for w in m.worksheets for row in w.iter_rows() for c in row)
    check_no_leak(dump)
    assert "29012345678902" not in dump and "k.ali@example.com" not in dump
    unmask_file(masked, restored)
    o, n = load_workbook(src), load_workbook(restored)
    for w in o.worksheets:
        for row in w.iter_rows():
            for c in row:
                got = n[w.title][c.coordinate].value
                assert str(got) == str(c.value), f"{w.title}!{c.coordinate}: {c.value!r} != {got!r}"
    print("XLSX OK  | tokens:", r["unique_tokens"])


# ======================================================================= الأسرار
def test_secret_file_is_rejected_by_default(tmp):
    for ext, writer in ((".csv", _write_csv), (".xlsx", _write_xlsx)):
        src, masked = os.path.join(tmp, "s" + ext), os.path.join(tmp, "s.masked" + ext)
        writer(src, S_HEADER, S_ROWS)
        try:
            mask_file(src, masked)
        except SecretBlocked as e:
            assert not any(v in str(e) for v in SECRET_VALUES), "secret value leaked in the error message"
        else:
            raise AssertionError(f"{ext}: file with secrets was NOT rejected")
        _no_outputs(masked)
        assert os.path.exists(src), "source file must never be deleted"
    print("SECRET REJECT OK")


def test_secret_in_free_text_cell_is_rejected_by_default(tmp):
    src, masked = os.path.join(tmp, "f.csv"), os.path.join(tmp, "f.masked.csv")
    _write_csv(src, ["الاسم", "ملاحظات"], [["أحمد محمد", "password: abc123xyz"]])
    try:
        mask_file(src, masked)
    except SecretBlocked:
        pass
    else:
        raise AssertionError("free-text secret was NOT rejected")
    _no_outputs(masked)


def test_secret_removed_permanently_with_redact_policy(tmp):
    pol = Policy.from_json({"types": {"SECRET": "REDACT"}})
    for ext, writer in ((".csv", _write_csv), (".xlsx", _write_xlsx)):
        src = os.path.join(tmp, "r" + ext)
        masked, restored = os.path.join(tmp, "r.masked" + ext), os.path.join(tmp, "r.restored" + ext)
        writer(src, S_HEADER, S_ROWS)
        res = mask_file(src, masked, policy=pol)

        # 1) الأسرار مش في الملف الناتج، ولا في ملف الـmap بعد فك تشفيره
        if ext == ".csv":
            check_no_leak(open(masked, encoding="utf-8-sig").read(), SECRET_VALUES)
        mapping = load_mapping(res["map_file"], res["key_file"])
        check_no_leak(" ".join(mapping.values()), SECRET_VALUES)
        assert "29012345678901" in mapping.values()            # باقي البيانات بتتخزن عادي

        # 2) الاسترجاع: السر مبيرجعش، وباقي القيم بترجع
        unmask_file(masked, restored)
        if ext == ".csv":
            back = list(csv.reader(open(restored, encoding="utf-8-sig")))
            flat = " ".join(" ".join(r) for r in back)
            check_no_leak(flat, SECRET_VALUES)
            assert back[1][1] == "29012345678901" and back[1][0] == "أحمد محمد"
            assert back[1][2] == "[[SECRET_REMOVED]]" and back[3][3] == "password: [[SECRET_REMOVED]]"
        else:
            from openpyxl import load_workbook
            ws = load_workbook(restored).active
            flat = " ".join(str(c.value) for row in ws.iter_rows() for c in row)
            check_no_leak(flat, SECRET_VALUES)
            assert ws["B2"].value == "29012345678901" and ws["C2"].value == "[[SECRET_REMOVED]]"
    print("SECRET REDACT OK")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        test_csv(tmp)
        test_xlsx(tmp)
        test_secret_file_is_rejected_by_default(tmp)
        test_secret_in_free_text_cell_is_rejected_by_default(tmp)
        test_secret_removed_permanently_with_redact_policy(tmp)
    print("ALL PASSED")
