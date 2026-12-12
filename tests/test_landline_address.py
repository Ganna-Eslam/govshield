"""تليفون أرضي وعنوان: بيتكشفوا في كل الصيغ، وميفتحوش على تاريخ/وقت/إصدار/موبايل/رقم قومي.

المحركين اللي التطبيق بيستخدمهم فعلاً:
- privacy-engine/detection (تاب النص + الملفات القابلة للرجوع): LANDLINE / ADDRESS
- detectors/egyptian_detectors (تاب Omnia File Guard): EG_LANDLINE / EG_ADDRESS
"""
import ast
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (ROOT, ROOT / "privacy-engine" / "detection", ROOT / "privacy-engine" / "masking",
           ROOT / "privacy-engine" / "files", ROOT / "privacy-engine" / "validation"):
    sys.path.insert(0, str(_p))

import pytest  # noqa: E402

import file_masker  # noqa: E402
from detect import detect  # noqa: E402
from egypt_detectors import landline_ok  # noqa: E402
from mask import mask  # noqa: E402
from text_pipeline.sanitizer import sanitize_text  # noqa: E402
from validate import validate  # noqa: E402


def found(text):
    return [(d.type, d.value) for d in detect(text)]


def types(text):
    return [t for t, _ in found(text)]


# ---- تليفون أرضي: الصيغ اللي بتتكتب بيها ----
@pytest.mark.parametrize("form", [
    "0233456789",
    "02-2345-6789",
    "02 2345 6789",
    "+20 2 2345 6789",
    "(02) 2345 6789",
    "03 345 6789",          # إسكندرية
    "050 1234567",          # كود محافظة
    "٠٢٣٣٤٥٦٧٨٩",           # أرقام عربي
])
def test_landline_forms(form):
    assert ("LANDLINE", form) in found(f"اتصل على {form} بعد الضهر")


def test_landline_validator_counts_digits_per_area_code():
    assert landline_ok("02 2345 6789")
    assert landline_ok("+20 2 2345 6789")
    assert landline_ok("03 345 6789")
    assert not landline_ok("02 234 5678")      # ناقص رقم
    assert not landline_ok("03 3456 7890")     # زيادة رقم
    assert not landline_ok("051 234 5678")     # كود مش معروف


# ---- تليفون أرضي: مش موبايل ومش رقم قومي ----
@pytest.mark.parametrize("text", ["موبايل 01012345678", "موبايل +201012345678",
                                  "واتساب 011 1234 5678", "01501234567"])
def test_mobile_is_not_a_landline(text):
    assert "LANDLINE" not in types(text)


def test_national_id_is_not_a_landline():
    out = found("الرقم القومي 29012345678901")
    assert out and all(t == "NID" for t, _ in out)


# ---- تليفون أرضي: تاريخ / وقت / إصدار ----
@pytest.mark.parametrize("text", ["التاريخ 02/03/2024", "الساعة 10:30", "الإصدار 3.14.159",
                                  "رقم الطلب 2024-0035", "النسخة v2.3.4"])
def test_date_time_version_are_not_landlines(text):
    assert "LANDLINE" not in types(text)


# ---- العنوان: الصيغ المطلوبة ----
@pytest.mark.parametrize("text", [
    "12 شارع التحرير، الدقي، الجيزة",
    "عمارة 7، الدور الثالث، شقة 12",
    "5 ش الجمهورية المنصورة",
    "برج النيل كورنيش المعادي",
    "12 El Tahrir St, Dokki, Giza",
    "Flat 12, 3rd floor, 7 Nile Corniche",
])
def test_address_is_covered_whole(text):
    out = found(text)
    assert [t for t, _ in out] == ["ADDRESS"]
    assert out[0][1] == text


def test_address_stops_before_the_phone():
    out = found("العميل ساكن في 12 شارع التحرير الدقي الجيزة وموبايله 010-1234-5678")
    assert ("ADDRESS", "12 شارع التحرير الدقي الجيزة") in out
    assert ("PHONE", "010-1234-5678") in out


# ---- العنوان: كلام عادي فيه كلمات عنوان بس مفيش عنوان ----
@pytest.mark.parametrize("text", [
    "الشارع ده زحمة والمواصلات صعبة",
    "مشيت في شارع طويل امبارح",
    "أنا من الجيزة",
    "الاجتماع الساعة 10:30 في الدور 3 غرفة 214",
    "الإصدار 3.14.159 من البرنامج",
    "the 3rd floor is closed today",
    "Section 3 of the Road was closed",
    "Block 12 of the file was empty",
    "We moved to Giza last year",
    "She works in Cairo",
])
def test_plain_prose_is_not_an_address(text):
    assert "ADDRESS" not in types(text)


# ---- تاب النص: نفس اللي app.run_pipeline بيعمله ----
def test_text_tab_masks_landline_and_address():
    text = "اتصل على 02 2345 6789 أو ابعت على 12 شارع التحرير، الدقي، الجيزة"
    dets = file_masker._resolve(detect(text) + file_masker.find_addresses(text), text)
    assert sorted(d.type for d in dets) == ["ADDRESS", "LANDLINE"]
    safe, mapping = mask(text, dets)
    assert "2345" not in safe and "شارع" not in safe
    ok, reason = validate(safe, mapping)
    assert ok, reason


# ---- تاب الملفات (Omnia File Guard): نفس الحاجتين بلابل EG_* ----
def test_file_guard_masks_landline_and_address():
    text = "التليفون الأرضي 03 345 6789\nالعنوان: 12 شارع التحرير، الدقي، الجيزة"
    res = sanitize_text(text)
    assert "[EG_LANDLINE]" in res.sanitized_text
    assert "[EG_ADDRESS]" in res.sanitized_text
    assert "345 6789" not in res.sanitized_text
    assert "شارع" not in res.sanitized_text
    assert res.masked_counts.get("EG_LANDLINE") == 1
    assert res.masked_counts.get("EG_ADDRESS") == 1


@pytest.mark.parametrize("text", ["التاريخ 02/03/2024", "الإصدار 3.14.159",
                                  "الاجتماع الساعة 10:30 في الدور 3 غرفة 214",
                                  "الشارع ده زحمة والمواصلات صعبة"])
def test_file_guard_leaves_plain_text_alone(text):
    assert sanitize_text(text).sanitized_text == text


# ---- اللي التطبيق بيرسمه: النوع الجديد لازم يكون في لستة الألوان ----
def test_app_renders_the_new_labels():
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    colors = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "COLORS" for t in node.targets):
            colors = ast.literal_eval(node.value)
    assert colors, "COLORS in app.py not found"
    assert "LANDLINE" in colors and "ADDRESS" in colors
