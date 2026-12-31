"""A word right after "اسمي" / "my name is" is a name even when no list knows it."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "privacy-engine" / "detection"))
from detect import detect  # noqa: E402


def people(text):
    return [d.value for d in detect(text) if d.type == "PERSON"]


@pytest.mark.parametrize("text, name", [
    ("أهلاً أسمي منا إبراهيم وهذا اجتماع عن المشروع", "منا إبراهيم"),      # real Whisper output for "منى"
    ("أنا اسمي منا", "منا"),
    ("اسمي: زيزي وأعمل في شركة", "زيزي"),
    ("اسمها منا إبراهيم", "منا إبراهيم"),
    ("الاسم: منا إبراهيم", "منا إبراهيم"),
    ("Hello, my name is Zyzy Hassan and I work here", "Zyzy Hassan"),
    ("my name is zyzy", "zyzy"),
])
def test_introduced_name_is_found(text, name):
    assert people(text) == [name]


@pytest.mark.parametrize("text", [
    "عندي ثلاثة ملفات وواحد منا ناقص", "ملف اسمه تقرير", "اسمي مكتوب في الورقة", "اسمي مش موجود في الكشف",
    "my name is not on the list", "the file name is report",
])
def test_ordinary_words_are_left(text):
    assert people(text) == []
