import importlib.util
import itertools
import pathlib

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient

ROOT = pathlib.Path(__file__).resolve().parents[1]
SERVICE = ROOT / "local-service" / "main.py"
TOKEN = "test-token-123"
H = {"x-govshield-token": TOKEN}
NID = "29801011234567"
_counter = itertools.count()


@pytest.fixture
def svc(monkeypatch):
    monkeypatch.setenv("GOVSHIELD_TOKEN", TOKEN)
    spec = importlib.util.spec_from_file_location(f"gs_service_{next(_counter)}", SERVICE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    yield mod
    for cid in list(mod.SESSIONS):
        mod._close(cid)


@pytest.fixture
def client(svc):
    return TestClient(svc.app)


def protect(client, text, sid="s1"):
    return client.post("/api/v1/protect/text", json={"session_id": sid, "text": text}, headers=H)


def restore(client, text, sid="s1"):
    return client.post("/api/v1/restore/response", json={"session_id": sid, "text": text}, headers=H)


def test_health_is_open_but_everything_else_needs_the_token(client):
    assert client.get("/api/v1/health").json() == {"status": "ok"}
    body = {"session_id": "s", "text": "x"}
    for path in ("/api/v1/protect/text", "/api/v1/restore/response"):
        assert client.post(path, json=body).status_code == 401
        assert client.post(path, json=body, headers={"x-govshield-token": "wrong"}).status_code == 401
    assert client.delete("/api/v1/session/s").status_code == 401


def test_protect_then_restore_roundtrip_and_nothing_sensitive_in_response(client):
    r = protect(client, f"رقمي {NID} وموبايلي 01012345678").json()
    assert r["status"] == "protected" and r["outbound_allowed"] is True
    assert NID not in r["safe_text"] and "01012345678" not in r["safe_text"]
    assert "mapping" not in r and NID not in str(r)
    back = restore(client, "الرد: " + r["safe_text"]).json()
    assert back["restored"] is True and back["text"] == f"الرد: رقمي {NID} وموبايلي 01012345678"


def test_same_value_same_token_within_a_session_only(client):
    t1 = protect(client, f"الرقم {NID}", "A").json()["safe_text"]
    t2 = protect(client, f"تاني {NID}", "A").json()["safe_text"]
    other = protect(client, f"الرقم {NID}", "B").json()["safe_text"]
    token = t1.split("الرقم ")[1]
    assert token in t2 and token not in other
    assert restore(client, t1, "B").json()["text"] == t1      # جلسة B متعرفش توكنز جلسة A
    assert restore(client, t1, "A").json()["text"] == f"الرقم {NID}"


def test_plain_secret_is_removed_and_message_continues(client, svc):
    r = protect(client, f"password: Hunter2xyz and the number {NID}").json()
    assert r["status"] == "protected" and r["outbound_allowed"] is True
    assert "Hunter2xyz" not in str(r) and NID not in str(r)
    assert "[[SECRET_REMOVED]]" in r["safe_text"]


def test_private_key_is_blocked_and_leaves_no_session_behind(client, svc):
    import pipeline
    before = set(pipeline._SESSIONS)
    pem = "\n".join(["-----BEGIN RSA PRIVATE KEY-----",
                     "MIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy1tPf9Cnzj4p4WGeKLs1Pt8Qu",
                     "-----END RSA PRIVATE KEY-----"])
    r = protect(client, f"{pem} and the number {NID}").json()
    assert r == {"status": "blocked", "outbound_allowed": False,
                 "reason": "private key or cloud key detected"}
    assert NID not in str(r)
    assert svc.SESSIONS == {} and set(pipeline._SESSIONS) == before


def test_restore_on_unknown_session_returns_text_unchanged(client):
    out = restore(client, "[[NID_ABCDEF123456]] تمام", "nope").json()
    assert out == {"text": "[[NID_ABCDEF123456]] تمام", "restored": False}


def test_idle_sessions_are_closed_and_cannot_restore(client, svc, monkeypatch):
    import pipeline
    now = [1000.0]
    monkeypatch.setattr(svc, "_clock", lambda: now[0])
    r = protect(client, f"الرقم {NID}").json()
    pid = svc.SESSIONS["s1"]["pid"]
    assert pipeline.session_alive(pid)
    now[0] += svc.SESSION_TTL + 1
    out = restore(client, r["safe_text"]).json()
    assert out["restored"] is False and out["text"] == r["safe_text"]
    assert not pipeline.session_alive(pid) and "s1" not in svc.SESSIONS


def test_session_cap_evicts_the_oldest(client, svc, monkeypatch):
    import pipeline
    now = [0.0]
    monkeypatch.setattr(svc, "_clock", lambda: now[0])
    monkeypatch.setattr(svc, "MAX_SESSIONS", 2)
    pids = {}
    for sid in ("a", "b", "c"):
        now[0] += 1
        protect(client, f"الرقم {NID}", sid)
        pids[sid] = svc.SESSIONS[sid]["pid"]
    assert set(svc.SESSIONS) == {"b", "c"} and not pipeline.session_alive(pids["a"])


def test_delete_closes_the_session(client, svc):
    import pipeline
    protect(client, f"الرقم {NID}")
    pid = svc.SESSIONS["s1"]["pid"]
    assert client.delete("/api/v1/session/s1", headers=H).json() == {"status": "closed"}
    assert not pipeline.session_alive(pid) and "s1" not in svc.SESSIONS


def test_input_limits(client):
    assert protect(client, "x" * 20001).status_code == 422
    assert protect(client, "ok", "").status_code == 422
    assert protect(client, "ok", "s" * 65).status_code == 422
