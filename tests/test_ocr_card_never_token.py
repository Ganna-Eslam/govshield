"""A card, its CVV and its expiry read from a picture are never given a token (a token
comes back in the reply); they stay black boxes. Names, phones and the like still can.

Run from the repo root:  py -m pytest tests/test_ocr_card_never_token.py -q
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = os.path.join(BASE, "privacy-engine", "files")
if FILES not in sys.path:
    sys.path.insert(0, FILES)

from ocr_engine import Entity, Word, _value_ok  # noqa: E402
from ocr_rules import NEVER_TOKEN, TOKENIZABLE  # noqa: E402


def _w():
    return [Word("x", 0, 0, 10, 10, 99.0)]


def test_card_cvv_expiry_are_never_tokenised():
    for t in ("CARD", "CARD_CVV", "CARD_EXPIRY"):
        assert t in NEVER_TOKEN
        assert t not in TOKENIZABLE
    # a perfectly valid card number (passes Luhn) still must not get a token
    assert not _value_ok(Entity("CARD", "4111 1111 1111 1111", _w()))


def test_phone_and_nid_can_still_be_tokenised():
    assert _value_ok(Entity("PHONE", "01012345678", _w()))
    assert _value_ok(Entity("NID", "29901011234567", _w()))
