"""A Word file uploaded through the local service (the Chrome extension path): masked through the
text pipeline, same token as the chat, restorable, never leaking the originals."""
import io
import os
import sys
import zipfile

import pytest

_here = os.path.dirname(os.path.abspath(__file__))
for sub in ("local-service", "privacy-engine"):
    sys.path.insert(0, os.path.join(_here, "..", sub))

docx = pytest.importorskip("docx")
pytest.importorskip("lxml")
import pipeline  # noqa: E402
from file_protect import Blocked, kind_of, protect_file_bytes  # noqa: E402

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
NAME = "Khaled Ali Hassan"
NID = "29812010112345"


def _make():
    d = docx.Document()
    d.add_paragraph("Agreement between Nile Tech and %s, national ID %s, email khaled.ali@example.com." % (NAME, NID))
    d.add_paragraph("Plain sentence with nothing private about the weather.")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text = "Name"
    t.rows[0].cells[1].text = NAME
    d.core_properties.author = "Secret Author Name"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _all_text(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return "\n".join(z.read(n).decode("utf-8", "ignore") for n in z.namelist()
                         if n.endswith(".xml") or n.endswith(".rels"))


def test_docx_is_recognised_not_called_an_archive():
    assert kind_of(DOCX_MIME, _make()) == "docx"


def test_docx_masked_with_chat_token_and_restorable():
    sid = pipeline.new_session()
    try:
        r = pipeline.protect("I am %s" % NAME, session_id=sid, policy=pipeline.get_policy(), return_mapping=True)
        chat_tok = next(t for t, v in r["mapping"].items() if v == NAME)
        out = protect_file_bytes(_make(), DOCX_MIME, "token", "a.docx", session_id=sid,
                                 tokenize=lambda k, v: pipeline.tokenize(sid, k, v))
        assert out["status"] == "protected" and out["kind"] == "docx" and out["count"] >= 3
        text = _all_text(out["bytes"])
        for secret in (NAME, NID, "khaled.ali@example.com", "Secret Author Name"):
            assert secret not in text
        assert chat_tok in text                       # same value, same token as typed text
        assert out["mapping"].get(chat_tok) == NAME   # the extension can reveal it locally
        assert pipeline.restore_text("hello " + chat_tok, sid) == "hello " + NAME
    finally:
        pipeline.close_session(sid)


def test_docx_without_a_session_still_works():
    out = protect_file_bytes(_make(), DOCX_MIME, "token", "a.docx")
    assert NAME not in _all_text(out["bytes"])


def test_broken_docx_is_blocked_not_sent():
    bad = io.BytesIO()
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("[Content_Types].xml", "<x/>")
        z.writestr("word/document.xml", "<broken")
    with pytest.raises(Blocked):
        protect_file_bytes(bad.getvalue(), DOCX_MIME, "token", "bad.docx")


def test_zip_bomb_docx_is_refused():
    big = io.BytesIO()
    with zipfile.ZipFile(big, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<x/>")
        z.writestr("word/document.xml", "<w/>")
        z.writestr("word/media/pad.bin", b"\0" * (200 * 1024 * 1024))
    with pytest.raises(Blocked):
        protect_file_bytes(big.getvalue(), DOCX_MIME, "token", "bomb.docx")
