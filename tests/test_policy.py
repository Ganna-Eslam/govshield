import sys, pathlib, json
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "privacy-engine"
for sub in ("detection", "policy"):
    sys.path.insert(0, str(ROOT / sub))

from base import Detection
from policy_engine import Policy, PolicyError, Action, DecisionLog

NID = "29801011234567"


def D(t, v="x", s=0):
    return Detection(t, s, s + len(v), v, 0.9)


def test_defaults():
    p = Policy()
    assert p.action_for("SECRET", "k")[0] is Action.BLOCK
    assert p.action_for("NID", NID)[0] is Action.TOKEN
    assert p.action_for("CARD", "4111111111111111")[0] is Action.REDACT
    assert p.action_for("WHATEVER", "x")[0] is Action.TOKEN        # fail-closed


def test_type_override():
    p = Policy.from_json({"types": {"EMAIL": "redact", "URL": "KEEP"}})
    assert p.action_for("EMAIL", "a@b.com") == (Action.REDACT, "override")
    assert p.action_for("URL", "https://x.org")[0] is Action.KEEP


@pytest.mark.parametrize("t", ["SECRET", "CARD", "IBAN", "NID", "PASSPORT", "TAX_ID"])
def test_keep_on_sensitive_type_raises(t):
    with pytest.raises(PolicyError):
        Policy.from_json({"types": {t: "KEEP"}})


@pytest.mark.parametrize("t", ["SECRET", "CARD", "NID"])
def test_keep_fixed_value_on_sensitive_type_raises(t):
    with pytest.raises(PolicyError):
        Policy.from_json({"allow_values": {t: ["123"]}})


def test_secret_cannot_be_tokenized_or_kept():
    with pytest.raises(PolicyError):
        Policy.from_json({"types": {"SECRET": "TOKEN"}})
    assert Policy.from_json({"types": {"SECRET": "REDACT"}}).action_for("SECRET", "k")[0] is Action.REDACT


def test_keep_fixed_value_allowed_for_public_phone():
    p = Policy.from_json({"allow_values": {"LANDLINE": ["02 2795 1234"]}})
    assert p.action_for("LANDLINE", "0227951234")[0] is Action.KEEP
    assert p.action_for("LANDLINE", "0227951235")[0] is Action.TOKEN


def test_bad_json_rejected(tmp_path):
    for bad in ({"types": {"EMAIL": "DELETE"}}, {"oops": 1}, {"types": {"email": "KEEP"}},
                {"allow_values": {"URL": "x"}}):
        with pytest.raises(PolicyError):
            Policy.from_json(bad)
    f = tmp_path / "p.json"
    f.write_text(json.dumps({"types": {"URL": "REDACT"}}), encoding="utf-8")
    assert Policy.from_json(f).action_for("URL", "x")[0] is Action.REDACT


def test_decision_log_has_no_values():
    log = DecisionLog()
    Policy().decide([D("NID", NID), D("EMAIL", "ahmed@example.com", 20)], log)
    dump = json.dumps(log.to_dicts(), ensure_ascii=False)
    assert NID not in dump and "ahmed" not in dump
    assert {e["type"] for e in log.to_dicts()} == {"NID", "EMAIL"}
