"""Orientation, deskew and thresholds: a turned or tilted picture must be read like an upright one."""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in (os.path.join("privacy-engine", "files"), "privacy-engine"):
    sys.path.insert(0, os.path.join(ROOT, sub))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import ocr_engine  # noqa: E402
import ocr_preprocess  # noqa: E402

FONT_PATHS = ["C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"]
FONT = next((p for p in FONT_PATHS if os.path.exists(p)), None)
pytestmark = pytest.mark.skipif(FONT is None, reason="no TrueType font")

LINES = ["Name: Ahmed Hassan Mohamed", "National ID: 29901011234567",
         "Phone: 01012345678", "Email: ahmed.hassan@example.com", "Address: 12 Tahrir Street Cairo"]


def _page():
    img = Image.new("RGB", (1100, 520), (255, 255, 255))
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FONT, 36)
    for i, t in enumerate(LINES):
        d.text((60, 50 + i * 80), t, fill=(0, 0, 0), font=f)
    return img


def _ready():
    ok, _ = ocr_engine.ocr_ready()
    return ok


needs_ocr = pytest.mark.skipif(not _ready(), reason="Tesseract not available")


def test_otsu_separates_ink_and_paper():
    g = _page().convert("L")
    t = ocr_preprocess.otsu_threshold(g)
    assert 10 < t < 250
    b = ocr_preprocess.binarize(g)
    h = b.histogram()
    assert sum(h[1:255]) == 0


@pytest.mark.parametrize("angle", [3.0, -4.0, 6.0])
def test_skew_is_estimated(angle):
    pytest.importorskip("numpy")
    tilted = _page().rotate(angle, expand=True, fillcolor=(255, 255, 255), resample=Image.BICUBIC)
    est = ocr_preprocess._skew_angle(tilted)
    assert abs(est + angle) < 1.0, "the correction must undo the tilt"


def test_straight_picture_is_untouched():
    pytest.importorskip("numpy")
    assert ocr_preprocess._skew_angle(_page()) == 0.0


@needs_ocr
@pytest.mark.parametrize("turn", [90, 180, 270])
def test_turned_picture_is_made_upright(turn):
    sideways = _page().rotate(turn, expand=True)
    fixed = ocr_preprocess.fix_orientation(sideways)
    lines = ocr_engine._ocr_words(fixed, "gray_psm3")
    text = " ".join(w.text for ln in lines for w in ln)
    assert "29901011234567" in text.replace(" ", "")


@needs_ocr
@pytest.mark.parametrize("turn", [90, 180, 270])
def test_turned_picture_gets_tokens_not_just_black_boxes(turn):
    vault = ocr_engine.ImageVault()
    out, types = ocr_engine.protect_image_obj(_page().rotate(turn, expand=True), "token", vault)
    assert any(k.startswith("[[PHONE") or k.startswith("[[NATIONAL") or k.startswith("[[EMAIL")
               for k in vault.mapping), "a sideways picture must now produce real tokens"


def test_switch_off_returns_the_same_object(monkeypatch):
    monkeypatch.setattr(ocr_preprocess, "MODE", "off")
    img = _page()
    assert ocr_preprocess.normalize(img) is img


def test_a_solid_shape_is_not_taken_for_a_shadow():
    img = Image.new("L", (560, 224), 255)
    img.paste(80, (56, 56, 222, 167))
    assert not ocr_preprocess._uneven_light(img)
    assert ocr_preprocess.binarize(img).getpixel((139, 111)) == 0     # still filled


def test_a_gradient_is_still_uneven_light():
    img = Image.linear_gradient("L").rotate(90).resize((640, 480)).point(lambda p: 100 + p * 155 // 255)
    assert ocr_preprocess._uneven_light(img)
