"""Packed, slightly tilted unread lines must be covered line by line, not lost in one tall band."""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("privacy-engine", os.path.join("privacy-engine", "files")):
    sys.path.insert(0, os.path.join(ROOT, sub))

pytest.importorskip("scipy")
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import ocr_ink  # noqa: E402


def _packed(spacing=28, lines=10, tilt=1.5):
    im = Image.new("RGB", (1200, 900), "white")
    d = ImageDraw.Draw(im)
    f = ImageFont.load_default(size=26)
    for i in range(lines):
        d.text((100, 100 + i * spacing), "unreadable photo line %d the quick brown fox" % i, font=f, fill=(60, 60, 60))
    return im.rotate(tilt, fillcolor="white", resample=Image.BICUBIC)


def test_packed_tilted_lines_are_covered_one_box_per_line():
    found = ocr_ink.find_unread(_packed(), [], 1.0)
    assert found, "unread text must not be dropped"
    assert len(found) >= 8
    assert all(h < 60 for _, _, _, h in found), "no tall box over several lines"


def test_every_line_has_a_cover():
    found = ocr_ink.find_unread(_packed(), [], 1.0)
    for i in range(10):
        y = 100 + i * 28 + 14
        assert any(y0 <= y <= y0 + h and x <= 300 <= x + w for x, y0, w, h in found), f"line {i} not covered"


def test_split_band_keeps_the_cut_row_in_both_halves():
    import numpy as np
    prof = np.array([9] * 40 + [1] + [9] * 40)
    bands = ocr_ink._split_band(prof, 0, 80, 50)
    assert len(bands) >= 2
    assert bands[0][1] == bands[1][0]


def test_split_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(ocr_ink, "SPLIT_BANDS", False)
    found = ocr_ink.find_unread(_packed(), [], 1.0)
    assert not found or all(h > 60 for _, _, _, h in found)
