"""Background patterns (guilloche / waves on ID cards) must not make a page look 'unreadable',
while real text the OCR did not read must still be covered."""
import math
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("privacy-engine", os.path.join("privacy-engine", "files")):
    sys.path.insert(0, os.path.join(ROOT, sub))

pytest.importorskip("scipy")
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import ocr_ink  # noqa: E402


def _waves(w=1400, h=880):
    im = Image.new("RGB", (w, h), (214, 232, 241))
    d = ImageDraw.Draw(im)
    for k in range(16):
        y0 = 30 + k * 52
        pts = [(x, y0 + 22 * math.sin(x / 60.0 + k)) for x in range(0, w, 4)]
        d.line(pts, fill=(160, 195, 220), width=3)
    return im


def test_wave_background_alone_is_not_unreadable():
    found = ocr_ink.find_unread(_waves(), [])
    assert found is not None            # not blocked
    area = sum(w * h for _, _, w, h in found)
    assert area < 0.15 * 1400 * 880


def test_unread_strong_text_on_waves_is_still_covered():
    im = _waves()
    font = ImageFont.load_default(size=44)
    ImageDraw.Draw(im).text((300, 400), "SECRET 4417 9923", font=font, fill=(10, 10, 10))
    found = ocr_ink.find_unread(im, [])
    assert found
    assert any(x <= 320 and x + w >= 600 and y <= 420 <= y + h for x, y, w, h in found)


def test_noisy_photo_is_one_box_not_a_page_wide_band():
    import random
    rnd = random.Random(5)
    im = _waves()
    px = im.load()
    for x in range(60, 360):
        for y in range(180, 480):
            v = 140 + rnd.randrange(-60, 60)
            px[x, y] = (v, v - 6, v - 12)
    found = ocr_ink.find_unread(im, [])
    assert found is not None
    assert any(x <= 110 and x + w >= 310 and y <= 230 and y + h >= 430 for x, y, w, h in found)
    assert all(w < 0.6 * 1400 for _, _, w, _ in found)   # no band across the page
