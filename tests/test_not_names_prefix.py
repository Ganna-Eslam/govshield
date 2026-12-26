import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "privacy-engine" / "detection"))

from not_names import is_not_name


def test_glued_prefix_words_are_not_names():
    assert is_not_name("باسمي")          # ب + اسمي
    assert is_not_name("ورقمي")          # و + رقمي
    assert is_not_name("بالمنصورة")      # بال + المنصورة


def test_short_phrase_of_such_words_is_not_a_name():
    assert is_not_name("ورقمي القومي")
    assert is_not_name("رقمي القومي")


def test_real_names_are_still_names():
    for n in ("أحمد محمد", "بسمة", "كريم", "لمياء", "ولاء", "فاطمة"):
        assert not is_not_name(n)
