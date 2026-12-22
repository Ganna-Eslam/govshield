"""A national ID typed with a digit missing or too many is still masked as an ID."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "privacy-engine"))
for sub in ("detection", "masking", "validation", "vault", "policy"):
    sys.path.insert(0, os.path.join(HERE, "..", "privacy-engine", sub))

import pipeline  # noqa: E402
from detect import detect  # noqa: E402

GOOD = "29901011234567"          # 14 digits, a real-looking date and governorate


def _nids(text):
    return [(d.value, d.confidence) for d in detect(text) if d.type == "NID"]


def test_the_valid_number_is_unchanged():
    assert _nids("رقمي القومي " + GOOD) == [(GOOD, 0.99)]


def test_a_missing_digit_is_still_an_id():
    got = _nids("رقمي القومي " + GOOD[:-1])             # 13 digits
    assert [v for v, _ in got] == [GOOD[:-1]]
    assert got[0][1] < 0.99                              # a guess, and marked as one
    got = _nids("رقمي القومي " + GOOD[:5] + GOOD[6:])   # a digit missing in the middle
    assert len(got) == 1


def test_one_digit_too_many_is_still_an_id():
    got = _nids("my id " + GOOD + "8")                   # 15 digits
    assert [v for v, _ in got] == [GOOD + "8"]


def test_a_spaced_number_with_a_missing_digit():
    assert len(_nids("2 99 01 01 12345 6")) == 1          # 13 digits with spaces


def test_other_numbers_are_left_alone():
    assert _nids("order 123456789012") == []              # 12 digits, starts with 1
    assert _nids("call 01012345678") == []                # a phone
    assert _nids("total 2990101123") == []                # 10 digits


def test_a_card_number_is_not_taken_for_an_id():
    # 15 digits, passes the card check: the card rules own it
    assert _nids("amex 378282246310005") == []


def test_the_whole_message_is_masked_and_restored():
    sid = pipeline.new_session()
    try:
        r = pipeline.protect("رقمي القومي " + GOOD[:-1], session_id=sid,
                             policy=pipeline.get_policy(), return_mapping=True)
        assert r["status"] == "protected"
        assert GOOD[:-1] not in r["safe_text"]
        assert "[[NID_" in r["safe_text"]
        assert pipeline.restore_text(r["safe_text"], sid) == "رقمي القومي " + GOOD[:-1]
    finally:
        pipeline.close_session(sid)
