import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "privacy-engine"))

import pipeline  # noqa: E402

FP = "\u0648\u0648\u0627"


def _fake(monkeypatch, value, vtype="PERSON"):
    vmod = sys.modules["validate"]
    real = vmod.detect
    calls = {"n": 0}

    def fake(text):
        calls["n"] += 1
        if calls["n"] >= 2 and value in text:
            return [NS(type=vtype, value=value, start=text.index(value),
                       end=text.index(value) + len(value), confidence=0.5)]
        return real(text)

    monkeypatch.setattr(vmod, "detect", fake)
    monkeypatch.setattr(pipeline, "detect", fake)


def _run(text):
    r = pipeline.protect_verbose(text)
    if r.get("session_id"):
        pipeline.close_session(r["session_id"])
    return r


def test_leftover_is_covered_instead_of_blocking_the_message(monkeypatch):
    _fake(monkeypatch, "LEFTOVER")
    r = _run("hello LEFTOVER world")
    assert r["status"] == "protected"
    assert "LEFTOVER" not in r["safe_text"] and "[[REDACTED_PERSON]]" in r["safe_text"]


def test_known_false_positive_is_ignored_and_text_kept(monkeypatch):
    _fake(monkeypatch, FP)
    r = _run("hello " + FP + "tsab world")
    assert r["status"] == "protected" and FP + "tsab" in r["safe_text"]


def test_leftover_that_cannot_be_covered_still_blocks(monkeypatch):
    vmod = sys.modules["validate"]
    n = {"c": 0}

    def fake(text):
        n["c"] += 1
        return [NS(type="PERSON", value="NOT-IN-TEXT", start=0, end=1, confidence=0.5)] if n["c"] >= 2 else []

    monkeypatch.setattr(vmod, "detect", fake)
    monkeypatch.setattr(pipeline, "detect", fake)
    r = _run("plain text")
    assert r["status"] == "blocked" and r["reason"] == "sensitive pattern still present"


def test_cover_never_touches_tokens():
    tok = "[[PHONE_0123456789AB]]"
    assert pipeline._cover("A1 " + tok + " A1", "A1", "[[R]]") == "[[R]] " + tok + " [[R]]"
    assert pipeline._cover("x " + tok, "PHONE", "[[R]]") == "x " + tok
