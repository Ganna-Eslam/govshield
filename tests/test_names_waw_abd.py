"""واو العطف اللازقة في اسم "عبد..." ("وعبدالرحمن") لازم الاسم يتكشف كله، ومن غير ما يبلع كلمة بعده."""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("", "detection"):
    sys.path.insert(0, os.path.join(BASE, "privacy-engine", sub) if sub else os.path.join(BASE, "privacy-engine"))
from detect import detect  # noqa: E402


def _persons(text):
    return [d.value for d in detect(text, ml=False) if d.type == "PERSON"]


def test_attached_waw_before_abd_name_is_still_found():
    assert "عبدالرحمن السيد" in _persons("قابلت مازن فتحي إبراهيم وعبدالرحمن السيد امبارح")
    assert "عبدالرحمن محمد عبدالله" in _persons("حضر محمد عبدالله وعبدالرحمن محمد عبدالله الاجتماع")


def test_attached_abd_name_does_not_swallow_the_next_al_word():
    assert _persons("حضر عبدالله الاجتماع") == ["عبدالله"]


def test_spaced_abd_name_still_joins():
    assert "عبد الرحمن السيد" in _persons("قابلت عبد الرحمن السيد")


def test_wallah_is_not_a_name():
    assert _persons("شكرا والله العظيم") == []
