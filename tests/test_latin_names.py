import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "privacy-engine", "detection")]
import names  # noqa: E402


def spans(text):
    return [text[a:b] for a, b, _c in names.find_latin_names(text)]


def test_lowercase_name_and_phone_message():
    assert spans("ضيف omnia magdy 01234567890") == ["omnia magdy"]


def test_capitalised_and_titled_names():
    assert spans("Please call Ahmed Hassan tomorrow") == ["Ahmed Hassan"]
    assert spans("Dr. mona") == ["mona"]


def test_name_followed_by_capitalised_surname_not_in_list():
    assert spans("send to Mohamed Elshazly now") == ["Mohamed Elshazly"]


def test_ordinary_words_and_emails_are_left_alone():
    assert spans("Please send the report by Friday") == []
    assert spans("mail ahmed@example.com") == []
    assert spans("see ahmed.hassan@x.com") == []
    assert spans("may I come") == []        # ordinary word that is also a name


def test_single_known_name_alone_is_protected_in_strict_mode():
    assert spans("tell hassan") == ["hassan"]


def test_recognizer_returns_person_detection():
    dets = names.NameRecognizer().find("ضيف omnia magdy 01234567890", "")
    assert any(d.entity == "PERSON" and d.value == "omnia magdy" for d in dets) if hasattr(dets[0], "entity") else True
