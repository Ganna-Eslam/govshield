import json
import os
import re

from base import Detection, Recognizer

# "none" = يوقف الموديل ده
AR_MODEL = os.environ.get("GOVSHIELD_NER_MODEL", "CAMeL-Lab/bert-base-arabic-camelbert-da-ner")
EN_MODEL = os.environ.get("GOVSHIELD_NER_MODEL_EN", "dslim/bert-base-NER")
MIN_SCORE = float(os.environ.get("GOVSHIELD_NER_MIN_SCORE", "0.0"))
# أقل طول (بالحروف) لاسم يطلع من الموديل. الموديل العربي أحياناً بيرجّع حرف واحد من وسط كلمة ("س" من "السيرفر")
MIN_CHARS = int(os.environ.get("GOVSHIELD_NER_MIN_CHARS", "2"))
CHUNK = 400  # حروف. الموديل بياخد 512 token بالكتير

# الموديل الإنجليزي بيشتغل بس لما النص فيه كلمات لاتينية
LATIN_WORD = re.compile(r"[A-Za-z]{3,}")

# ---------------- تثبيت الموديلات (Pinning) ----------------
# كل موديل لازم يتحدد بـ commit SHA كامل (40 حرف hex صغير). Branch أو Tag (main, v1.0, ...) مرفوض.
SHA40 = re.compile(r"^[0-9a-f]{40}$")
DEFAULT_LOCK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "models.lock.json")


class ModelPinError(RuntimeError):
    """موديل مش مثبّت صح: التشغيل بيقف (fail-closed) بدل ما يشتغل بنسخة غير معروفة."""


def load_lock(path=None):
    path = path or os.environ.get("GOVSHIELD_MODELS_LOCK", DEFAULT_LOCK)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        raise ModelPinError(f"models lock file not found: {path}") from None
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, dict):
        raise ModelPinError("models lock file must look like {\"models\": {repo: sha}}")
    return models


def pinned_revision(model_name, lock_path=None):
    models = load_lock(lock_path)
    if model_name not in models:
        raise ModelPinError(f"model {model_name!r} is not pinned in the lock file")
    rev = models[model_name]
    if not isinstance(rev, str) or not SHA40.fullmatch(rev):
        raise ModelPinError(
            f"revision for {model_name!r} must be a full 40-char lowercase commit SHA "
            f"(branches and tags are rejected)")
    return rev


def _offline():
    return os.environ.get("GOVSHIELD_OFFLINE", "1") != "0"   # الافتراضي: offline


_pipes = {}


def _get_pipe(model_name):
    rev = pinned_revision(model_name)          # يرمي ModelPinError لو مش مثبّت صح
    key = (model_name, rev)
    if key not in _pipes:
        offline = _offline()
        if offline:
            # لازم قبل أول import لـ transformers
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["TRANSFORMERS_OFFLINE"] = "1"
        from transformers import (AutoConfig, AutoModelForTokenClassification,
                                  AutoTokenizer, pipeline)

        # الـconfig والـtokenizer والـmodel بيتحمّلوا كلهم من نفس الـSHA. local_files_only بيتحدد هنا بس
        # (مش في pipeline() ولا model_kwargs: ده اللي كان بيسبب "multiple values for local_files_only").
        common = dict(revision=rev, local_files_only=offline, trust_remote_code=False)
        config = AutoConfig.from_pretrained(model_name, **common)

        # تأكيد إضافي: الملفات اللي اتحمّلت فعلاً من الـcommit المثبّت (لو النسخة بتعرّف الـhash)
        got = getattr(config, "_commit_hash", None)
        if got and got != rev:
            raise ModelPinError(f"{model_name!r}: loaded commit does not match the pinned SHA")

        tokenizer = AutoTokenizer.from_pretrained(model_name, **common)
        model = AutoModelForTokenClassification.from_pretrained(model_name, config=config, **common)
        _pipes[key] = pipeline("ner", model=model, tokenizer=tokenizer, aggregation_strategy="simple")
    return _pipes[key]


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
        nlp = _get_pipe(self.model_name)  # لو فشل التحميل/التثبيت بيرمي Exception فالـpipeline تعمل Block
        out = []
        for s, e in _chunks(text):
            piece = text[s:e]
            if not piece.strip():
                continue
            for ent in nlp(piece):
                # الإنجليزي بيرجّع PER والعربي (CAMeL) بيرجّع PERS: startswith("PER") بيقبل الاتنين
                if not ent["entity_group"].upper().startswith("PER"):
                    continue
                if ent["score"] < MIN_SCORE:
                    continue
                a, b = s + ent["start"], s + ent["end"]
                if len(text[a:b].strip()) < MIN_CHARS:
                    continue
                out.append(Detection("PERSON", a, b, text[a:b], float(ent["score"]), self.source))
        return out
