import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (os.path.join(BASE, "privacy-engine", "detection"), os.path.join(BASE, "privacy-engine")):
    if p not in sys.path:
        sys.path.insert(0, p)

from names import NameRecognizer, norm_ar  # noqa: E402


def persons(text):
    return [d.value for d in NameRecognizer().find(text, norm_ar(text))]


def test_ali_as_preposition_stays_visible():
    assert persons("زود علي الرواتب 20%") == []
    assert persons("طبقها علي الرواتب") == []
    assert persons("زود على الرواتب") == []
    assert persons("زود علي 20%") == []


def test_ali_as_name_is_still_masked():
    assert persons("اسمي علي") == ["علي"]
    assert persons("كلم محمد علي") == ["محمد علي"]
    assert persons("كلم علي بكرة") == ["علي"]
    assert persons("حسن علي") == ["حسن علي"]
