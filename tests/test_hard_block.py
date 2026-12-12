import sys
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
for sub in ("privacy-engine/detection", "privacy-engine/policy", "privacy-engine/vault"):
    sys.path.insert(0, str(ROOT / sub))

from apply_policy import apply_policy  # noqa: E402
from policy_engine import Policy  # noqa: E402
from session_vault import Vault  # noqa: E402

PEM = "-----BEGIN RSA PRIVATE KEY-----"
AWS = "AKIAIOSFODNN7EXAMPLE"


def run(text, value, policy):
    i = text.index(value)
    d = NS(type="SECRET", start=i, end=i + len(value), value=value, confidence=1.0)
    with Vault() as v:
        return apply_policy(text, [d], policy, v)


def svc():
    return Policy.from_json({"types": {"SECRET": "REDACT"}, "hard_block": True})


def test_plain_secret_is_removed_and_message_continues():
    o = run("my password: Hunter2xyz ok", "Hunter2xyz", svc())
    assert o.status == "protected"
    assert "Hunter2xyz" not in o.safe_text and "[[SECRET_REMOVED]]" in o.safe_text
    assert o.mapping == {}


def test_private_key_blocks_whole_message():
    o = run("here " + PEM + " end", PEM, svc())
    assert o.status == "blocked" and o.reason == "private key or cloud key detected"


def test_aws_key_blocks_whole_message():
    assert run("key " + AWS + " ok", AWS, svc()).status == "blocked"


def test_without_hard_block_redact_still_removes_private_key():
    pol = Policy({"SECRET": "REDACT"})
    assert run("x " + PEM, PEM, pol).status == "protected"


def test_default_policy_still_blocks_any_secret():
    o = run("my password: Hunter2xyz ok", "Hunter2xyz", Policy())
    assert o.status == "blocked" and o.reason == "secret detected"
