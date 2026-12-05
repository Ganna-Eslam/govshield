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


class FakeHF:
    """بديل لـtransformers: بيسجّل كل نداء عشان نتأكد من الـSHA والـoffline بدون تحميل موديلات حقيقية."""

    def __init__(self):
        self.calls = []            # [(kind, name, kwargs)]
        self.config_commit = None  # الـhash اللي الـconfig "بيعرّفه" (زي _commit_hash الحقيقي)


@pytest.fixture
def fake_transformers(monkeypatch):
    hf = FakeHF()
    mod = types.ModuleType("transformers")

    def loader(kind):
        class _L:
            @staticmethod
            def from_pretrained(name, **kw):
                hf.calls.append((kind, name, kw))
                return types.SimpleNamespace(kind=kind, _commit_hash=hf.config_commit)
        return _L

    mod.AutoConfig = loader("config")
    mod.AutoTokenizer = loader("tokenizer")
    mod.AutoModelForTokenClassification = loader("model")
    mod.pipeline = lambda task, **kw: (hf.calls.append(("pipeline", task, kw)) or (lambda piece: []))
    monkeypatch.setitem(sys.modules, "transformers", mod)
    ner._pipes.clear()
    for k in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        monkeypatch.delenv(k, raising=False)
    return hf


def _by_kind(hf):
    return {k: (n, kw) for k, n, kw in hf.calls}


def test_loads_all_three_parts_from_exact_sha_offline_by_default(tmp_path, monkeypatch, fake_transformers):
    monkeypatch.setenv("GOVSHIELD_MODELS_LOCK", lock(tmp_path, SHA))
    monkeypatch.delenv("GOVSHIELD_OFFLINE", raising=False)
    ner._get_pipe(MODEL)
    got = _by_kind(fake_transformers)
    assert [k for k, _, _ in fake_transformers.calls] == ["config", "tokenizer", "model", "pipeline"]
    for kind in ("config", "tokenizer", "model"):
        name, kw = got[kind]
        assert name == MODEL and kw["revision"] == SHA
        assert kw["local_files_only"] is True and kw["trust_remote_code"] is False
    assert os.environ["HF_HUB_OFFLINE"] == "1" and os.environ["TRANSFORMERS_OFFLINE"] == "1"


def test_pipeline_gets_loaded_parts_and_no_loading_kwargs(tmp_path, monkeypatch, fake_transformers):
    """ده اللي كان بيكسر: local_files_only اتبعت لـpipeline() أو model_kwargs ومعاه الـhub_kwargs."""
    monkeypatch.setenv("GOVSHIELD_MODELS_LOCK", lock(tmp_path, SHA))
    ner._get_pipe(MODEL)
    task, kw = _by_kind(fake_transformers)["pipeline"]
    assert task == "ner" and kw["aggregation_strategy"] == "simple"
    assert kw["model"].kind == "model" and kw["tokenizer"].kind == "tokenizer"
    assert not ({"local_files_only", "model_kwargs", "revision"} & set(kw))


def test_online_mode_only_when_explicitly_disabled(tmp_path, monkeypatch, fake_transformers):
    monkeypatch.setenv("GOVSHIELD_MODELS_LOCK", lock(tmp_path, SHA))
    monkeypatch.setenv("GOVSHIELD_OFFLINE", "0")
    ner._get_pipe(MODEL)
    got = _by_kind(fake_transformers)
    for kind in ("config", "tokenizer", "model"):
        assert got[kind][1]["local_files_only"] is False and got[kind][1]["revision"] == SHA
    assert "HF_HUB_OFFLINE" not in os.environ


def test_branch_in_lock_stops_detection_instead_of_running(tmp_path, monkeypatch, fake_transformers):
    monkeypatch.setenv("GOVSHIELD_MODELS_LOCK", lock(tmp_path, "main"))
    with pytest.raises(ModelPinError):
        NerRecognizer(MODEL, "t").find("احمد علي", "احمد علي")
    assert fake_transformers.calls == []                  # الموديل ماتحمّلش أصلاً


def test_loaded_commit_must_match_pinned_sha(tmp_path, monkeypatch, fake_transformers):
    monkeypatch.setenv("GOVSHIELD_MODELS_LOCK", lock(tmp_path, SHA))
    fake_transformers.config_commit = "b" * 40            # الملفات جاية من commit تاني
    with pytest.raises(ModelPinError):
        ner._get_pipe(MODEL)
    ner._pipes.clear()
    fake_transformers.config_commit = SHA                  # مطابق: تمام
    ner._get_pipe(MODEL)
    ner._pipes.clear()
    fake_transformers.config_commit = None                 # النسخة مش بتعرّف الـhash: مش سبب للرفض
    ner._get_pipe(MODEL)


# ---------------- فلترة نتايج الموديل ----------------
def _recognizer_with(monkeypatch, entities):
    monkeypatch.setattr(ner, "_get_pipe", lambda name: (lambda piece: entities))
    return NerRecognizer("any/model", "t")


def _ent(group, start, end, score=0.9):
    return {"entity_group": group, "score": score, "start": start, "end": end}


def test_arabic_model_label_PERS_is_accepted_and_english_PER_too(monkeypatch):
    text = "زار محمد القاهرة"
    rec = _recognizer_with(monkeypatch, [_ent("PERS", 4, 8), _ent("LOC", 9, 16)])
    assert [d.value for d in rec.find(text, text)] == ["محمد"]
    text2 = "John Smith lives in London"
    rec = _recognizer_with(monkeypatch, [_ent("PER", 0, 10), _ent("LOC", 20, 26)])
    assert [d.value for d in rec.find(text2, text2)] == ["John Smith"]


def test_single_character_spans_are_dropped(monkeypatch):
    text = "السيرفر على 10.0.0.1"
    rec = _recognizer_with(monkeypatch, [_ent("PERS", 1, 2), _ent("PERS", 9, 10)])   # "س" و"ع"
    assert rec.find(text, text) == []
    rec = _recognizer_with(monkeypatch, [_ent("PERS", 0, 7)])                          # كلمة كاملة تفضل
    assert len(rec.find(text, text)) == 1


def test_none_disables_model_without_lock(monkeypatch, fake_transformers):
    monkeypatch.setenv("GOVSHIELD_MODELS_LOCK", "/does/not/exist.json")
    assert NerRecognizer("none", "t").find("احمد", "احمد") == []
