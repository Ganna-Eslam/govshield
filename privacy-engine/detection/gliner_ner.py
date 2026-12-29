"""GLiNER recognizer for names and addresses (Arabic + English).

Chosen by the bake-off in eval/ner_bakeoff (urchade/gliner_multi_pii-v1, threshold 0.3).
Opt-in, because it needs the `gliner` package and a local model cache:

    $env:GOVSHIELD_GLINER_MODEL = "urchade/gliner_multi_pii-v1"

Safety rules (same spirit as ner.py):
  * runs OFFLINE only, from the local cache, at the exact commit pinned in models.lock.json
  * the model it depends on (the encoder named in gliner_config.json) must be pinned too, and the
    cached copy must be that exact commit
  * any load or run failure raises, so the pipeline blocks instead of sending text unchecked
"""
import json
import os

from base import Detection, Recognizer
from ner import ModelPinError, _offline, pinned_revision

GLINER_MODEL = os.environ.get("GOVSHIELD_GLINER_MODEL", "none")      # "none" = off
GLINER_THRESHOLD = float(os.environ.get("GOVSHIELD_GLINER_THRESHOLD", "0.3"))
DEFAULT_LABELS = "person,full name,address,street address"
GLINER_LABELS = tuple(x.strip() for x in os.environ.get("GOVSHIELD_GLINER_LABELS", DEFAULT_LABELS).split(",") if x.strip())
WINDOW = 300     # characters per model call (the model reads about 384 tokens)
OVERLAP = 60     # windows overlap so a name or address on the border is seen whole
MIN_CHARS = 2

_TYPE = {"person": "PERSON", "full name": "PERSON", "name": "PERSON",
         "address": "ADDRESS", "street address": "ADDRESS"}

_models = {}


def _hub_cache():
    from huggingface_hub import constants
    return constants.HF_HUB_CACHE


def _snapshot(model_name, rev):
    from huggingface_hub import snapshot_download
    return snapshot_download(model_name, revision=rev, local_files_only=True)


def _check_dependency(dep):
    """The encoder GLiNER loads by name must be the pinned commit (offline lookups use refs/main)."""
    want = pinned_revision(dep)
    ref = os.path.join(_hub_cache(), "models--" + dep.replace("/", "--"), "refs", "main")
    try:
        with open(ref, encoding="utf-8") as f:
            have = f.read().strip()
    except OSError:
        raise ModelPinError(f"{dep!r} (needed by GLiNER) is not in the local cache") from None
    if have != want:
        raise ModelPinError(f"{dep!r} in the cache is not the pinned commit")


def _as_token_dict(special_tokens):
    """transformers 5 saves tokenizer_config 'extra_special_tokens' as a list; transformers 4 wants a name->token dict."""
    if isinstance(special_tokens, (list, tuple)):
        return {"extra_special_token_%d" % i: tok for i, tok in enumerate(special_tokens)}
    return special_tokens


def _compat_extra_special_tokens():
    """The pinned GLiNER model was saved with transformers 5, the packaged app runs transformers 4.x.
    Reading that list the old way raises (AttributeError: 'list' object has no attribute 'keys'), and the
    pipeline then blocks every request. Make the old reader accept the list. Does nothing on transformers 5."""
    import transformers
    if int(transformers.__version__.split(".")[0]) >= 5:
        return
    from transformers import tokenization_utils_base as base
    cls = base.PreTrainedTokenizerBase
    orig = cls._set_model_specific_special_tokens
    if getattr(orig, "_govshield_compat", False):
        return

    def fixed(self, special_tokens):
        return orig(self, _as_token_dict(special_tokens))

    fixed._govshield_compat = True
    cls._set_model_specific_special_tokens = fixed


def _load(model_name):
    if not _offline():
        raise ModelPinError("GLiNER runs offline from the pinned local cache only (GOVSHIELD_OFFLINE must not be 0)")
    rev = pinned_revision(model_name)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    path = _snapshot(model_name, rev)
    if os.path.basename(os.path.normpath(path)) != rev:
        raise ModelPinError(f"{model_name!r}: the cached snapshot is not the pinned commit")
    try:
        with open(os.path.join(path, "gliner_config.json"), encoding="utf-8") as f:
            dep = json.load(f).get("model_name")
    except (OSError, ValueError):
        raise ModelPinError(f"{model_name!r}: gliner_config.json is missing or unreadable") from None
    if isinstance(dep, str) and "/" in dep and not os.path.isdir(dep):
        _check_dependency(dep)
    _compat_extra_special_tokens()
    from gliner import GLiNER
    return GLiNER.from_pretrained(path, local_files_only=True)


def _get_model(model_name):
    rev = pinned_revision(model_name)
    key = (model_name, rev)
    if key not in _models:
        _models[key] = _load(model_name)
    return _models[key]


def _windows(n):
    start = 0
    while start < n:
        end = min(start + WINDOW, n)
        yield start, end
        if end >= n:
            break
        start = end - OVERLAP


class GlinerRecognizer(Recognizer):
    entity = "PERSON"          # also yields ADDRESS
    pack = "core"
    probabilistic = True       # a guess, not a rule: skipped by the output validator (see detect(ml=False))

    def __init__(self, model_name=None, threshold=None, labels=None):
        self.model_name = GLINER_MODEL if model_name is None else model_name
        self.threshold = GLINER_THRESHOLD if threshold is None else threshold
        self.labels = tuple(GLINER_LABELS if labels is None else labels)
        bad = [l for l in self.labels if l.lower() not in _TYPE]
        if bad:
            raise ValueError(f"unsupported GLiNER labels {bad}; use only {sorted(_TYPE)}")
        self.source = "gliner"

    def find(self, text, norm):
        if self.model_name.lower() == "none":
            return []
        model = _get_model(self.model_name)       # raises -> the pipeline blocks
        out = []
        for s, e in _windows(len(text)):
            piece = text[s:e]
            if not piece.strip():
                continue
            for ent in model.predict_entities(piece, list(self.labels), threshold=self.threshold):
                typ = _TYPE.get(str(ent.get("label", "")).lower())
                if typ is None:
                    continue
                a, b = s + int(ent["start"]), s + int(ent["end"])
                if len(text[a:b].strip()) < MIN_CHARS:
                    continue
                out.append(Detection(typ, a, b, text[a:b], float(ent.get("score", 1.0)), self.source))
        return out
