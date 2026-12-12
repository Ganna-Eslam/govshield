import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "privacy-engine"))

import pipeline  # noqa: E402,F401  (adds the engine folders to sys.path)
from detect import detect  # noqa: E402


def found(text):
    return {(d.type, d.value) for d in detect(text)}


def test_cvv_and_expiry_next_to_a_card_english():
    f = found("card 4111 1111 1111 1111 exp 12/28 cvv 123")
    assert ("CARD_CVV", "123") in f and ("CARD_EXPIRY", "12/28") in f


def test_cvv_and_expiry_arabic_words():
    f = found("\u062a\u0627\u0631\u064a\u062e \u0627\u0644\u0627\u0646\u062a\u0647\u0627\u0621 09/2027 \u0648\u0643\u0648\u062f \u0627\u0644\u0627\u0645\u0627\u0646 4567")
    assert ("CARD_EXPIRY", "09/2027") in f and ("CARD_CVV", "4567") in f


def test_date_of_birth_english_and_arabic():
    assert ("DOB", "12/05/1990") in found("born 12/05/1990, passport")
    assert ("DOB", "05/12/1990") in found("\u062a\u0627\u0631\u064a\u062e \u0627\u0644\u0645\u064a\u0644\u0627\u062f 05/12/1990")


def test_plain_text_is_not_touched():
    for t in ["the cvv is on the back of the card", "exp 5 items sold", "invoice date 12/05/1990",
              "expires soon", "adobe 12/05/1990", "meeting 12/05"]:
        types = {k for k, _ in found(t)}
        assert not (types & {"CARD_CVV", "CARD_EXPIRY", "DOB"}), t


def test_protect_removes_cvv_and_expiry_and_tokenizes_dob():
    r = pipeline.protect_verbose("card 4111 1111 1111 1111 exp 12/28 cvv 123 born 12/05/1990 ok")
    if r.get("session_id"):
        pipeline.close_session(r["session_id"])
    assert r["status"] == "protected"
    s = r["safe_text"]
    assert "exp [[REDACTED_CARD_EXPIRY]]" in s and "cvv [[REDACTED_CARD_CVV]]" in s
    assert "[[REDACTED_CARD]]" in s and "12/28" not in s and "12/05/1990" not in s
    assert "[[DOB_" in s


def test_cvv_that_looks_like_other_text_does_not_block_the_message():
    r = pipeline.protect_verbose("cvv 123 and the room number is 123 and again 123")
    if r.get("session_id"):
        pipeline.close_session(r["session_id"])
    assert r["status"] == "protected"
