import sys, pathlib, json, re
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "privacy-engine"
sys.path.insert(0, str(ROOT))
for sub in ("detection", "vault", "policy"):
    sys.path.insert(0, str(ROOT / sub))

import pipeline
from base import RegexRecognizer
from egypt_detectors import EGYPT_RECOGNIZERS
from merge import merge_detections
from normalize import normalize
from policy_engine import Policy

NID = "29801011234567"
SECRET_RX = RegexRecognizer("SECRET", r"(?:password|pwd)\s*[:=]\s*\S+", flags=re.I, confidence=0.9)
PHONE_RX = RegexRecognizer("PHONE", r"(?<!\d)01[0125]\d{8}(?!\d)", confidence=0.95)
RECS = EGYPT_RECOGNIZERS + [SECRET_RX, PHONE_RX]


def fake_detect(text):
    """نفس منطق detect() الحقيقي من غير موديلات الـNER."""
    nt = normalize(text)
    found = []
    for r in RECS:
        found += r.find(nt.text, nt.text)
    mapped = []
    for d in found:
        s, e = nt.to_original_span(d.start, d.end)
        d.start, d.end, d.value = s, e, text[s:e]
        mapped.append(d)
    return merge_detections(mapped, text)


@pytest.fixture(autouse=True)
def _patch(monkeypatch):
    monkeypatch.setattr(pipeline, "detect", fake_detect)
    before = set(pipeline._SESSIONS)
    yield
    for sid in set(pipeline._SESSIONS) - before:
        pipeline.close_session(sid)


def test_protect_and_restore_roundtrip():
    r = pipeline.protect(f"رقمي {NID} وموبايلي 01012345678")
    assert r["status"] == "protected"
    assert NID not in r["safe_text"] and "01012345678" not in r["safe_text"]
    assert pipeline.restore_text(r["safe_text"], r["session_id"]) == f"رقمي {NID} وموبايلي 01012345678"


def test_same_value_same_token_in_session_across_calls():
    r1 = pipeline.protect(f"الرقم {NID}")
    r2 = pipeline.protect(f"تاني {NID}", session_id=r1["session_id"])
    t1 = re.search(r"\[\[NID_\w+\]\]", r1["safe_text"]).group(0)
    t2 = re.search(r"\[\[NID_\w+\]\]", r2["safe_text"]).group(0)
    assert t1 == t2


def test_different_sessions_different_tokens():
    t1 = re.search(r"\[\[NID_\w+\]\]", pipeline.protect(NID)["safe_text"]).group(0)
    t2 = re.search(r"\[\[NID_\w+\]\]", pipeline.protect(NID)["safe_text"]).group(0)
    assert t1 != t2


def test_zero_width_nid_masked_and_same_token():
    poisoned = "\u200b".join(NID)
    r = pipeline.protect(f"الرقم {poisoned} تمام")
    assert r["safe_text"].startswith("الرقم [[NID_") and r["safe_text"].endswith("]] تمام")
    assert "\u200b" not in r["safe_text"]
    r2 = pipeline.protect(NID, session_id=r["session_id"])
    assert re.search(r"\[\[NID_\w+\]\]", r["safe_text"]).group(0) == r2["safe_text"]


def test_secret_blocked_by_default_and_nothing_stored():
    before = dict(pipeline._SESSIONS)
    r = pipeline.protect(f"password: hunter2 والرقم {NID}")
    assert r["status"] == "blocked" and r["reason"] == "secret detected"
    assert "hunter2" not in json.dumps(r, ensure_ascii=False)
    assert pipeline._SESSIONS == before          # مفيش Vault اتعمل أو اتحفظ


def test_secret_removed_permanently_when_policy_says_redact():
    pol = Policy.from_json({"types": {"SECRET": "REDACT"}})
    r = pipeline.protect(f"password: hunter2 والرقم {NID}", policy=pol)
    assert r["status"] == "protected"
    assert "hunter2" not in r["safe_text"] and "[[SECRET_REMOVED]]" in r["safe_text"]
    assert len(pipeline._SESSIONS[r["session_id"]]) == 1               # الـNID بس
    restored = pipeline.restore_text(r["safe_text"], r["session_id"])
    assert "hunter2" not in restored and NID in restored
    assert "[[SECRET_REMOVED]]" in restored                              # مبيرجعش


def test_tax_id_masked():
    r = pipeline.protect("البطاقة الضريبية 123-456-789")
    assert r["status"] == "protected" and "123-456-789" not in r["safe_text"]


def test_keep_fixed_value_and_decision_log_clean():
    pol = Policy.from_json({"allow_values": {"LANDLINE": ["02 2795 1234"]}})
    r = pipeline.protect(f"اتصلوا 02 27951234 او {NID}", policy=pol)
    assert "02 27951234" in r["safe_text"] and NID not in r["safe_text"]
    dump = json.dumps(r["decisions"], ensure_ascii=False)
    assert NID not in dump and "27951234" not in dump
    assert {d["action"] for d in r["decisions"]} == {"KEEP", "TOKEN"}


def test_no_mapping_in_result_by_default():
    r = pipeline.protect(NID)
    assert "mapping" not in r
    assert "mapping" in pipeline.protect(NID, return_mapping=True)


def test_unknown_session_blocked():
    assert pipeline.protect(NID, session_id="nope")["status"] == "blocked"


def test_closed_session_cannot_restore():
    r = pipeline.protect(NID)
    pipeline.close_session(r["session_id"])
    with pytest.raises(KeyError):
        pipeline.restore_text(r["safe_text"], r["session_id"])


def test_detector_crash_fails_closed(monkeypatch):
    def boom(_): raise RuntimeError(f"secret value {NID}")
    monkeypatch.setattr(pipeline, "detect", boom)
    r = pipeline.protect(NID)
    assert r["status"] == "blocked" and NID not in json.dumps(r)


def test_keep_value_is_not_reported_as_leak_by_validate():
    """validate بيعيد الكشف على الناتج: القيمة المسموح بيها (KEEP) مينفعش تتحسب تسريب."""
    pol = Policy.from_json({"allow_values": {"LANDLINE": ["02 2795 1234"]}})
    r = pipeline.protect_verbose("اتصلوا 02 27951234 تمام", policy=pol)
    assert r["status"] == "protected", (r.get("reason"), r["steps"])
    assert "02 27951234" in r["safe_text"]
    pipeline.close_session(r["session_id"])
