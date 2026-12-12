"""An uploaded file follows the same policy as typed text: a card, its CVV and its
expiry are removed (never stored, never restored); a phone or a date of birth gets a
token that comes back in the reply.

Run from the repo root:  py -m pytest tests/test_file_policy_upload.py -q
"""
import base64
import importlib.util
import os
import sys

from fastapi.testclient import TestClient

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVICE_DIR = os.path.join(BASE, "local-service")
if SERVICE_DIR not in sys.path:
    sys.path.insert(0, SERVICE_DIR)

os.environ.setdefault("GOVSHIELD_TOKEN", "test-token")

_spec = importlib.util.spec_from_file_location(
    "govshield_local_service_policy", os.path.join(SERVICE_DIR, "main.py"))
_service = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_service)

HEADERS = {"x-govshield-token": os.environ["GOVSHIELD_TOKEN"]}
client = TestClient(_service.app)

TEXT = "card 4111 1111 1111 1111 exp 12/28 cvv 123 call 01012345678 born 12/05/1990\n"


def upload(content: bytes, session_id: str):
    return client.post(
        "/api/v1/protect/file",
        files={"file": ("a.txt", content, "text/plain")},
        data={"session_id": session_id, "mode": "token"},
        headers=HEADERS,
    ).json()


def test_card_cvv_and_expiry_in_a_file_are_removed():
    r = upload(TEXT.encode("utf-8"), "s-pol-1")
    assert r["status"] == "protected", r
    out = base64.b64decode(r["bytes_b64"]).decode("utf-8")
    assert "4111" not in out and "12/28" not in out and "cvv 123" not in out
    assert "[[REDACTED_CARD]]" in out
    assert "[[REDACTED_CARD_CVV]]" in out and "[[REDACTED_CARD_EXPIRY]]" in out


def test_phone_and_birth_date_in_a_file_get_tokens():
    r = upload(TEXT.encode("utf-8"), "s-pol-2")
    out = base64.b64decode(r["bytes_b64"]).decode("utf-8")
    assert "01012345678" not in out and "12/05/1990" not in out
    values = set(r["mapping"].values())
    assert "01012345678" in values and "12/05/1990" in values


def test_the_map_of_a_file_never_holds_a_card_value():
    r = upload(TEXT.encode("utf-8"), "s-pol-3")
    values = set(r["mapping"].values())
    assert not (values & {"4111 1111 1111 1111", "12/28", "123"})


def test_restore_brings_back_the_phone_but_never_the_card():
    r = upload(TEXT.encode("utf-8"), "s-pol-4")
    out = base64.b64decode(r["bytes_b64"]).decode("utf-8")
    back = client.post("/api/v1/restore/response",
                       json={"session_id": "s-pol-4", "text": out}, headers=HEADERS).json()["text"]
    assert "01012345678" in back and "12/05/1990" in back
    assert "4111" not in back and "12/28" not in back
