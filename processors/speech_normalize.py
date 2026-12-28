"""Turn spoken-style text into written-style text, so the masking engine can see it.

    "صف واحد صفر واحد اثنان ..."      -> "01012..."
    "ali at example dot com"          -> "ali@example.com"

Only LONG runs of number words are converted. "عندي ثلاثة ملفات" stays as it is.
"""
import re

MIN_DIGITS = 4         # shorter runs are ordinary counting: leave them alone
MIN_DIGITS_WEAK = 7    # needed when the run holds a word that is only maybe a number

_UNITS = {
    0: "صفر زيرو zero", 1: "واحد واحده one", 2: "اثنان اثنين اتنين two",
    3: "ثلاثه تلاته ثلاث three", 4: "اربعه اربع four", 5: "خمسه خمس five",
    6: "سته ست six", 7: "سبعه سبع seven", 8: "ثمانيه تمانيه تمنيه ثماني eight",
    9: "تسعه تسع nine", 10: "عشره عشر ten",
    11: "احداشر حداشر eleven", 12: "اتناشر اثناعشر twelve", 13: "تلتاشر تلاتاشر thirteen",
    14: "اربعتاشر fourteen", 15: "خمستاشر خمسطاشر fifteen", 16: "ستاشر سطاشر sixteen",
    17: "سبعتاشر سبعطاشر seventeen", 18: "تمنتاشر تمانتاشر eighteen", 19: "تسعتاشر nineteen",
    20: "عشرين عشرون twenty", 30: "ثلاثين تلاتين ثلاثون thirty", 40: "اربعين اربعون forty",
    50: "خمسين خمسون fifty", 60: "ستين ستون sixty", 70: "سبعين سبعون seventy",
    80: "ثمانين تمانين ثمانون eighty", 90: "تسعين تسعون ninety",
    100: "ميه مئه مائه", 200: "ميتين مئتين مائتين", 300: "تلتميه ثلاثمائه ثلاثمئه",
    400: "ربعميه اربعمائه اربعمئه", 500: "خمسميه خمسمائه خمسمئه", 600: "ستميه ستمائه ستمئه",
    700: "سبعميه سبعمائه سبعمئه", 800: "تمنميه ثمانمائه ثمانمئه", 900: "تسعميه تسعمائه تسعمئه",
}
NUMBERS = {word: value for value, words in _UNITS.items() for word in words.split()}

# Whisper mishearings that are also real words: count them only inside a long number.
WEAK = {"صف": 0, "سفر": 0, "oh": 0}

_MARKS = re.compile("[\u064b-\u0652\u0670\u0640]")          # vowel marks and tatweel
_LETTERS = str.maketrans("أإآىة", "ااايه")
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_TOKEN = re.compile(r"\d+|[^\W\d_]+(?:[\u064b-\u0652\u0670]+[^\W\d_]*)*")
_GAP = re.compile(r"[\s,،.\-]*")                              # allowed between two number words


def _fold(word):
    return _MARKS.sub("", word).translate(_LETTERS).lower()


def _read(token):
    """token -> (value or digit string, joined by "و", weak) or None when it is not a number."""
    if token.isdigit():
        return token.translate(_DIGITS), False, False
    word = _fold(token)
    for text, joined in ((word, False), (word[1:] if word.startswith("و") else "", True)):
        if text in NUMBERS:
            return NUMBERS[text], joined, False
        if text in WEAK:
            return WEAK[text], joined, True
    return None


def _to_digits(items):
    """[5, "and" 20] -> "25", [100, "and" 5, "and" 20] -> "125", [0, 1, 0] -> "010"."""
    out = []
    for value, joined, _weak in items:
        last = out[-1] if out else None
        if isinstance(value, int) and isinstance(last, int):
            if joined and 1 <= last % 100 <= 9 and 20 <= value <= 90:      # five and twenty
                out[-1] = last + value
                continue
            if last >= 100 and last % 100 == 0 and 1 <= value < 100:       # hundred (and) five
                out[-1] = last + value
                continue
            if not joined and 20 <= last % 100 <= 90 and last % 10 == 0 and 1 <= value <= 9 \
                    and last < 100 and _weak is None:                      # English "twenty five"
                out[-1] = last + value
                continue
        out.append(value)
    return "".join(str(v) for v in out)


