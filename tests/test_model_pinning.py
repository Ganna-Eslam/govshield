import json, os, sys, types, pathlib
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "privacy-engine"
sys.path.insert(0, str(ROOT / "detection"))

import ner
from ner import ModelPinError, NerRecognizer, pinned_revision

SHA = "a" * 39 + "1"
MODEL = "org/some-ner"


def lock(tmp_path, rev):
    p = tmp_path / "lock.json"
    p.write_text(json.dumps({"models": {MODEL: rev}}), encoding="utf-8")
    return str(p)


@pytest.mark.parametrize("bad", ["main", "master", "v1.0", "refs/pr/1", "abc123", "A" * 40,
                                 "a" * 39, "a" * 41, "g" * 40,
                                 "REPLACE_WITH_40_CHAR_COMMIT_SHA", "", None, 123])
def test_branch_tag_or_malformed_revision_rejected(tmp_path, bad):
    with pytest.raises(ModelPinError):
        pinned_revision(MODEL, lock(tmp_path, bad))


def test_valid_sha_accepted(tmp_path):
    assert pinned_revision(MODEL, lock(tmp_path, SHA)) == SHA


def test_unpinned_model_and_missing_or_bad_lock(tmp_path):
    with pytest.raises(ModelPinError):
        pinned_revision("other/model", lock(tmp_path, SHA))
    with pytest.raises(ModelPinError):
        pinned_revision(MODEL, str(tmp_path / "nope.json"))
    bad = tmp_path / "bad.json"; bad.write_text('{"x": 1}')
    with pytest.raises(ModelPinError):
        pinned_revision(MODEL, str(bad))


@pytest.fixture
def fake_transformers(monkeypatch):
    calls = []
    mod = types.ModuleType("transformers")
    mod.pipeline = lambda task, **kw: (calls.append((task, kw)) or (lambda piece: []))
    monkeypatch.setitem(sys.modules, "transformers", mod)
    ner._pipes.clear()
    for k in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        monkeypatch.delenv(k, raising=False)
    return calls


def test_loads_with_exact_sha_offline_by_default(tmp_path, monkeypatch, fake_transformers):
    monkeypatch.setenv("GOVSHIELD_MODELS_LOCK", lock(tmp_path, SHA))
    monkeypatch.delenv("GOVSHIELD_OFFLINE", raising=False)
    ner._get_pipe(MODEL)
    (task, kw), = fake_transformers
    assert kw["revision"] == SHA and kw["model"] == MODEL
    assert kw["trust_remote_code"] is False
    assert kw["model_kwargs"] == {"local_files_only": True}
    assert os.environ["HF_HUB_OFFLINE"] == "1" and os.environ["TRANSFORMERS_OFFLINE"] == "1"


def test_online_mode_only_when_explicitly_disabled(tmp_path, monkeypatch, fake_transformers):
    monkeypatch.setenv("GOVSHIELD_MODELS_LOCK", lock(tmp_path, SHA))
    monkeypatch.setenv("GOVSHIELD_OFFLINE", "0")
    ner._get_pipe(MODEL)
    (_, kw), = fake_transformers
    assert "model_kwargs" not in kw and kw["revision"] == SHA
    assert "HF_HUB_OFFLINE" not in os.environ


def test_branch_in_lock_stops_detection_instead_of_running(tmp_path, monkeypatch, fake_transformers):
    monkeypatch.setenv("GOVSHIELD_MODELS_LOCK", lock(tmp_path, "main"))
    with pytest.raises(ModelPinError):
        NerRecognizer(MODEL, "t").find("احمد علي", "احمد علي")
    assert fake_transformers == []                       # الموديل ماتحمّلش أصلاً


def test_none_disables_model_without_lock(monkeypatch, fake_transformers):
    monkeypatch.setenv("GOVSHIELD_MODELS_LOCK", "/does/not/exist.json")
    assert NerRecognizer("none", "t").find("احمد", "احمد") == []
