"""Pairing: the extension gets the token from the service, a web page does not.

Run from the repo root:  py -m pytest tests/test_pairing.py -q
"""
import importlib.util
import os
import sys

from fastapi.testclient import TestClient

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVICE_DIR = os.path.join(BASE, "local-service")
if SERVICE_DIR not in sys.path:
    sys.path.insert(0, SERVICE_DIR)
os.environ["GOVSHIELD_TOKEN"] = "pairing-test-token-0123456789"

_spec = importlib.util.spec_from_file_location("govshield_pairing_service", os.path.join(SERVICE_DIR, "main.py"))
_service = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_service)

OK_ORIGIN = "chrome-extension://" + _service.DEV_EXTENSION_ID
client = TestClient(_service.app, base_url="http://127.0.0.1:8000")


def test_our_extension_gets_the_token():
    r = client.post("/api/v1/pair", headers={"origin": OK_ORIGIN})
    assert r.status_code == 200 and r.json() == {"token": "pairing-test-token-0123456789"}


def test_web_page_and_other_extension_are_refused():
    for origin in ("https://chatgpt.com", "https://evil.example", "chrome-extension://" + "a" * 32, ""):
        r = client.post("/api/v1/pair", headers={"origin": origin} if origin else {})
        assert r.status_code == 403, origin
        assert "token" not in r.text


def test_other_host_header_is_refused():
    r = TestClient(_service.app, base_url="http://attacker.example:8000").post(
        "/api/v1/pair", headers={"origin": OK_ORIGIN})
    assert r.status_code == 403
