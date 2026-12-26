"""Words a model may take for a person's name although they are not one: cities, governorates, countries
and the plain words of a question ("الاسماء", "names", "city").

A model (GLiNER, the NER models) guesses, and an unfamiliar place such as Mansoura or Tanta can come back as
PERSON. detect() drops such a PERSON guess when the whole text of it is in not_names.txt. It never touches a
name from the name dictionary or any rule, so a real name still gets its token; only a guess that is a known
place or word is let go.

Edit not_names.txt to add or remove words (GOVSHIELD_NOT_NAMES points at another file).
"""
import os
import re
import shlex
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_AR = str.maketrans("\u0623\u0625\u0622\u0629\u0649", "\u0627\u0627\u0627\u0647\u064a")
_MARKS = re.compile(r"[\u064b-\u0652\u0640]")           # tashkeel and tatweel
_EDGE = re.compile(r"^[\W_]+|[\W_]+$")

# the sources that guess; a hit from the name dictionary or a rule is never dropped
MODEL_SOURCES = {"gliner", "ner-ar", "ner-en"}


def _norm(text: str) -> str:
    text = _MARKS.sub("", str(text)).translate(_AR).lower()
    text = _EDGE.sub("", " ".join(text.split()))
    return text


def _load(path) -> set:
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError:
        return set()
    words = set()
    for line in raw.splitlines():
        line = line.split("#")[0]
        try:
            parts = shlex.split(line)
        except ValueError:
            parts = line.split()
        for part in parts:
            n = _norm(part)
            if n:
                words.add(n)
    return words


NOT_NAMES = _load(os.environ.get("GOVSHIELD_NOT_NAMES", _HERE / "not_names.txt"))


def _variants(n: str):
    yield n
    if n.startswith("\u0627\u0644") and len(n) > 3:        # "ال" in front: المنصورة -> منصورة
        yield n[2:]
    if n.startswith("el ") or n.startswith("al "):
        yield n[3:]


def is_not_name(value: str) -> bool:
    n = _norm(value)
    return bool(n) and any(v in NOT_NAMES for v in _variants(n))


# a model also takes the field label itself ("العنوان:") for an address. Only that word is let go: a city or
# any other address guess of a model is still hidden
ADDRESS_LABELS = {"العنوان", "عنوان", "العناوين", "عنواني", "address", "addresses", "my address"}


def _is_address_label(value: str) -> bool:
    return _norm(value) in {_norm(x) for x in ADDRESS_LABELS}


def drop_false_people(detections):
    """The detections without the PERSON guesses of a model that are a known place or word, and the
    ADDRESS guesses that are only the word "address"."""
    return [d for d in detections
            if not (d.source in MODEL_SOURCES and
                    ((d.type == "PERSON" and is_not_name(d.value)) or
                     (d.type == "ADDRESS" and _is_address_label(d.value))))]


_WORDCH = re.compile(r"\w", re.UNICODE)


def widen_to_word(detections, text):
    """A model sometimes returns only the start of a word (Tanta -> Tan). For a PERSON guess of a model the
    span grows to the whole word, so the not_names check sees "Tanta" and a real name is hidden whole."""
    for d in detections:
        if d.type != "PERSON" or d.source not in MODEL_SOURCES:
            continue
        s, e = d.start, d.end
        while s > 0 and _WORDCH.match(text[s - 1]) and _WORDCH.match(text[s]):
            s -= 1
        while e < len(text) and _WORDCH.match(text[e]) and _WORDCH.match(text[e - 1]):
            e += 1
        if (s, e) != (d.start, d.end):
            d.start, d.end, d.value = s, e, text[s:e]
    return detections
