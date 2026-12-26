"""شاشة الجداول: السر بيمنع الملف، والـ differencing محفوظ في الجلسة، ومفيش قيم حساسة في اللوجات."""
import logging
import os
import sys

import pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "privacy-engine"))
import table_qa  # noqa: E402
import pipeline  # noqa: E402
from ui_i18n import t  # noqa: E402

DF = pd.DataFrame({"القسم": ["أ"] * 10 + ["د"] * 2, "الراتب": [8000 + 100 * i for i in range(12)]})


def test_errors_have_translated_messages():
    for exc in (table_qa.SecretInTable("x"), table_qa.DifferencingBlocked("DIFFERENCING"),
                table_qa.DifferencingBlocked("TOO_MANY_QUERIES")):
        key, kw = table_qa.error_key(exc)
        assert key != "qa.err_other"
        for lang in ("ar", "en"):
            assert t(key, lang=lang, **kw) != key


def test_guard_survives_reupload_of_the_same_table():
    state = {}
    first = table_qa.session_guard(state, DF)
    assert table_qa.session_guard(state, DF.copy()) is first
    assert table_qa.session_guard(state, DF.head(11)) is not first


def test_screen_blocks_a_file_with_a_secret():
    from streamlit.testing.v1 import AppTest

    def app():
        import types
        import pandas as pd
        import table_qa
        import streamlit as st
        bad = pd.DataFrame({"note": ["password: Sup3rS3cret!", "ok"]})
        table_qa.load_table = lambda *a: types.SimpleNamespace(df=bad, n_rows=2, n_cols=1, warnings=[])
        up = types.SimpleNamespace(name="a.csv", size=1, getvalue=lambda: b"x")
        st.file_uploader = lambda *a, **k: up
        table_qa.render(st, lambda key, **kw: key, lambda s: [], "en")

    original = table_qa.load_table
    import streamlit
    uploader = streamlit.file_uploader
    try:
        at = AppTest.from_function(app, default_timeout=60).run()
        assert [e.value for e in at.error] == ["qa.err_secret_file"]
        assert not at.button
    finally:
        table_qa.load_table, streamlit.file_uploader = original, uploader


def test_protect_logs_no_sensitive_value(caplog, capsys):
    values = ["29801011234567", "01012345678", "test.user@example.com", "Sup3rS3cret!"]
    with caplog.at_level(logging.DEBUG):
        for text in (f"رقمي {values[0]} وموبايلي {values[1]} و {values[2]}", f"password: {values[3]}"):
            r = pipeline.protect(text)
            if r.get("session_id"):
                pipeline.close_session(r["session_id"])
    out = capsys.readouterr()
    logged = caplog.text + out.out + out.err
    assert not [v for v in values if v in logged]
