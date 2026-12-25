import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "privacy-engine" / "detection"))

from base import Detection
from not_names import drop_false_people, widen_to_word


def _d(text, a, b, src="gliner"):
    return Detection("PERSON", a, b, text[a:b], 0.9, src)


def test_partial_city_is_widened_and_dropped():
    text = "Tanta"
    out = drop_false_people(widen_to_word([_d(text, 0, 3)], text))
    assert out == []


def test_partial_real_name_is_widened_not_dropped():
    text = "Ahmed Hassan"
    out = drop_false_people(widen_to_word([_d(text, 0, 3)], text))
    assert len(out) == 1 and out[0].value == "Ahmed"


def test_dictionary_hits_are_untouched():
    text = "Tanta"
    out = widen_to_word([_d(text, 0, 3, src="names")], text)
    assert out[0].value == "Tan"
