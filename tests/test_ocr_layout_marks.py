"""Section rules, bullets and dashes on a CV-like page must not be blacked out."""
import os
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("privacy-engine", "privacy-engine/files", "privacy-engine/detection"):
    sys.path.insert(0, os.path.join(ROOT, sub))

import ocr_engine  # noqa: E402


def _page():
    img = Image.new("RGB", (1650, 1400), "white")
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=30)
    y = 60
    for head in ("SKILLS", "CERTIFICATIONS", "LANGUAGES"):
        d.text((120, y), head, font=font, fill="black")
        d.line((110, y + 45, 1540, y + 45), fill="black", width=3)
        y += 90
        for _ in range(3):
            d.ellipse((125, y + 12, 137, y + 24), fill="black")
            d.text((165, y), "Covered supervised learning and model evaluation with Python.",
                   font=font, fill="black")
            y += 55
        y += 40
    return img


def test_rules_and_bullets_are_left_alone():
    img = _page()
    out, types = ocr_engine.protect_image_obj(img, "redact")
    assert ImageChops.difference(img, out.convert("RGB")).getbbox() is None, types


def test_a_tall_stroke_is_not_taken_for_a_bullet():
    img = Image.new("RGB", (1000, 200), "white")
    ImageDraw.Draw(img).rectangle((100, 50, 106, 80), fill="black")
    assert not ocr_engine._is_solid_mark(img, ocr_engine.Word("1", 98, 48, 12, 36, 10.0))
