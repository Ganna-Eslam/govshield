import contextlib
import os
import re
import threading

from base import (Detection, Recognizer, RegexRecognizer,
                  egypt_nid_ok, luhn_ok, iban_ok)

from normalize import normalize as normalize_text

from merge import merge_detections

from ner import NerRecognizer, AR_MODEL, EN_MODEL, LATIN_WORD

from gliner_ner import GlinerRecognizer

from generic_detectors import GENERIC_RECOGNIZERS

from egypt_detectors import EGYPT_RECOGNIZERS

from packs import PACK_RECOGNIZERS

import names as names_mod
from names import NameRecognizer, norm_ar  # noqa: F401  (norm_ar بيستخدمه file_masker)

from not_names import drop_false_people, widen_to_word

SEP = r"[\s\-.]?"          # مسافة أو شرطة أو نقطة (010.1234.5678)

# للتوافق: validation/validate.py بيستورد normalize من هنا (تحويل الأرقام العربي->إنجليزي بنفس الطول)
AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def normalize(text: str) -> str:
    return text.translate(AR_DIGITS)

# الـPacks المفعلة. تتغير بمتغير بيئة: GOVSHIELD_PACKS=core,finance,health
ENABLED_PACKS = set(os.environ.get("GOVSHIELD_PACKS", "core,finance,hr,gov,health").split(","))

# للتوافق: الـGUI كان بيغيّر detect.STRICT_NAMES. دلوقتي الحقيقي في names.STRICT_NAMES.
STRICT_NAMES = names_mod.STRICT_NAMES

# ---------------- Registry ----------------
REGISTRY: list[Recognizer] = [
    # core
    RegexRecognizer("PHONE", r"(?<!\d)(?:\+?20" + SEP + r"|0)1[0125](?:" + SEP + r"\d){8}(?!\d)",
                    pack="core", confidence=0.95),
    RegexRecognizer("EMAIL", r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", pack="core", confidence=0.99),
    NameRecognizer(),
    NerRecognizer(AR_MODEL, "ner-ar"),
    NerRecognizer(EN_MODEL, "ner-en", only_if=LATIN_WORD),
    GlinerRecognizer(),                     # أسماء وعناوين (اختياري: GOVSHIELD_GLINER_MODEL)
    RegexRecognizer("SECRET", r"\bAKIA[0-9A-Z]{16}\b", pack="core", confidence=0.99),
    RegexRecognizer("SECRET", r"\bsk-[A-Za-z0-9_\-]{20,}", pack="core", confidence=0.95),
    RegexRecognizer("SECRET",
                    r"(?:password|passwd|pwd|كلمة\s*(?:السر|المرور))\s*[:=]\s*\S+",
                    pack="core", confidence=0.9, flags=re.IGNORECASE),
    # finance
    RegexRecognizer("CARD", r"(?<!\d)(?:\d[ \-]?){12,18}\d(?!\d)",
                    pack="finance", validator=luhn_ok, require_valid=True),
    RegexRecognizer("IBAN", r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b",
                    pack="finance", validator=iban_ok, require_valid=True),
]

REGISTRY.extend(GENERIC_RECOGNIZERS)
REGISTRY.extend(EGYPT_RECOGNIZERS)
REGISTRY.extend(PACK_RECOGNIZERS)


_LOCAL = threading.local()


@contextlib.contextmanager
def rules_only():
    """Inside this block detect() skips the probabilistic recognizers (GLiNER). The output validator uses it:
    a model that guesses must not veto a text whose real findings were already masked. It is a context, not an
    argument, so callers (and tests) that replace detect() with a one-argument function keep working."""
    prev = getattr(_LOCAL, "rules_only", False)
    _LOCAL.rules_only = True
    try:
        yield
    finally:
        _LOCAL.rules_only = prev


def detect(text: str, ml: bool = True) -> list[Detection]:
    """ml=False skips the probabilistic recognizers (GLiNER). The output validator uses that: a model that guesses
    must not veto a text whose real findings were already masked."""
    nt = normalize_text(text)          # أرقام عربي->إنجليزي + حذف الحروف الخفية + خريطة offsets
    found = []
    for r in REGISTRY:
        if r.pack in ENABLED_PACKS and (ml and not getattr(_LOCAL, "rules_only", False) or not getattr(r, "probabilistic", False)):
            found.extend(r.find(nt.text, nt.text))

    # رجّعي كل كشف لمكانه في النص الأصلي (عشان الـmasking يمسح الصح)
    mapped = []
    for d in found:
        if d.end <= d.start:
            continue
        s, e = nt.to_original_span(d.start, d.end)
        d.start, d.end, d.value = s, e, text[s:e]
        mapped.append(d)

    # a model's PERSON guess that is a known city or a plain word of the question is let go
    return merge_detections(drop_false_people(widen_to_word(mapped, text)), text)
