"""Phase 2 / أسبوع 2: الإعدادات الافتراضية الجديدة: URL وIP العامة KEEP، الجواز REDACT، الأسرار BLOCK."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for sub in ("detection", "policy", "vault"):
    sys.path.insert(0, os.path.join(HERE, "..", "privacy-engine", sub))
sys.path.insert(0, os.path.join(HERE, "..", "privacy-engine"))
from policy_engine import Action, Policy, PolicyError  # noqa: E402
import pipeline  # noqa: E402

P = Policy()


@pytest.mark.parametrize("url", ["https://example.org", "http://www.python.org/doc/intro", "www.example.com"])
def test_plain_public_url_kept(url):
    assert P.action_for("URL", url)[0] is Action.KEEP


@pytest.mark.parametrize("url", [
    "https://x.org/?token=abc", "https://x.org/a#frag", "http://user:pw@host.com/",
    "http://localhost:8000/admin", "http://192.168.1.5/panel", "http://10.0.0.7",
])
def test_url_with_data_or_private_host_tokenized(url):
    assert P.action_for("URL", url)[0] is Action.TOKEN


def test_public_ip_kept_private_tokenized():
    assert P.action_for("IP", "8.8.8.8")[0] is Action.KEEP
    for ip in ("192.168.1.10", "10.1.2.3", "127.0.0.1", "172.16.0.9", "169.254.1.1"):
        assert P.action_for("IP", ip)[0] is Action.TOKEN


def test_passport_and_card_redacted_by_default():
    assert P.action_for("PASSPORT", "A12345678")[0] is Action.REDACT
    assert P.action_for("CARD", "4111111111111111")[0] is Action.REDACT


def test_keep_still_forbidden_for_fixed_types():
    for t in ("PASSPORT", "CARD", "SECRET"):
        with pytest.raises(PolicyError):
            Policy.from_json({"types": {t: "KEEP"}})


def test_override_to_token_still_works_for_url():
    assert Policy.from_json({"types": {"URL": "TOKEN"}}).action_for("URL", "https://x.org")[0] is Action.TOKEN


def test_protect_end_to_end():
    r = pipeline.protect("زور https://example.org وأنا على 8.8.8.8 وجوازي A12345678 والسيرفر 192.168.1.10")
    try:
        assert r["status"] == "protected"
        s = r["safe_text"]
        assert "https://example.org" in s and "8.8.8.8" in s
        assert "A12345678" not in s and "192.168.1.10" not in s
        assert pipeline.restore_text(s, r["session_id"]).count("A12345678") == 0   # الجواز مبيرجعش
    finally:
        pipeline.close_session(r["session_id"])


def test_secret_url_with_credentials_blocks():
    r = pipeline.protect("اتصل بـ postgres://admin:hunter2@db.internal:5432/app")
    assert r["status"] == "blocked"


def test_decision_log_has_no_values():
    r = pipeline.protect("https://example.org و 192.168.1.10")
    try:
        assert "example.org" not in str(r["decisions"]) and "192.168" not in str(r["decisions"])
    finally:
        pipeline.close_session(r["session_id"])
