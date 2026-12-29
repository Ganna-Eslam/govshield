"""A governorate or a city is an address: hidden in text, so also hidden when it is read from a picture."""
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
for sub in ("privacy-engine/detection", "privacy-engine/files", "privacy-engine"):
    sys.path.insert(0, str(root / sub))

from not_names import is_not_name, is_place  # noqa: E402


def test_cities_and_governorates_are_places():
    for v in ("طنطا", "Tanta", "الغربية", "الغربيه", "المنصورة", "بالمنصورة", "القاهرة", "Cairo", "شبين الكوم"):
        assert is_place(v), v


def test_jobs_labels_and_countries_are_not_places():
    for v in ("محاسب", "العنوان", "الوظيفة", "city", "مصر", "السعودية", "أحمد محمد"):
        assert not is_place(v), v


def test_places_are_still_not_person_names():
    assert is_not_name("طنطا") and is_not_name("الغربية")


def test_ocr_keeps_a_lone_city_but_still_skips_a_job_title():
    import ocr_engine
    assert not ocr_engine._lone_plain_word("طنطا")
    assert not ocr_engine._lone_plain_word("الغربية")
    assert ocr_engine._lone_plain_word("محاسب")
    assert ocr_engine._lone_plain_word("العنوان")
