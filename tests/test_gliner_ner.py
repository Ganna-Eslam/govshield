import json, os, pathlib, sys, types
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "privacy-engine"
sys.path.insert(0, str(ROOT / "detection"))

import gliner_ner
from gliner_ner import GlinerRecognizer
from ner import ModelPinError

SHA = "b" * 40
DEP_SHA = "c" * 40
MODEL = "org/gliner-x"
DEP = "org/encoder"


class FakeGliner:
    def __init__(self, ents=None):
        self.calls, self.ents = [], ents or []

    def predict_entities(self, text, labels, threshold=0.5):
        self.calls.append((text, list(labels), threshold))
        return [dict(e) for e in self.ents if e["start"] < len(text) and e["end"] <= len(text)]


@pytest.fixture
def env(tmp_path, monkeypatch):
    lock = tmp_path / "lock.json"
    lock.write_text(json.dumps({"models": {MODEL: SHA, DEP: DEP_SHA}}), encoding="utf-8")
    monkeypatch.setenv("GOVSHIELD_MODELS_LOCK", str(lock))
    monkeypatch.setenv("GOVSHIELD_OFFLINE", "1")
    snap = tmp_path / "hub" / ("models--" + MODEL.replace("/", "--")) / "snapshots" / SHA
    snap.mkdir(parents=True)
    (snap / "gliner_config.json").write_text(json.dumps({"model_name": DEP}), encoding="utf-8")
    ref = tmp_path / "hub" / ("models--" + DEP.replace("/", "--")) / "refs"
    ref.mkdir(parents=True)
    (ref / "main").write_text(DEP_SHA, encoding="utf-8")
    monkeypatch.setattr(gliner_ner, "_hub_cache", lambda: str(tmp_path / "hub"))
    monkeypatch.setattr(gliner_ner, "_snapshot", lambda name, rev: str(snap))
    gliner_ner._models.clear()
    fake = FakeGliner()
    mod = types.ModuleType("gliner")
    mod.GLiNER = types.SimpleNamespace(from_pretrained=lambda path, **kw: fake)
    monkeypatch.setitem(sys.modules, "gliner", mod)
    return types.SimpleNamespace(fake=fake, snap=snap, ref=ref / "main", tmp=tmp_path)


def test_off_by_default_loads_nothing(env):
    assert GlinerRecognizer(model_name="none").find("أحمد محمد", "") == []
    assert env.fake.calls == []


def test_finds_person_and_address_with_offsets(env):
    text = "اسمي أحمد علي وساكن في 15 شارع التحرير، الدقي"
    a = text.index("أحمد"); b = text.index("15")
    env.fake.ents = [{"label": "person", "start": a, "end": a + 8, "score": 0.9},
                     {"label": "address", "start": b, "end": len(text), "score": 0.8}]
    out = GlinerRecognizer(model_name=MODEL).find(text, text)
    assert [(d.type, d.value) for d in out] == [("PERSON", text[a:a + 8]), ("ADDRESS", text[b:])]
    assert all(d.source == "gliner" for d in out)
    assert env.fake.calls[0][2] == 0.3                      # the threshold chosen in the bake-off


def test_long_text_uses_overlapping_windows_and_global_offsets(env):
    text = ("x " * 400) + "Omnia Magdy" + (" y" * 100)

    class F(FakeGliner):
        def predict_entities(self, t, labels, threshold=0.5):
            i = t.find("Omnia Magdy")
            return [{"label": "person", "start": i, "end": i + 11, "score": 0.9}] if i >= 0 else []
    gliner_ner._models[(MODEL, SHA)] = F()
    out = GlinerRecognizer(model_name=MODEL).find(text, text)
    assert out and all(d.value == "Omnia Magdy" and text[d.start:d.end] == "Omnia Magdy" for d in out)


def test_one_character_entities_dropped(env):
    env.fake.ents = [{"label": "person", "start": 0, "end": 1, "score": 0.9}]
    assert GlinerRecognizer(model_name=MODEL).find("س السيرفر", "") == []


def test_unknown_label_in_config_is_refused():
    with pytest.raises(ValueError):
        GlinerRecognizer(model_name=MODEL, labels=["person", "location"])


def test_online_mode_refused(env, monkeypatch):
    monkeypatch.setenv("GOVSHIELD_OFFLINE", "0")
    with pytest.raises(ModelPinError):
        GlinerRecognizer(model_name=MODEL).find("hello world", "")


def test_unpinned_model_refused(env):
    with pytest.raises(ModelPinError):
        GlinerRecognizer(model_name="other/model").find("hello world", "")


def test_snapshot_not_the_pinned_commit_refused(env, monkeypatch, tmp_path):
    other = tmp_path / "snapshots" / ("d" * 40); other.mkdir(parents=True)
    monkeypatch.setattr(gliner_ner, "_snapshot", lambda n, r: str(other))
    with pytest.raises(ModelPinError):
        GlinerRecognizer(model_name=MODEL).find("hello world", "")


def test_dependency_must_be_the_pinned_commit(env):
    env.ref.write_text("e" * 40, encoding="utf-8")
    with pytest.raises(ModelPinError):
        GlinerRecognizer(model_name=MODEL).find("hello world", "")


def test_dependency_missing_from_cache_refused(env):
    env.ref.unlink()
    with pytest.raises(ModelPinError):
        GlinerRecognizer(model_name=MODEL).find("hello world", "")


def test_load_failure_propagates_so_pipeline_blocks(env, monkeypatch):
    def boom(path, **kw): raise OSError("corrupt weights")
    sys.modules["gliner"].GLiNER = types.SimpleNamespace(from_pretrained=boom)
    with pytest.raises(OSError):
        GlinerRecognizer(model_name=MODEL).find("hello world", "")


def test_registered_in_detection_registry():
    import detect
    assert any(isinstance(r, GlinerRecognizer) for r in detect.REGISTRY)


def test_ml_recognizers_are_skipped_when_validating(env, monkeypatch):
    """The output validator must not let a model's guess veto a text that was masked correctly."""
    sys.path.insert(0, str(ROOT))
    import detect, pipeline
    env.fake.ents = [{"label": "person", "start": 0, "end": 4, "score": 0.9}]       # guesses on ANY text
    monkeypatch.setattr(detect, "REGISTRY", [GlinerRecognizer(model_name=MODEL)] + detect.REGISTRY)
    assert detect.detect("hello world")                       # ml on: the guess shows up
    assert detect.detect("hello world", ml=False) == []       # ml off: rules only
    r = pipeline.protect("call me on 010-1234-5678 please")
    assert r["status"] == "protected", r                      # was "blocked: sensitive pattern still present"
    assert "010-1234-5678" not in r["safe_text"]


def test_rules_only_context_skips_ml_and_restores(env, monkeypatch):
    sys.path.insert(0, str(ROOT))
    import detect
    env.fake.ents = [{"label": "person", "start": 0, "end": 4, "score": 0.9}]
    monkeypatch.setattr(detect, "REGISTRY", [GlinerRecognizer(model_name=MODEL)])
    with detect.rules_only():
        assert detect.detect("hello world") == []
        with detect.rules_only():
            pass
        assert detect.detect("hello world") == []           # nesting does not switch ML back on early
    assert detect.detect("hello world")                     # outside the block ML is on again
