import os
import re

from base import Detection, Recognizer

# Runtime is offline: nothing is fetched from the Hugging Face Hub while the app runs.
# The pinned models must already be in the local cache (see tools/download_models.py).
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

# "none" disables a model
AR_MODEL = os.environ.get("GOVSHIELD_NER_MODEL", "CAMeL-Lab/bert-base-arabic-camelbert-da-ner")
EN_MODEL = os.environ.get("GOVSHIELD_NER_MODEL_EN", "dslim/bert-base-NER")
MIN_SCORE = float(os.environ.get("GOVSHIELD_NER_MIN_SCORE", "0.0"))
CHUNK = 400  # characters; the model takes 512 tokens at most

# Only these exact commits can be loaded. Adding or changing one is a reviewed code change.
PINNED = {
    "CAMeL-Lab/bert-base-arabic-camelbert-da-ner": {
        "revision": "36e7d767d339b7ed97e8861245db2aef8cb4aa03",
        "weights": "pytorch_model.bin",
    },
    "dslim/bert-base-NER": {
        "revision": "d1a3e8f13f8c3566299d95fcfc9a8d2382a9affc",
        "weights": "model.safetensors",
    },
}
_SHA = re.compile(r"[0-9a-f]{40}")

# The English model only runs when the text contains Latin words
LATIN_WORD = re.compile(r"[A-Za-z]{3,}")

_pipes = {}


def check_revision(rev):
    """Accept only a full 40-character commit sha; branches, tags and short shas are refused."""
    if not isinstance(rev, str) or not _SHA.fullmatch(rev):
        raise ValueError("model revision must be a full 40-character commit sha")
    return rev


def resolve_revision(model_name):
    spec = PINNED.get(model_name)
    if spec is None:
        raise ValueError(f"model {model_name!r} has no pinned revision; add it to PINNED after reviewing it")
    return check_revision(spec["revision"])


def _get_pipe(model_name):
    if model_name not in _pipes:
        rev = resolve_revision(model_name)
        try:
            from transformers import pipeline
            _pipes[model_name] = pipeline("ner", model=model_name, revision=rev,
                                          aggregation_strategy="simple")
        except OSError as e:
            raise RuntimeError(f"model {model_name} @ {rev[:8]} is not in the local cache; "
                               "run: py tools\\download_models.py") from e
    return _pipes[model_name]


def _chunks(text, size=CHUNK):
    start, n = 0, len(text)
    while start < n:
        end = min(start + size, n)
        if end < n:
            cut = text.rfind(" ", start, end)
            if cut > start:
                end = cut
        yield start, end
        start = end


class NerRecognizer(Recognizer):
    entity = "PERSON"
    pack = "core"

    def __init__(self, model_name, source, only_if=None):
        self.model_name = model_name
        self.source = source
        self.only_if = only_if

    def find(self, text, norm):
        if self.model_name.lower() == "none":
            return []
        if self.only_if and not self.only_if.search(text):
            return []
        nlp = _get_pipe(self.model_name)  # any failure raises, so protect() blocks (fail-closed)
        out = []
        for s, e in _chunks(text):
            piece = text[s:e]
            if not piece.strip():
                continue
            for ent in nlp(piece):
                if not ent["entity_group"].upper().startswith("PER"):
                    continue
                if ent["score"] < MIN_SCORE:
                    continue
                a, b = s + ent["start"], s + ent["end"]
                out.append(Detection("PERSON", a, b, text[a:b], float(ent["score"]), self.source))
        return out
