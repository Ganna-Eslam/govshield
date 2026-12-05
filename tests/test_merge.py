import random
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "privacy-engine" / "detection"))

import detect as D
from base import Detection, RegexRecognizer, egypt_nid_ok  # noqa: F401
from merge import merge_detections

NID = "29801011234567"


def det(t, s, e, conf=0.9):
    return Detection(t, s, e, "x" * (e - s), conf)


def spans(out):
    return [(d.type, d.start, d.end) for d in out]


# ---------------- الأولوية ----------------
def test_secret_wins_overlap_and_the_rest_of_the_person_is_kept():
    """الأخطر بيكسب المنطقة المشتركة، بس الجزء اللي برّاها من الاسم لازم يفضل متغطي (مش يتسرّب)."""
    text = "x" * 30
    out = merge_detections([det("PERSON", 0, 20), det("SECRET", 10, 25)], text)
    assert spans(out) == [("PERSON", 0, 10), ("SECRET", 10, 25)]


def test_same_severity_longer_wins_and_the_rest_is_kept():
    text = "x" * 30
    out = merge_detections([det("AAA", 0, 5), det("BBB", 3, 15)], text)
    assert spans(out) == [("AAA", 0, 3), ("BBB", 3, 15)]


def test_fully_covered_detection_disappears():
    text = "x" * 30
    out = merge_detections([det("SECRET", 0, 20), det("PERSON", 5, 10)], text)
    assert spans(out) == [("SECRET", 0, 20)]


def test_same_type_overlap_merges_to_union():
    text = "x" * 30
    out = merge_detections([det("PERSON", 0, 10), det("PERSON", 5, 18)], text)
    assert len(out) == 1 and (out[0].start, out[0].end) == (0, 18)


def test_adjacent_person_merges():
    text = "x" * 30
    out = merge_detections([det("PERSON", 0, 5), det("PERSON", 5, 9)], text)
    assert len(out) == 1 and (out[0].start, out[0].end) == (0, 9)


def test_no_overlap_keeps_all_unchanged():
    text = "x" * 30
    a, b = det("PERSON", 0, 5), det("EMAIL", 10, 20)
    out = merge_detections([a, b], text)
    assert out == [a, b] and out[0] is a


def test_two_pieces_when_the_winner_sits_in_the_middle():
    text = "x" * 30
    out = merge_detections([det("URL", 0, 30), det("EMAIL", 10, 20)], text)
    assert spans(out) == [("URL", 0, 10), ("EMAIL", 10, 20), ("URL", 20, 30)]


def test_whitespace_and_punctuation_only_leftovers_are_dropped():
    text = "abcd -- efgh"
    out = merge_detections([det("PERSON", 0, 12), det("SECRET", 0, 4), det("SECRET", 8, 12)], text)
    assert [(d.type, text[d.start:d.end]) for d in out] == [("SECRET", "abcd"), ("SECRET", "efgh")]


def test_leftover_is_trimmed_of_edge_whitespace_only():
    text = "abcd -- efgh"
    out = merge_detections([det("PERSON", 0, 12), det("SECRET", 8, 12)], text)
    assert [(d.type, text[d.start:d.end]) for d in out] == [("PERSON", "abcd --"), ("SECRET", "efgh")]


# ---------------- الحالات الحقيقية اللي كانت بتسرّب ----------------
def test_name_glued_to_email_keeps_the_name_covered():
    text = "وصل محمد علي@gmail.com النهاردة"
    types = {(d.type, d.value) for d in D.detect(text)}
    assert ("EMAIL", "علي@gmail.com") in types
    assert any(t == "PERSON" and "محمد" in v for t, v in types)       # كان بيفضل ظاهر


def test_url_around_an_email_stays_covered():
    text = "شوف https://portal.gov.eg/?user=ahmed@gmail.com&x=1 دلوقتي"
    covered = "".join(text[d.start:d.end] for d in sorted(D.detect(text), key=lambda d: d.start))
    for part in ("portal.gov.eg", "ahmed@gmail.com", "x=1"):
        assert part in covered, f"{part} left visible"


# ---------------- خصائص عامة (fuzz) ----------------
def test_merge_never_loses_coverage_and_never_overlaps():
    rng = random.Random(2024)
    alphabet = "abc DEF-12 ,.ي"
    types = ["SECRET", "NID", "CARD", "PHONE", "EMAIL", "URL", "PERSON", "IP", "XXX"]
    for _ in range(3000):
        n = rng.randint(5, 40)
        text = "".join(rng.choice(alphabet) for _ in range(n))
        dets = []
        for _ in range(rng.randint(1, 6)):
            s = rng.randint(0, n - 1)
            e = rng.randint(s + 1, n)
            dets.append(Detection(rng.choice(types), s, e, text[s:e], rng.choice([0.6, 0.9, 0.99])))
        out = merge_detections(dets, text)
        out_sorted = sorted(out, key=lambda d: d.start)
        for a, b in zip(out_sorted, out_sorted[1:]):
            assert a.end <= b.start                                     # مفيش تداخل
        covered_out = set()
        for d in out:
            assert d.value == text[d.start:d.end] and d.start < d.end
            covered_out |= set(range(d.start, d.end))
        for d in dets:
            for i in range(d.start, d.end):
                if text[i].isalnum():
                    assert i in covered_out, f"char {i}={text[i]!r} lost from {d.type} in {text!r}"


# ---------------- حروف خفية ----------------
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
