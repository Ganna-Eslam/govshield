"""ID cards: patterns, noise and the portrait are removed before the OCR reads the card."""
import math
import os
import random
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("privacy-engine", os.path.join("privacy-engine", "files")):
    sys.path.insert(0, os.path.join(ROOT, sub))

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import id_card  # noqa: E402
import ocr_engine  # noqa: E402

FONT_PATHS = ["C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"]
FONT = next((p for p in FONT_PATHS if os.path.exists(p)), None)
pytestmark = pytest.mark.skipif(FONT is None, reason="no TrueType font")

PHOTO = (60, 150, 360, 520)


def _card(with_photo=True):
    rnd = random.Random(7)
    img = Image.new("RGB", (1000, 630), (214, 232, 240))
    d = ImageDraw.Draw(img)
    for k in range(14):
        d.line([(x, 40 + k * 42 + 18 * math.sin(x / 38.0 + k)) for x in range(0, 1000, 6)],
               fill=(170, 200, 218), width=2)
    if with_photo:
        px = img.load()
        for x in range(PHOTO[0], PHOTO[2]):
            for y in range(PHOTO[1], PHOTO[3]):
                v = 140 + rnd.randrange(-40, 40)
                px[x, y] = (v, v - 6, v - 12)
    f = ImageFont.truetype(FONT, 34)
    d.text((400, 160), "Name: Ahmed Hassan Mohamed", fill=(10, 10, 10), font=f)
    d.text((400, 400), "National ID: 29901011234567", fill=(10, 10, 10), font=f)
    return img


def test_clean_card_removes_pattern_and_portrait():
    out, portraits = id_card.clean_card(_card(), want_photos=True)
    assert len(portraits) == 1
    a = np.asarray(out.convert("L"), dtype=float)
    s = out.width / 1000.0
    x0, y0, x1, y1 = [int(v * s) for v in PHOTO]
    inner = a[y0 + 30:y1 - 30, x0 + 30:x1 - 30]
    assert inner.std() < 2, "the portrait must be one flat box, nothing of the face survives"
    right = a[int(40 * s):int(130 * s), int(380 * s):]          # only the waves used to be here
    assert right.mean() > 250, "background pattern must be gone"


def test_card_without_portrait_keeps_text_and_is_clean():
    out, portraits = id_card.clean_card(_card(with_photo=False), want_photos=True)
    assert len(portraits) == 0
    a = np.asarray(out.convert("L"), dtype=float)
    assert (a < 128).mean() > 0.005                             # the text is still there
    assert ((a > 200) | (a < 60)).mean() > 0.97                  # black on white, nothing faint left


def test_protect_card_tokenises_id_and_never_keeps_the_portrait():
    vault = ocr_engine.ImageVault()
    out, types = ocr_engine.protect_image_obj(_card(), "token", vault)
    assert "29901011234567" in vault.mapping.values()
    a = np.asarray(out.convert("L"), dtype=float)
    s = out.width / 1000.0
    x0, y0, x1, y1 = [int(v * s) for v in PHOTO]
    assert a[y0 + 30:y1 - 30, x0 + 30:x1 - 30].std() < 2


def test_clean_mode_off_leaves_the_picture_alone(monkeypatch):
    monkeypatch.setattr(id_card, "MODE", "off")
    img = _card(with_photo=False)
    called = []
    monkeypatch.setattr(id_card, "clean_card", lambda *a, **k: called.append(1))
    # With the cleaning off a patterned card may be refused (the waves are unread ink); what
    # this test pins is that the cleaner is never called.
    for _ in range(2):
        try:
            ocr_engine.protect_image_obj(img, "token", ocr_engine.ImageVault())
        except ocr_engine.OcrBlocked:
            pass
    assert not called
