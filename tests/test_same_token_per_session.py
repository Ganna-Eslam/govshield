"""One value, one token: a name typed in the chat and the same name inside a file get the
same token, so a question about that person can be answered from the file."""
import os
import sys

_here = os.path.dirname(os.path.abspath(__file__))
for sub in ("local-service", "privacy-engine"):
    sys.path.insert(0, os.path.join(_here, "..", sub))

import pipeline  # noqa: E402
from file_protect import protect_file_bytes  # noqa: E402

NAME = "Mona Samir"


def _chat_token(sid):
    r = pipeline.protect("My name is %s, please help" % NAME, session_id=sid,
                         policy=pipeline.get_policy(), return_mapping=True)
    assert r["status"] == "protected"
    return next(t for t, v in r["mapping"].items() if v == NAME)


def _run(raw, sid, name="f.txt", mime="text/plain"):
    return protect_file_bytes(raw, mime, "token", name,
                              tokenize=lambda k, v: pipeline.tokenize(sid, k, v))


def test_text_file_reuses_the_chat_token():
    sid = pipeline.new_session()
    try:
        tok = _chat_token(sid)
        out = _run(("Customer: %s\nCity: Cairo\n" % NAME).encode(), sid)
        assert NAME not in out["bytes"].decode()
        assert tok in out["bytes"].decode()
    finally:
        pipeline.close_session(sid)


def test_csv_reuses_the_chat_token():
    sid = pipeline.new_session()
    try:
        tok = _chat_token(sid)
        raw = ("name,city\n%s,Cairo\nOmar Hassan,Giza\n" % NAME).encode()
        out = _run(raw, sid, "t.csv", "text/csv")
        text = out["bytes"].decode()
        assert NAME not in text and tok in text
    finally:
        pipeline.close_session(sid)


def test_another_session_gets_another_token():
    a, b = pipeline.new_session(), pipeline.new_session()
    try:
        assert _chat_token(a) != _chat_token(b)
    finally:
        pipeline.close_session(a)
        pipeline.close_session(b)


def test_without_a_session_the_old_behaviour_stays():
    out = protect_file_bytes(("Customer: %s\n" % NAME).encode(), "text/plain", "token", "f.txt")
    assert NAME not in out["bytes"].decode()
