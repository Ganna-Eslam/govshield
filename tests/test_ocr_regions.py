import sys, pathlib
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "privacy-engine"
for sub in ("files", "detection", "policy"):
    sys.path.insert(0, str(ROOT / sub))

from PIL import Image
from ocr_regions import (Word, Region, ImageBlocked, build_text, regions_from_words,
                         redact_image, mask_image)
from policy_engine import Policy

NID = "29801011234567"


def W(text, left, top=10, line=0, w=None):
    return Word(text, left, top, w or 10 * len(text), 20, line)


def test_build_text_spans():
    ws = [W("a", 0), W("bb", 20), W("c", 0, 40, line=1)]
    text, spans = build_text(ws)
    assert text == "a bb\nc"
    assert [text[s:e] for s, e in spans] == ["a", "bb", "c"]


def test_regions_cover_only_sensitive_words_and_carry_no_values():
    ws = [W("رقمي", 200), W(NID, 100, w=140), W("وموبايلي", 20), W("01012345678", 300, w=110)]
    regs = regions_from_words(ws, pad=2)
    assert {r.type for r in regs} == {"NID", "PHONE"}
    nid = next(r for r in regs if r.type == "NID")
    assert (nid.left, nid.top, nid.width, nid.height) == (98, 8, 144, 24)
    assert not any(hasattr(r, "value") for r in regs)


def test_phone_split_across_words():
    ws = [W("010", 0), W("1234", 40), W("5678", 90), W("شكرا", 150)]
    regs = regions_from_words(ws, pad=0)
    assert len(regs) == 1 and regs[0].type == "PHONE"
    assert (regs[0].left, regs[0].width) == (0, 90 + 40 - 0)


def test_name_split_across_two_lines_gives_two_boxes():
    ws = [W("اسمه", 0), W("احمد", 50), W("محمد", 0, 40, line=1)]
    regs = [r for r in regions_from_words(ws, pad=0) if r.type == "PERSON"]
    assert len(regs) == 2 and {r.top for r in regs} == {10, 40}


def test_secret_blocks_image():
    ws = [W("password:", 0), W("hunter2", 100)]
    with pytest.raises(ImageBlocked) as e:
        regions_from_words(ws)
    assert "hunter2" not in str(e.value)


def test_secret_redact_policy_covers_it():
    pol = Policy.from_json({"types": {"SECRET": "REDACT"}})
    regs = regions_from_words([W("password:", 0), W("hunter2", 100)], policy=pol)
    assert regs and regs[0].type == "SECRET"


def test_keep_public_value_not_boxed():
    pol = Policy.from_json({"allow_values": {"LANDLINE": ["0227951234"]}})
    assert regions_from_words([W("0227951234", 0)], policy=pol) == []


def test_redact_image_blacks_out_region_only_and_strips_metadata(tmp_path):
    src, dst = tmp_path / "a.jpg", tmp_path / "m.png"
    im = Image.new("RGB", (120, 60), (200, 100, 50))
    exif = im.getexif(); exif[270] = "secret description"
    im.save(src, exif=exif)
    redact_image(src, dst, [Region("NID", 10, 10, 50, 20)])
    out = Image.open(dst).convert("RGB")
    assert out.getpixel((20, 15)) == (0, 0, 0)
    assert out.getpixel((100, 50)) == (200, 100, 50)
    assert not Image.open(dst).getexif()
    with pytest.raises(ValueError):
        redact_image(src, tmp_path / "m.jpg", [])


def test_mask_image_end_to_end_with_fake_ocr(tmp_path):
    src, dst = tmp_path / "a.png", tmp_path / "m.png"
    Image.new("RGB", (400, 60), (255, 255, 255)).save(src)
    words = [W("رقمي", 300), W(NID, 100, w=140)]

    def fake_ocr(path):                      # الصورة الناتجة: الـOCR مبيشوفش حاجة تاني
        return words if str(path) == str(src) else [W("رقمي", 300)]

    res = mask_image(src, dst, ocr=fake_ocr)
    assert res["regions"] == 1 and res["types"] == ["NID"] and res["warning"] is None
    assert Image.open(dst).convert("RGB").getpixel((150, 20)) == (0, 0, 0)


def test_mask_image_rejects_when_still_readable(tmp_path):
    src, dst = tmp_path / "a.png", tmp_path / "m.png"
    Image.new("RGB", (400, 60), (255, 255, 255)).save(src)
    words = [W(NID, 100, w=140)]
    with pytest.raises(ImageBlocked):
        mask_image(src, dst, ocr=lambda p: words)         # الـOCR لسه شايف الرقم
    assert not dst.exists()


def test_no_text_gives_warning(tmp_path):
    src, dst = tmp_path / "a.png", tmp_path / "m.png"
    Image.new("RGB", (50, 50)).save(src)
    assert mask_image(src, dst, ocr=lambda p: [])["warning"]
