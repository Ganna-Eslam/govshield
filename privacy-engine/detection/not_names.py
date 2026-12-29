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

# the governorates and cities in not_names.txt (the sections headed "محافظات مصر" and "مدن وأحياء"). A place is not a
# person's name, but it IS an address: it must still be hidden (countries are not part of this set).
_PLACE_SECTIONS = ("\u0645\u062d\u0627\u0641\u0638\u0627\u062a \u0645\u0635\u0631", "\u0645\u062f\u0646 \u0648\u0623\u062d\u064a\u0627\u0621")


def _load_places(path) -> set:
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError:
        return set()
    words, inside = set(), False
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith("#"):
            inside = any(h in s for h in _PLACE_SECTIONS)
            continue
        if not inside:
            continue
        try:
            parts = shlex.split(s)
        except ValueError:
            parts = s.split()
        words.update(n for n in (_norm(p) for p in parts) if n)
    return words


PLACES = _load_places(os.environ.get("GOVSHIELD_NOT_NAMES", _HERE / "not_names.txt"))


# one letter glued to a word: "باسمي" (ب+اسمي), "ورقمي" (و+رقمي), "للعنوان"; the rest must still be 4+ letters
_PREFIXES = ("\u0648\u0627\u0644", "\u0628\u0627\u0644", "\u0641\u0627\u0644", "\u0643\u0627\u0644", "\u0644\u0644",
             "\u0648", "\u0641", "\u0628", "\u0644", "\u0643")


def _variants(n: str):
    yield n
    if n.startswith("\u0627\u0644") and len(n) > 3:        # "ال" in front: المنصورة -> منصورة
        yield n[2:]
    if n.startswith("el ") or n.startswith("al "):
        yield n[3:]
    for p in _PREFIXES:
        if n.startswith(p) and len(n) - len(p) >= 4:
            rest = n[len(p):]
            yield rest
            if p.endswith("\u0627\u0644"):                  # بالمنصورة -> المنصورة
                yield "\u0627\u0644" + rest
            if rest.startswith("\u0627\u0644") and len(rest) > 5:
                yield rest[2:]
            break


def _one_word(n: str) -> bool:
    return any(v in NOT_NAMES for v in _variants(n))


def is_place(value: str) -> bool:
    """A governorate or a city from the list (also with a glued "ال"/"ب"/"في" prefix): masked as an address."""
    n = _norm(value)
    return bool(n) and any(v in PLACES for v in _variants(n))


def is_not_name(value: str) -> bool:
    n = _norm(value)
    if not n:
        return False
    if _one_word(n):
        return True
    words = n.split()
    # a short phrase made only of such words ("رقمي القومي", "my phone number") is not a name either
    return 1 < len(words) <= 4 and all(_one_word(w) for w in words)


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
