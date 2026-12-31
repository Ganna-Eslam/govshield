"""Video tab: masking of the reviewed text, and the tab in the real app with a fake transcription."""
import pathlib

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

import video_tab

APP = str(pathlib.Path(__file__).resolve().parents[1] / "app.py")
SEGMENTS = [
    {"start": 0.0, "end": 3.0, "source": "speech", "text": "تواصل معايا", "low_confidence": False},
    {"start": 65.0, "end": 70.0, "source": "speech", "text": "رقمي 01012345678", "low_confidence": True},
]


def fake_protect(text):
    if "KEY" in text:
        return {"status": "blocked", "reason": "secret"}
    return {"status": "protected", "safe_text": text.replace("01012345678", "[[PHONE_1]]"), "count": 1}


def test_mask_rows_adds_time_and_reads_typed_number_words():
    out = video_tab.mask_rows([(65, "رقمي صفر واحد صفر واحد اتنين تلاتة اربعة خمسة ستة سبعة تمانية")], fake_protect)
    assert out["safe_text"] == "[01:05] رقمي [[PHONE_1]]"


def test_one_blocked_row_blocks_everything():
    out = video_tab.mask_rows([(0, "hello"), (5, "KEY")], fake_protect)
    assert out == {"status": "blocked", "reason": "secret", "at": "00:05"}


def test_empty_rows():
    assert video_tab.mask_rows([(0, ""), (1, None)], fake_protect)["status"] == "empty"


def button(at, key):
    at.button(key=key).click()
    at.run()
    assert not at.exception, at.exception


def test_voice_and_video_names():
    assert video_tab.is_voice("PTT-20261231-WA0001.opus") and video_tab.is_voice("note.M4A")
    assert not video_tab.is_voice("meeting.mp4") and not video_tab.is_voice("noext")


@pytest.fixture(params=["v.mp4", "voice.ogg"])
def at(monkeypatch, request):
    monkeypatch.setattr(video_tab, "_transcribe", lambda *a: ([dict(s) for s in SEGMENTS], [(10.0, 12.0)]))
    app = AppTest.from_file(APP, default_timeout=60)
    app.session_state["lang"] = "en"
    app.run()
    app.file_uploader(key="video_upload").set_value((request.param, b"fake", "application/octet-stream"))
    app.run()
    assert not app.exception, app.exception
    return app


def test_mask_and_demask_in_the_app(at):
    button(at, "video_transcribe")
    assert any("00:10-00:12" in w.value for w in at.warning)
    button(at, "video_mask")
    safe = at.session_state["video_masked"]["safe_text"]
    assert "01012345678" not in safe and "[[PHONE_" in safe
    at.text_area(key="video_reply").set_value(safe)
    button(at, "video_demask")
    assert "01012345678" in at.session_state["video_restored"]


def test_clear_session_drops_the_video_text(at):
    button(at, "video_transcribe")
    next(b for b in at.button if b.label == "Clear session").click()
    at.run()
    assert "video_segments" not in at.session_state


def test_refused_video_shows_a_reason(at, monkeypatch):
    class Refused(ValueError):
        code = "no_audio"

    def refuse(*a):
        raise Refused()
    monkeypatch.setattr(video_tab, "_transcribe", refuse)
    button(at, "video_transcribe")
    assert any("no audio" in e.value for e in at.error)
