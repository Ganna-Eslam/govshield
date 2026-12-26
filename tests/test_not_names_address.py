import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "privacy-engine" / "detection"))

from base import Detection
from not_names import drop_false_people


def _d(typ, text, src="gliner"):
    return Detection(typ, 0, len(text), text, 0.9, src)


def test_field_label_taken_for_an_address_is_dropped():
    assert drop_false_people([_d("ADDRESS", "العنوان:")]) == []


def test_a_city_from_a_model_is_still_an_address():
    d = _d("ADDRESS", "Mansoura")
    assert drop_false_people([d]) == [d]


def test_real_address_from_a_model_is_kept():
    d = _d("ADDRESS", "15 شارع الجمهورية, المنصورة")
    assert drop_false_people([d]) == [d]


def test_address_from_a_rule_is_never_dropped():
    d = _d("ADDRESS", "العنوان", src="address-rule")
    assert drop_false_people([d]) == [d]
