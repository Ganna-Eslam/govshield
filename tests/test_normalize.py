import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "privacy-engine"))

import re
from detection.normalize import normalize

NID = "29801011234567"


def test_arabic_digits_converted():
    n = normalize("٢٩٨٠١٠١١٢٣٤٥٦٧")
    assert n.text == NID


def test_zero_width_removed_and_id_visible():
    poisoned = "\u200b".join(NID)          # حرف صفري بين كل رقمين
    n = normalize(f"الرقم {poisoned} تمام")
    assert NID in n.text


def test_span_maps_back_to_original():
    original = "الرقم " + "\u200b".join(NID) + " تمام"
    n = normalize(original)
    m = re.search(NID, n.text)
    s, e = n.to_original_span(m.start(), m.end())
    assert original[s:e] == "\u200b".join(NID)       # الأصل كامل بالحروف الخفية
    assert original[:s] + original[e:] == "الرقم  تمام"  # مفيش أثر متبقي


def test_clean_text_identity():
    n = normalize("hello world")
    assert n.text == "hello world"
    assert n.offsets == tuple(range(11))