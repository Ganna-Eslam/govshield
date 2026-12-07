import sys, pathlib
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "privacy-engine"
sys.path.insert(0, str(ROOT / "detection"))

import names
from names import NameRecognizer
from packs import PACK_RECOGNIZERS
from merge import merge_detections


def persons(text):
    return [d.value for d in NameRecognizer().find(text, text)]


@pytest.fixture(autouse=True)
def _modes(monkeypatch):
    monkeypatch.setattr(names, "STRICT_NAMES", True)
    monkeypatch.setattr(names, "AMBIGUOUS_MODE", "context")


# ---------------- الكلمات الملتبسة ----------------
@pytest.mark.parametrize("text", [
    "الطقس النهاردة حلو ونور الشمس جميلة",
    "نور الشمس جميلة",
    "حسن الخلق مطلوب",
    "كان عندي امل كبير",
    "نور القمر",
])
def test_ambiguous_word_alone_is_not_a_name(text):
    assert persons(text) == []


def test_ambiguous_with_context_is_a_name():
    assert persons("اسمه نور") == ["نور"]
    assert persons("المهندس حسن وصل") == ["حسن"]
    assert persons("كلمت نور محمد") == ["نور محمد"]
    assert persons("ابو حسن جه") == ["ابو حسن"]
    assert persons("حسن علي") == ["حسن علي"]


def test_ambiguous_strict_mode_masks_alone(monkeypatch):
    monkeypatch.setattr(names, "AMBIGUOUS_MODE", "strict")
    assert persons("نور الشمس")[0] == "نور"


def test_non_ambiguous_single_name_still_masked_in_strict_names(monkeypatch):
    assert persons("كلم محمد") == ["محمد"]
    monkeypatch.setattr(names, "STRICT_NAMES", False)
    assert persons("كلم محمد") == []
    assert persons("كلم محمد علي") == ["محمد علي"]


# ---------------- أسماء مركبة ونادرة ----------------
def test_abd_compounds():
    assert persons("كلم عبد الرحمن") == ["عبد الرحمن"]
    assert persons("كلم عبد الله علي") == ["عبد الله علي"]
    assert persons("جه عبدالله") == ["عبدالله"]
    assert persons("جه عبدالعزيز") == ["عبدالعزيز"]


def test_rare_names_from_extra_file():
    assert persons("كلمت يارا") == ["يارا"]
    assert persons("زكريا وصل") == ["زكريا"]


def test_waw_prefix_and_old_behaviours():
    assert persons("محمد واحمد") == ["محمد", "احمد"]
    assert persons("ام محمد") == ["ام محمد"]
    assert persons("السيد كريم") == ["كريم"]


# ---------------- الباكات ----------------
def run(text):
    found = []
    for r in PACK_RECOGNIZERS:
        found += r.find(text, text)
    return [(d.type, d.value) for d in merge_detections(found, text)]


def test_health():
    assert run("رقم الملف الطبي 1234567 للمريض") == [("MRN", "1234567")]
    assert run("MRN: A12345") == [("MRN", "A12345")]
    assert run("رقم التامين الصحي 12345678901 ساري") == [("HEALTH_INS", "12345678901")]
    assert run("رقم التأمين الصحي: 12345678901") == [("HEALTH_INS", "12345678901")]


def test_hr():
    assert run("الرقم الوظيفي 45821") == [("EMPLOYEE_ID", "45821")]
    assert run("Employee ID: EMP-1234") == [("EMPLOYEE_ID", "EMP-1234")]
    assert run("رقم التأمينات 123456789") == [("SOCIAL_INS", "123456789")]
    assert run("المرتب 12,500 جنيه") == [("SALARY", "12,500")]
    assert run("راتبه 8000.50 جنيه") == [("SALARY", "8000.50")]


def test_gov():
    assert run("قضية رقم 1234 لسنة 2023") == [("CASE_NO", "1234 لسنة 2023")]
    assert run("محضر 456/2022 اتحرر") == [("CASE_NO", "456/2022")]
    assert run("رخصة القيادة رقم 12345678") == [("LICENSE_NO", "12345678")]


def test_packs_need_context():
    assert run("الرقم 1234567 مهم") == []
    assert run("المرتب مرتفع") == []
    assert run("قضية مهمة") == []
