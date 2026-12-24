"""Test Set النهائي (25 جملة): كشف + حماية كاملة + استرجاع، على الـpipeline الحقيقي.

المصدر: tests/testset_source_25.txt (الصيغة {TYPE|القيمة}). عدّلي الجمل براحتك، الاختبار بيتبنى منها.
"""
import json
import pathlib
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent / "privacy-engine"
sys.path.insert(0, str(ROOT))
for sub in ("detection", "policy"):
    sys.path.insert(0, str(ROOT / sub))
sys.path.insert(0, str(HERE))

import pipeline                                  # noqa: E402
from detect import detect                        # noqa: E402
from make_testset import parse_source            # noqa: E402

ROWS = parse_source(str(HERE / "testset_source_25.txt"))
NO_ROUNDTRIP = {"CARD", "SECRET", "PASSPORT"}    # الكارت والسر والجواز بيتشالوا نهائياً (مبيرجعوش)
PUBLIC_KEEP = {"URL", "IP"}                      # Phase 2: URL/IP العامة بتفضل زي ما هي (KEEP)


def vals(row):
    return [row["text"][e["start"]:e["end"]] for e in row["entities"] if e["type"] not in PUBLIC_KEEP]


def ids(rows):
    return [r["text"][:30] for r in rows]


def test_has_25_sentences_with_negatives():
    assert len(ROWS) == 25
    assert sum(1 for r in ROWS if not r["entities"]) >= 4


@pytest.mark.parametrize("row", ROWS, ids=ids(ROWS))
def test_detection_covers_every_sensitive_value_and_clean_sentences_stay_clean(row):
    dets = detect(row["text"])
    if not row["entities"]:
        assert dets == [], f"false positive: {[(d.type, d.value) for d in dets]}"
        return
    for e in row["entities"]:
        covered = sum(max(0, min(e["end"], d.end) - max(e["start"], d.start)) for d in dets)
        assert covered >= 0.8 * (e["end"] - e["start"]), f"leak: {e['type']} {row['text'][e['start']:e['end']]!r}"


@pytest.mark.parametrize("row", ROWS, ids=ids(ROWS))
def test_protect_hides_values_and_restores_when_allowed(row):
    r = pipeline.protect(row["text"])
    types = {e["type"] for e in row["entities"]}
    try:
        if "SECRET" in types:                                # الافتراضي BLOCK
            assert r["status"] == "blocked" and r["reason"] == "secret detected"
            for v in vals(row):
                assert v not in json.dumps(r, ensure_ascii=False)
            return
        assert r["status"] == "protected", r
        for v in vals(row):
            assert v not in r["safe_text"]
        if not (types & NO_ROUNDTRIP):
            assert pipeline.restore_text(r["safe_text"], r["session_id"]) == row["text"]
    finally:
        if r.get("session_id"):
            pipeline.close_session(r["session_id"])


def test_same_value_same_token_across_the_whole_session():
    nid = "29801011234567"
    s1 = pipeline.protect(f"الرقم {nid}")
    s2 = pipeline.protect(f"مرة تانية {nid} تمام", session_id=s1["session_id"])
    t1 = s1["safe_text"].split("الرقم ")[1]
    assert t1 in s2["safe_text"]
    pipeline.close_session(s1["session_id"])
