import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "privacy-engine" / "detection"))

import detect as D
from base import Detection, RegexRecognizer, egypt_nid_ok
from merge import merge_detections

NID = "29801011234567"


def det(t, s, e, conf=0.9):
    return Detection(t, s, e, "x" * (e - s), conf)


def test_secret_beats_person_even_if_person_is_longer():
    text = "x" * 30
    out = merge_detections([det("PERSON", 0, 20), det("SECRET", 10, 25)], text)
    assert [d.type for d in out] == ["SECRET"]


def test_same_severity_longer_wins():
    text = "x" * 30
    out = merge_detections([det("AAA", 0, 5), det("BBB", 3, 15)], text)
    assert [d.type for d in out] == ["BBB"]


def test_same_type_overlap_merges_to_union():
    text = "x" * 30
    out = merge_detections([det("PERSON", 0, 10), det("PERSON", 5, 18)], text)
    assert len(out) == 1 and (out[0].start, out[0].end) == (0, 18)


def test_adjacent_person_merges():
    text = "x" * 30
    out = merge_detections([det("PERSON", 0, 5), det("PERSON", 5, 9)], text)
    assert len(out) == 1 and (out[0].start, out[0].end) == (0, 9)


def test_no_overlap_keeps_all():
    text = "x" * 30
    out = merge_detections([det("PERSON", 0, 5), det("EMAIL", 10, 20)], text)
    assert len(out) == 2


def test_zero_width_nid_detected_end_to_end(monkeypatch):
    nid_rec = RegexRecognizer("NID", r"(?<!\d)[23](?:[\s\-]?\d){13}(?!\d)",
                              pack="core", validator=egypt_nid_ok, confidence=0.9)
    monkeypatch.setattr(D, "REGISTRY", [nid_rec])
    poisoned = "\u200b".join(NID)
    text = f"الرقم {poisoned} تمام"
    out = D.detect(text)
    assert len(out) == 1 and out[0].type == "NID"
    assert out[0].value == poisoned                      # الموضع اتمسك في الأصل
    assert text[:out[0].start] + text[out[0].end:] == "الرقم  تمام"