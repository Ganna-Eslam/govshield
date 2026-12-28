import pytest

from processors.speech_normalize import normalize_segments, normalize_speech


@pytest.mark.parametrize("spoken, expected", [
    # real Whisper output from the demo videos
    ("رقم هاتفه صف واحد صف واحد اثنان ثلاثة أربعة خمسة ستة سبعة ثمانية", "رقم هاتفه 01012345678"),
    ("You can email me at sarah.hassanatexample.com.", "You can email me at sarah.hassan@example.com."),
    # Egyptian wording
    ("رقمي صفر عشرة اتنين تلاتة اربعة خمسة ستة سبعة تمانية تسعة", "رقمي 01023456789"),
    ("رقمي صفر حداشر خمسة وعشرين تلاتين مية وعشرين واحد", "رقمي 01125301201"),
    ("رقمي ٠١٠ واحد اتنين تلاتة اربعة خمسة ستة سبعة تمانية", "رقمي 01012345678"),
    ("call zero one two, eight seven six five, four three two one", "call 01287654321"),
    ("code twenty five thirty one", "code 2531"),
    ("ahmed dot ali at gmail dot com", "ahmed.ali@gmail.com"),
    ("ايميلي ahmed at gmail دوت com", "ايميلي ahmed@gmail.com"),
])
def test_spoken_data_is_written(spoken, expected):
    assert normalize_speech(spoken) == expected


@pytest.mark.parametrize("text", [
    "عندي ثلاثة ملفات وواحد منها ناقص",
    "واحد صاحبي جه الساعة خمسة وعشرة",
    "وقفت في صف واحد مع تلاتة",
    "عندي مية خمسة وعشرين كتاب",
    "My phone number is 011-1234-5678.",
    "I have two or three questions",
    "look at chatgpt.com",
    "meet me at example.com",
    "",
])
def test_ordinary_text_is_unchanged(text):
    assert normalize_speech(text) == text


def seg(start, end, text, low=False):
    return {"start": start, "end": end, "source": "speech", "text": text, "low_confidence": low}


def test_number_cut_between_two_segments_is_joined():
    out = normalize_segments([seg(0, 3, "رقمي صفر واحد صفر واحد"),
                              seg(3.5, 7, "اتنين تلاتة اربعة خمسة ستة سبعة تمانية", True)])
    assert len(out) == 1
    assert out[0]["text"] == "رقمي 01012345678"
    assert out[0]["end"] == 7 and out[0]["low_confidence"]


def test_input_segments_are_not_changed():
    segments = [seg(0, 3, "صفر واحد صفر واحد")]
    normalize_segments(segments)
    assert segments[0]["text"] == "صفر واحد صفر واحد"