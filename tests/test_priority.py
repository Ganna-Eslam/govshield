import sys, pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "privacy-engine" / "detection"))

from base import Detection, luhn_ok
from egypt_detectors import nid_ok
from merge import merge_detections


def test_nid_beats_card_when_luhn_passes_by_chance():
    """رقم قومي 14 رقم بيعدّي Luhn بالصدفة (حوالي 10%) لازم يفضل NID، مش CARD اللي مبيترجعش."""
    raw = next(r for r in (f"29801011{12:02d}{n:04d}" for n in range(10000)) if luhn_ok(r) and nid_ok(r))
    assert len(raw) == 14
    spaced = " ".join([raw[0:4], raw[4:8], raw[8:12], raw[12:14]])
    card = Detection("CARD", 0, len(spaced), spaced, 0.99)
    nid = Detection("NID", 0, len(spaced), spaced, 0.99)
    assert [d.type for d in merge_detections([card, nid], spaced)] == ["NID"]
    assert [d.type for d in merge_detections([nid, card], spaced)] == ["NID"]


def test_iban_not_stolen_by_nid_shaped_substring():
    """جزء من الـIBAN (14 رقم متتالية) شكله رقم قومي: الـIBAN الأطول لازم يكسب."""
    from egypt_detectors import NID
    from base import RegexRecognizer, iban_ok
    iban = "EG21 7147 8596 9691 5579 2499 1251 3"
    assert iban_ok(iban)
    rec = RegexRecognizer("IBAN", r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b",
                          pack="finance", validator=iban_ok, require_valid=True)
    text = f"حسابي {iban} تمام"
    found = rec.find(text, text) + NID.find(text, text)
    assert any(d.type == "NID" for d in found)                   # الشبهة موجودة فعلاً
    assert [d.type for d in merge_detections(found, text)] == ["IBAN"]
