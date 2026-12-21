"""OCR preprocessing: deskew, light flattening, mapping boxes back to the original, and the
token default. Synthetic pages only."""
import os
import sys

import pytest

os.environ.setdefault("GOVSHIELD_NER_MODEL", "none")
os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("privacy-engine", os.path.join("privacy-engine", "files")):
    sys.path.insert(0, os.path.join(ROOT, sub))

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import ocr_engine  # noqa: E402
import ocr_preprocess  # noqa: E402

needs_ocr = pytest.mark.skipif(not ocr_engine.ocr_ready()[0], reason="Tesseract with ara+eng is not installed")

LINES = ["Employee record review", "Phone: 01012345678", "Email: khaled.ali@example.com",
         "Please send the report by Friday"]


def _page(lines=LINES, size=40, w=1200):
    font = ImageFont.load_default(size=size)
    img = Image.new("RGB", (w, 80 + len(lines) * (size + 44)), "white")
    d = ImageDraw.Draw(img)
    for i, t in enumerate(lines):
        d.text((60, 50 + i * (size + 44)), t, font=font, fill="black")
    return img


def _ink_box(img):
    g = np.asarray(img.convert("L")) < 128
    ys, xs = np.where(g)
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def test_clean_page_gets_no_extra_steps():
    prep = ocr_preprocess.prepare(_page())
    assert not (set(prep.report) & {"deskew_deg", "flattened", "denoised", "clahe"})
    assert not prep.rotated and prep.scale == 1.0


def test_tilt_is_measured():
    for angle in (4, -6):
        img = _page().rotate(angle, expand=True, fillcolor="white")
        got = ocr_preprocess.prepare(img).report.get("deskew_deg")
        assert got is not None and abs(got + angle) <= 0.6, (angle, got)


def test_boxes_only_grow_when_mapped_back():
    img = _page().rotate(5, expand=True, fillcolor="white")
    prep = ocr_preprocess.prepare(img)
    assert prep.rotated
    rect = (300, 200, 420, 240)                       # a box on the original picture
    corners = np.array([[rect[0], rect[1], 1], [rect[2], rect[1], 1],
                        [rect[0], rect[3], 1], [rect[2], rect[3], 1]], float).T
    x, y = (prep.matrix @ corners)[:2]                 # the same box on the OCR copy
    l, t, w, h = prep.to_original(x.min(), y.min(), x.max() - x.min(), y.max() - y.min(), img.size)
    assert l <= rect[0] + 1 and t <= rect[1] + 1 and l + w >= rect[2] - 1 and t + h >= rect[3] - 1


def test_basic_mode_is_autocontrast_and_resize_only(monkeypatch):
    monkeypatch.setattr(ocr_preprocess, "MODE", "basic")
    img = _page().resize((600, 400)).rotate(5, expand=True, fillcolor="white")
    prep = ocr_preprocess.prepare(img)
    assert prep.report == {} and not prep.rotated and prep.scale > 1.0


def test_a_failing_step_falls_back_to_basic(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("odd picture")
    monkeypatch.setattr(ocr_preprocess, "estimate_skew", boom)
    prep = ocr_preprocess.prepare(_page())
    assert prep.report == {} and prep.gray.size == _page().size


def test_uneven_light_is_flattened():
    img = _page()
    a = np.asarray(img).astype(np.float32)
    shade = np.linspace(1.0, 0.45, a.shape[1], dtype=np.float32)[None, :, None]
    shaded = Image.fromarray((a * shade).astype(np.uint8))
    prep = ocr_preprocess.prepare(shaded)
    assert prep.report.get("flattened", 0) > ocr_preprocess.UNEVEN_LIGHT
    flat = np.asarray(prep.gray)
    assert abs(float(flat[:, :200].mean()) - float(flat[:, -200:].mean())) < 15   # both ends equally bright


@needs_ocr
def test_tilted_word_box_lands_on_the_word():
    page = Image.new("RGB", (1200, 300), "white")
    ImageDraw.Draw(page).text((80, 120), "01012345678", font=ImageFont.load_default(size=56), fill="black")
    img = page.rotate(5, expand=True, fillcolor="white")
    truth = _ink_box(img)
    words = [w for ln in ocr_engine._ocr_words(img, "gray_psm3") for w in ln]
    hit = [w for w in words if sum(c.isdigit() for c in w.text) >= 8]
    assert hit, "the number was not read on the tilted page"
    box = (hit[0].left, hit[0].top, hit[0].left + hit[0].width, hit[0].top + hit[0].height)
    assert _iou(box, truth) > 0.6 and box[0] <= truth[0] + 5 and box[2] >= truth[2] - 5


@needs_ocr
def test_tilted_page_is_protected_and_keeps_its_size(tmp):
    src, dst = os.path.join(tmp, "tilt.png"), os.path.join(tmp, "tilt.masked.png")
    _page().rotate(6, expand=True, fillcolor="white").save(src)
    r = ocr_engine.protect_file(src, dst, "token", ocr_engine.ImageVault())
    assert Image.open(dst).size == Image.open(src).size
    values = set(r["mapping"].values())
    assert "01012345678" in values and "khaled.ali@example.com" in values
    out = Image.open(dst).convert("RGB")
    text = " ".join(ocr_engine._build_text(ocr_engine._ocr_words(out, k)) for k in ocr_engine.PASSES)
    assert "01012345678" not in text.replace(" ", "") and "khaled.ali" not in text


@needs_ocr
def test_shadowed_page_is_protected(tmp):
    a = np.asarray(_page()).astype(np.float32)
    shade = np.linspace(1.0, 0.45, a.shape[1], dtype=np.float32)[None, :, None]
    src, dst = os.path.join(tmp, "shade.png"), os.path.join(tmp, "shade.masked.png")
    Image.fromarray((a * shade).astype(np.uint8)).save(src)
    r = ocr_engine.protect_file(src, dst, "token", ocr_engine.ImageVault())
    assert "01012345678" in set(r["mapping"].values())
