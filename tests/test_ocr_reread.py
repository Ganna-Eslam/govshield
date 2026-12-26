"""Ink no OCR pass read is read again alone: harmless known words (field labels, jobs, cities) stay
visible, anything else stays covered. Synthetic data only."""
import os
import sys

import pytest

os.environ.setdefault("GOVSHIELD_NER_MODEL", "none")
os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("files", "detection", "masking", "validation", "policy", "vault"):
    sys.path.insert(0, os.path.join(BASE, "privacy-engine", sub))

from PIL import Image, ImageDraw, ImageFont, ImageOps  # noqa: E402
import ocr_engine  # noqa: E402

FONT_PATHS = [os.environ.get("GOVSHIELD_TEST_FONT", ""),
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/tahoma.ttf"]
FONT = next((p for p in FONT_PATHS if p and os.path.exists(p)), None)

try:
    from PIL import features
    RAQM = features.check("raqm")
except Exception:                                   # pragma: no cover
    RAQM = False

pytestmark = pytest.mark.skipif(not FONT or not RAQM, reason="needs a font and Pillow with raqm")


def _box(text, size=28):
    im = Image.new("RGB", (700, 120), "white")
    ImageDraw.Draw(im).text((40, 30), text, font=ImageFont.truetype(FONT, size), fill="black",
                            direction="rtl" if any("\u0600" < c < "\u06ff" for c in text) else None)
    bb = ImageOps.invert(im.convert("L")).getbbox()
    return im, (bb[0], bb[1], bb[2] - bb[0], bb[3] - bb[1])


def _harmless(text):
    pt = ocr_engine._configure()
    im, b = _box(text)
    return ocr_engine._harmless_box(pt, im, *b)


def test_field_label_is_harmless():
    assert _harmless("الوظيفة:")


def test_a_name_stays_covered():
    assert not _harmless("منى سمير")


def test_an_email_stays_covered():
    assert not _harmless("mona.samir@example.com")


def test_switch_off(monkeypatch):
    monkeypatch.setattr(ocr_engine, "REREAD_UNREAD", False)
    boxes = [(1, 2, 3, 4)]
    assert ocr_engine._reread_unread(None, boxes) == boxes
