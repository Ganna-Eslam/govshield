"""بيشغّل الـGUI الحقيقي بدون متصفح (streamlit.testing)."""
import pathlib
import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

APP = str(pathlib.Path(__file__).resolve().parents[1] / "app.py")
NID_TEXT = "رقمي 29801011234567 وموبايلي 01012345678"


def run_app(lang="en"):
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["lang"] = lang          # labels below are the English ones
    at.run()
    assert not at.exception, at.exception
    return at


def click(at, label):
    next(b for b in at.button if b.label == label).click()
    at.run()
    assert not at.exception, at.exception


def test_text_mask_then_demask_roundtrip():
    at = run_app()
    at.session_state["input_text"] = NID_TEXT
    click(at, "1) Mask text")
    res = at.session_state["text_result"]
    assert res["status"] == "protected", (res.get("reason"), res.get("steps"))
    assert "29801011234567" not in res["safe_text"] and "01012345678" not in res["safe_text"]
    assert "[[NID_" in at.session_state["ai_reply"]
    click(at, "De-mask response")
    assert at.session_state["text_restored"]["text"].endswith(NID_TEXT)
    assert len(at.session_state["text_restored"]["known"]) == 2


def test_secret_blocked_then_removable_by_setting():
    at = run_app()
    at.session_state["input_text"] = "password: Hunter2xyz والرقم 29801011234567"
    click(at, "1) Mask text")
    assert at.session_state["text_result"]["status"] == "blocked"
    assert "Hunter2xyz" not in str(at.session_state["text_result"].get("decisions", ""))

    at.sidebar.selectbox[0].set_value("REDACT")   # Secrets: Remove permanently
    at.run()
    click(at, "1) Mask text")
    res = at.session_state["text_result"]
    assert res["status"] == "protected" and "Hunter2xyz" not in res["safe_text"]
    assert "[[SECRET_REMOVED]]" in res["safe_text"]


def test_clear_session_closes_vault():
    at = run_app()
    at.session_state["input_text"] = NID_TEXT
    click(at, "1) Mask text")
    import pipeline
    sid = at.session_state["session_id"]
    assert pipeline.session_alive(sid)
    click(at, "Clear session")
    assert not pipeline.session_alive(sid)


def test_arabic_ui_runs_and_is_rtl():
    from ui_i18n import t
    at = run_app("ar")
    assert t("app.title", lang="ar") in [x.value for x in at.title]
    assert any("direction: rtl" in m.value for m in at.markdown)
    at.session_state["input_text"] = NID_TEXT
    click(at, t("text.mask_btn", lang="ar"))
    assert at.session_state["text_result"]["status"] == "protected"


def test_switching_language_changes_labels():
    at = run_app("ar")
    at.sidebar.radio[0].set_value("en")
    at.run()
    assert not at.exception
    assert any(b.label == "1) Mask text" for b in at.button)
    assert not any("direction: rtl" in m.value for m in at.markdown)


def test_secret_setting_survives_language_switch():
    at = run_app("en")
    at.sidebar.selectbox[0].set_value("REDACT")
    at.run()
    at.sidebar.radio[0].set_value("ar")
    at.run()
    assert not at.exception
    assert at.session_state["secret_mode"] == "REDACT"
    assert at.sidebar.selectbox[0].value == "REDACT"
