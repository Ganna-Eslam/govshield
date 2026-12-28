"""A line that no page-layout pass reads (seen with some Tesseract builds) is read once more as a single line.
Synthetic data only."""
import os
import sys

os.environ.setdefault("GOVSHIELD_NER_MODEL", "none")
os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")
os.environ.setdefault("GOVSHIELD_GLINER_MODEL", "none")
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "privacy-engine", "files"))
sys.path.insert(0, os.path.join(BASE, "privacy-engine"))

import pytest  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
import ocr_engine  # noqa: E402

FONT = next((p for p in (os.environ.get("GOVSHIELD_TEST_FONT", ""),
                         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                         "C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/tahoma.ttf") if p and os.path.exists(p)), None)

pytestmark = pytest.mark.skipif(not FONT or not ocr_engine.ocr_ready()[0], reason="needs a font and Tesseract")


def _page():
    font = ImageFont.truetype(FONT, 40)
    img = Image.new("RGB", (1200, 420), "white")
    d = ImageDraw.Draw(img)
    for i, text in enumerate(("Employee information form", "Phone: 01012345678", "Accountant Engineer")):
        d.text((90, 60 + i * 110), text, font=font, fill="black")
    return img


def _find(img, needle):
    for ln in ocr_engine._ocr_words(img, "gray_psm3"):
        for w in ln:
            if needle in w.text:
                return w
    pytest.skip("OCR did not read the test line")


def test_rescue_reads_a_line_as_one_line_and_keeps_it_in_the_box():
    img = _page()
    w = _find(img, "Accountant")
    box = (w.left, w.top, w.width + 20 + 230, w.height)
    lines, kept = ocr_engine._rescue_read(img, [box])
    if not lines:
        pytest.skip("psm 13 did not read this line on this Tesseract")
    assert not kept
    for x in lines[0]:
        assert x.top == box[1] and x.height == box[3]                   # vertical extent comes from the ink box
        assert box[0] <= x.left and x.left + x.width <= box[0] + box[2]


def test_rescue_leaves_empty_or_unreadable_ink_covered():
    img = _page()
    blank = (900, 340, 200, 40)
    lines, kept = ocr_engine._rescue_read(img, [blank])
    assert lines == [] and kept == [blank]


def test_rescue_is_off_when_switched_off(monkeypatch):
    monkeypatch.setattr(ocr_engine, "RESCUE_READ", False)
    box = (10, 10, 100, 30)
    assert ocr_engine._rescue_read(_page(), [box]) == ([], [box])


def test_blind_line_is_rescued_end_to_end(monkeypatch):
    """The passes cannot see the "Accountant" line and it is not a known-harmless re-read: it must be read
    again (not left as an unread block) and nothing sensitive may stay readable."""
    img = _page()
    band = _find(img, "Accountant")
    real = ocr_engine._ocr_words

    def blind(im, kind, prep=None):
        out = []
        for ln in real(im, kind, prep):
            ln = [x for x in ln if abs(x.top - band.top) > band.height]
            if ln:
                out.append(ln)
        return out

    monkeypatch.setattr(ocr_engine, "_ocr_words", blind)
    monkeypatch.setattr(ocr_engine, "_harmless_box", lambda *a, **k: False)
    out, types = ocr_engine._protect_image_core(img, mode="token", vault=ocr_engine.ImageVault())
    if types["RESCUED_READ"] == 0:
        pytest.skip("psm 13 did not read this line on this Tesseract")
    assert types["UNREAD_TEXT"] == 0
    assert types["PHONE"] == 1


def test_a_bare_job_title_is_not_an_address(monkeypatch):
    """Read back alone, a model tagged 'محاسب' as an address and the verification covered it."""
    from types import SimpleNamespace
    from ocr_engine import Word
    text_word = "محاسب"
    line = [Word(text_word, 10, 10, 100, 30, 90.0)]
    monkeypatch.setattr(ocr_engine, "_resolve", lambda found, text: [
        SimpleNamespace(type="ADDRESS", start=0, end=len(text_word), value=text_word)])
    ents, low, types, _c, _n = ocr_engine._analyze([line])
    assert ents == []


def test_a_real_address_is_still_an_address(monkeypatch):
    from types import SimpleNamespace
    from ocr_engine import Word
    val = "24 شارع الجمهورية"
    line = [Word("24", 0, 0, 20, 30, 90.0), Word("شارع", 30, 0, 50, 30, 90.0), Word("الجمهورية", 90, 0, 90, 30, 90.0)]
    monkeypatch.setattr(ocr_engine, "_resolve", lambda found, text: [
        SimpleNamespace(type="ADDRESS", start=0, end=len(val), value=val)])
    ents, *_ = ocr_engine._analyze([line])
    assert [e.type for e in ents] == ["ADDRESS"]


def test_short_original_is_not_found_inside_a_longer_word():
    leak = ocr_engine._original_leak
    assert not leak("إدارة الموارد البشرية", {"بشرية"})          # 'البشرية' is an ordinary word
    assert leak("الاسم بشرية", {"بشرية"})                         # the value itself, as a whole word
    assert leak("الاسم وبشرية", {"بشرية"})                        # with a one-letter prefix
    assert leak("Name Khaled Mansour Ali", {"khaledmansourali"})  # long values: found anywhere
    assert not leak("something else", {"khaledmansourali"})