def spoken_numbers(text):
    """Replace every long run of number words with its digits."""
    runs, current, end = [], [], 0
    for m in _TOKEN.finditer(text):
        item = _read(m.group())
        if current and (item is None or not _GAP.fullmatch(text, end, m.start())):
            runs.append(current)
            current = []
        if item is not None:
            is_english = m.group().isascii() and not m.group().isdigit()
            if is_english and not item[2]:
                item = (item[0], False, None)                 # None marks an English word
            current.append((m.start(), m.end(), item))
            end = m.end()
    if current:
        runs.append(current)

    for run in reversed(runs):                                # from the end: offsets stay valid
        items = [r[2] for r in run]
        if all(isinstance(i[0], str) for i in items):
            continue                                          # already digits, nothing was spoken
        digits = _to_digits(items)
        need = MIN_DIGITS_WEAK if any(i[2] for i in items) else MIN_DIGITS
        if len(digits) >= need:
            text = text[:run[0][0]] + digits + text[run[-1][1]:]
    return text


_TLD = r"(?:com|net|org|edu|gov|info|eg)"
_DOT = r"\s*(?:\.|\s(?:dot|دوت|نقطة|نقطه)\s)\s*"
_NAME = r"[A-Za-z0-9_\-]+"
_AT_EMAIL = re.compile(
    rf"\b({_NAME}(?:{_DOT}{_NAME})*)\s+(?:at|آت|ات|أت)\s+({_NAME}(?:{_DOT}{_NAME})*{_DOT}{_TLD})\b", re.I)
_GLUED_EMAIL = re.compile(rf"\b([A-Za-z0-9._\-]{{2,}})at([A-Za-z0-9\-]{{2,}}(?:\.[a-z]+)?\.{_TLD})\b", re.I)
_EMAIL_HINT = re.compile(r"e-?mail|\bmail\b|[إا]يميل|بريد", re.I)
_LEAD = {"at", "is", "me", "email", "mail", "to", "on", "address", "my"}
_MAIL_SIGN = re.compile(r"\s(?:dot|دوت|نقطة|نقطه)\s|\b(?:gmail|yahoo|hotmail|outlook|icloud)\b", re.I)


def spoken_emails(text):
    def clean(part):
        return re.sub(r"\s+", "", re.sub(r"\s(?:dot|دوت|نقطة|نقطه)\s", ".", part, flags=re.I))

    hint = bool(_EMAIL_HINT.search(text))

    def join(m):                       # "look at chatgpt.com" is not an address
        if m[1].lower() in _LEAD or not (hint or _MAIL_SIGN.search(m[0])):
            return m[0]
        return f"{clean(m[1])}@{clean(m[2])}"

    text = _AT_EMAIL.sub(join, text)
    if hint:       # "hassanatexample.com": only when the sentence is about email
        text = _GLUED_EMAIL.sub(lambda m: f"{m[1]}@{m[2]}", text)
    return text


def normalize_speech(text):
    return spoken_emails(spoken_numbers(text))


def _edge_is_number(text, last):
    tokens = _TOKEN.findall(text)
    return bool(tokens) and _read(tokens[-1 if last else 0]) is not None


def normalize_segments(segments, max_gap=3.0):
    """Normalize Whisper segments. A number cut between two segments is joined first."""
    merged = []
    for seg in segments:
        prev = merged[-1] if merged else None
        if prev and seg["start"] - prev["end"] <= max_gap \
                and _edge_is_number(prev["text"], True) and _edge_is_number(seg["text"], False):
            prev["text"] = prev["text"].rstrip(" .،,") + " " + seg["text"]
            prev["end"] = seg["end"]
            prev["low_confidence"] = prev["low_confidence"] or seg["low_confidence"]
        else:
            merged.append(dict(seg))
    for seg in merged:
        seg["text"] = normalize_speech(seg["text"])
    return merged