"""A model that takes a city or a plain word for a person is not believed; a real name still is."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for sub in ("detection", "masking", "validation", "vault", "policy"):
    sys.path.insert(0, os.path.join(HERE, "..", "privacy-engine", sub))

import detect as detect_mod  # noqa: E402
from base import Detection, Recognizer  # noqa: E402
from not_names import drop_false_people, is_not_name  # noqa: E402


class _Guess(Recognizer):
    """Stands in for GLiNER: calls every listed word a person."""
    entity = "PERSON"
    pack = "core"
    probabilistic = True

    def __init__(self, words, source="gliner"):
        self.words, self.source = words, source

    def find(self, text, norm):
        out = []
        for w in self.words:
            i = text.find(w)
            if i >= 0:
                out.append(Detection("PERSON", i, i + len(w), w, 0.9, self.source))
        return out


def _people(text, words, source="gliner"):
    old = detect_mod.REGISTRY[:]
    detect_mod.REGISTRY[:] = [_Guess(words, source)]
    try:
        return [d.value for d in detect_mod.detect(text) if d.type == "PERSON"]
    finally:
        detect_mod.REGISTRY[:] = old


def test_known_places_and_words_are_not_names():
    for w in ("Mansoura", "Tanta", "tanta", "المنصورة", "طنطا", "Port Said", "Cairo",
              "الاسماء", "الأسماء", "names", "El Mansoura"):
        assert is_not_name(w), w


def test_real_names_are_still_names():
    for w in ("Mona Samir", "Omar Hassan", "منى سمير", "Alex", "Jordan", "Nour"):
        assert not is_not_name(w), w


def test_a_models_guess_that_is_a_city_is_dropped():
    text = "Omar Hassan lives in Mansoura and Nour Ibrahim in Tanta"
    assert _people(text, ["Mansoura", "Tanta", "Omar Hassan"]) == ["Omar Hassan"]


def test_the_plain_word_of_a_question_is_dropped():
    assert _people("اديني الاسماء كلها", ["الاسماء"]) == []


def test_a_name_from_the_dictionary_is_never_dropped():
    # same word, but the source is the name dictionary, not a model: it stays
    d = [Detection("PERSON", 0, 7, "Mansoura", 1.0, "dictionary")]
    assert drop_false_people(d) == d


def test_only_person_guesses_are_dropped():
    d = [Detection("ADDRESS", 0, 8, "Mansoura", 0.9, "gliner")]
    assert drop_false_people(d) == d
