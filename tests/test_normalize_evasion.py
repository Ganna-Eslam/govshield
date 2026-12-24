"""تطبيع: تشكيل وحروف/أرقام متباعدة (من خطة المرحلة الأولى، الشخص 1)."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "privacy-engine", "detection"))
from detect import detect
from normalize import normalize


def _detect(t):
    try:
        return detect(t, ml=False)
    except TypeError:                      # نسخة detect() اللي مفيهاش ml
        return detect(t)


def types(t):
    return {(d.type, d.value) for d in _detect(t)}


def test_tashkeel_name_detected_and_span_covers_marks():
    t = "اسمه مُحَمَّد السيد ورقمه"
    ds = [d for d in _detect(t) if d.type == "PERSON"]
    assert ds and ds[0].value == "مُحَمَّد السيد"


def test_spaced_phone_detected_whole():
    t = "رقمي 0 1 0 1 2 3 4 5 6 7 8 كلمني"
    assert ("PHONE", "0 1 0 1 2 3 4 5 6 7 8") in types(t)


def test_spaced_email_detected_whole():
    t = "a h m e d @ g m a i l . c o m"
    assert any(ty == "EMAIL" and v == t for ty, v in types(t))


def test_short_spaced_numbers_untouched():
    n = normalize("1 2 3 4")
    assert n.text == "1 2 3 4"


def test_offsets_roundtrip_after_collapse():
    t = "x 0 1 0 1 2 3 4 5 6 7 8 y"
    n = normalize(t)
    s = n.text.index("01012345678")
    a, b = n.to_original_span(s, s + 11)
    assert t[a:b] == "0 1 0 1 2 3 4 5 6 7 8"
