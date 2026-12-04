import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "privacy-engine" / "detection"))

from egypt_detectors import EGYPT_RECOGNIZERS, nid_ok
from merge import merge_detections


def run(text, recs=EGYPT_RECOGNIZERS):
    """نفس اللي بيحصل في detect(): كل الكاشفات ثم merge_detections."""
    found = []
    for r in recs:
        found += r.find(text, text)
    return [(d.type, d.value, d.confidence) for d in merge_detections(found, text)]


def types_values(text):
    return [(t, v) for t, v, _ in run(text)]


# ---- الرقم القومي ----
def test_nid_valid_high_confidence():
    assert run("رقمي 29801011234567 تمام") == [("NID", "29801011234567", 0.99)]


def test_nid_bad_governorate_still_detected_lower_confidence():
    assert run("29801019934567") == [("NID", "29801019934567", 0.7)]


def test_nid_future_date_flagged_invalid():
    assert not nid_ok("39912311234567")
    assert nid_ok("29801011234567")


def test_nid_bad_month_still_detected():
    out = run("29813011234567")
    assert out[0][0] == "NID" and out[0][2] == 0.7


def test_nid_not_inside_longer_number():
    assert run("1298010112345678") == []


# ---- تليفون أرضي ----
def test_landline_cairo():
    assert types_values("اتصل 02 23456789 دلوقتي") == [("LANDLINE", "02 23456789")]
    assert types_values("0223456789") == [("LANDLINE", "0223456789")]


def test_landline_alex_and_governorates():
    assert types_values("03-3456789") == [("LANDLINE", "03-3456789")]
    assert types_values("050 1234567") == [("LANDLINE", "050 1234567")]


def test_landline_international():
    assert types_values("+20 2 23456789") == [("LANDLINE", "+20 2 23456789")]


def test_mobile_is_not_landline():
    assert run("01012345678") == []
    assert run("+201012345678") == []


# ---- لوحات ----
def test_plate_three_letters():
    assert types_values("لوحة س ص ع 1234 اتسرقت") == [("CAR_PLATE", "س ص ع 1234")]
    assert types_values("أ ب ج 123") == [("CAR_PLATE", "أ ب ج 123")]


def test_plate_two_letters_needs_3_digits():
    assert types_values("ب ج 123") == [("CAR_PLATE", "ب ج 123")]
    assert run("ب ج 12") == []


def test_plate_not_on_normal_arabic():
    assert run("في 2024 كان فيه اجتماع") == []
    assert run("ذهبت الى القاهرة 1234") == []


# ---- ضريبي / سجل / جواز ----
def test_tax_id_masks_number_only():
    assert types_values("رقم البطاقة الضريبية: 123-456-789 شكراً") == [("TAX_ID", "123-456-789")]
    assert types_values("Tax ID 123456789") == [("TAX_ID", "123456789")]
    assert run("رقم 123456789 بدون سياق") == []


def test_commercial_register():
    assert types_values("السجل التجاري رقم 45678") == [("COMMERCIAL_REG", "45678")]
    assert types_values("س.ت 123456") == [("COMMERCIAL_REG", "123456")]
    assert run("السجل التجاري موجود") == []


def test_passport_with_context_and_shape():
    assert types_values("رقم جواز السفر A12345678 ساري") == [("PASSPORT", "A12345678")]
    assert types_values("passport no: B87654321") == [("PASSPORT", "B87654321")]
    assert types_values("الكود A12345678 ساري") == [("PASSPORT", "A12345678")]
    assert run("ABC12345678") == []