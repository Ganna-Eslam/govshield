"""ID card -> text -> masked text -> restored reply."""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("local-service", "privacy-engine", os.path.join("privacy-engine", "files")):
    sys.path.insert(0, os.path.join(ROOT, sub))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import card_text  # noqa: E402
import file_protect  # noqa: E402
import ocr_engine  # noqa: E402

FONT_PATHS = ["C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"]
FONT = next((p for p in FONT_PATHS if os.path.exists(p)), None)
pytestmark = pytest.mark.skipif(FONT is None, reason="no TrueType font")

NID = "29901011234567"


@pytest.fixture
def card(tmp_path):
    ok, why = ocr_engine.ocr_ready()
    if not ok:
        pytest.skip(why)
    img = Image.new("RGB", (1000, 500), (220, 232, 240))
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FONT, 38)
    d.text((60, 120), "Name: Ahmed Hassan Mohamed", fill="black", font=f)
    d.text((60, 220), "National ID: " + NID, fill="black", font=f)
    d.text((60, 320), "Phone: 01012345678", fill="black", font=f)
    path = str(tmp_path / "card.png")
    img.save(path)
    return path


def test_card_becomes_text_with_the_important_data(card):
    text = card_text.card_to_text(card)
    assert NID in text and "01012345678" in text
    assert "important data" in text and "NID:" in text


def test_masked_text_has_no_real_value_and_the_reply_is_restored(card):
    text = card_text.card_to_text(card)
    res = file_protect.protect_file_bytes(text.encode(), "text/plain", "token", "card.txt")
    masked = res["bytes"].decode()
    assert NID not in masked and "01012345678" not in masked
    assert NID in res["mapping"].values()
    token = next(t for t, v in res["mapping"].items() if v == NID)
    assert token in masked
    assert NID in card_text.restore("Your ID is " + token, res["mapping"])


def test_a_blank_picture_is_refused_not_written(tmp_path):
    ok, why = ocr_engine.ocr_ready()
    if not ok:
        pytest.skip(why)
    path = str(tmp_path / "blank.png")
    Image.new("RGB", (600, 400), "white").save(path)
    with pytest.raises(ocr_engine.OcrBlocked):
        card_text.card_to_text(path)


# ---- the leak found in review: OCR-misread values must not pass the text masker unchanged
def test_misread_phone_and_long_number_do_not_survive_the_text_path():
    raw = "Phone: O1O 1234 5678\nCard: 4111 1111 1111 1112\nName: Ahmed Hassan"
    safe = card_text.safe_text(raw)
    res = file_protect.protect_file_bytes(
        ("important data\n" + safe).encode(), "text/plain", "token", "card.txt")
    masked = res["bytes"].decode()
    for leaked in ("1234 5678", "4111 1111 1111 1112"):
        assert leaked not in masked
    card_text.verify_masked(masked)                 # must not raise


def test_important_data_does_not_list_uncheckable_numbers():
    safe = card_text.safe_text("Card: 4111 1111 1111 1112")
    assert all("LONG_NUMBER" not in f for f in card_text._fields(safe))
    assert "4111" not in "\n".join(card_text._fields(safe))


def test_verify_masked_refuses_a_value_left_readable():
    with pytest.raises(ocr_engine.OcrBlocked):
        card_text.verify_masked("call me on 01012345678")
