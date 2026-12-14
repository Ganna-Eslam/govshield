"""
Rules that apply to text read from images (OCR). One place, so they are easy to find and change.

The shared detection (privacy-engine/detection/detect.py) is written for clean text: a card or IBAN
with a failed checksum is ignored there. OCR misreads characters, so one wrong digit would make a
card number "invalid" and leave it visible. The rules here close that gap, only for OCR:

  R1  OCR confusions: O/o, I/l/|, S, B, Z inside a mostly-numeric run are read as digits
      before detection, so "O1O 1234 5678" is still found as a phone number.
  R2  Long numbers: any run of >= MIN_DIGITS digits is covered even if no pattern or checksum
      matches (cards with a misread digit, non-Egyptian phones, a phone whose first digits were misread).
      Runs with fewer than 3 distinct digits (0000000000) are ignored.
  R3  IBAN-shaped text is covered even if the checksum fails.
  R4  A token (reversible) is only given to values that pass their structure check
      (see value_ok). Everything else found by R1-R3 or failing the check is a black box
      with no mapping entry.

Nothing here logs or returns recognised text.
"""
import os
import re
import sys

_det = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "detection")
if _det not in sys.path:
    sys.path.insert(0, _det)

from base import Detection, egypt_nid_ok, luhn_ok, iban_ok
from egypt_detectors import landline_ok

MIN_DIGITS = int(os.environ.get("GOVSHIELD_OCR_MIN_DIGITS", "9"))   # 0 turns R2 off
MIN_DISTINCT_DIGITS = 3

TOKENIZABLE = {"PERSON", "NID", "PHONE", "LANDLINE", "EMAIL", "IBAN", "ADDRESS"}
# Never reversible: a card, its CVV and its expiry are covered with a black box and kept nowhere,
# the same as in text and in files (the policy table). Without this a card that passes the
# Luhn check got a token and came back in the reply.
NEVER_TOKEN = {"SECRET", "PASSWORD", "CARD", "CARD_CVV", "CARD_EXPIRY"}

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_GOV = {"01", "02", "03", "04", "11", "12", "13", "14", "15", "16", "17", "18", "19", "21", "22",
        "23", "24", "25", "26", "27", "28", "29", "31", "32", "33", "34", "35", "88"}


def digits(v):
    return re.sub(r"\D", "", v.translate(_AR_DIGITS))


# ---------------------------------------------------------------- R4: value checks
def valid_nid(v):
    # An Egyptian national ID is exactly fourteen digits. In a picture OCR misreads a digit far
    # more often than a person mistypes one, and a failed checksum would leave the number in a
    # black box with no way back. Fourteen digits is the ID, so that is the check here.
    return len(digits(v)) == 14


def valid_phone(v):
    d = digits(v)
    if len(d) == 12 and d.startswith("20"):
        d = "0" + d[2:]
    return re.fullmatch(r"01[0125]\d{8}", d) is not None


def valid_landline(v):
    return landline_ok(digits(v))          # same area-code + length check as the text engine


def valid_email(v):
    return re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)*\.[A-Za-z]{2,}", v.strip()) is not None


_VALIDATORS = {"NID": valid_nid, "PHONE": valid_phone, "LANDLINE": valid_landline,
               "CARD": luhn_ok, "IBAN": iban_ok, "EMAIL": valid_email}


def value_ok(ent):
    """May this item get a token? Types with a checkable structure must pass it; names and
    addresses have none (they rely on the two-pass agreement and the confidence limit)."""
    if ent.type not in TOKENIZABLE:
        return False
    check = _VALIDATORS.get(ent.type)
    return check(ent.value) if check else True


# ---------------------------------------------------------------- R1: OCR confusions
_CONFUSABLE = str.maketrans("OoIl|SsBZz", "0011155822")
_CH = r"[0-9\u0660-\u0669\u06F0-\u06F9OoIl|SsBZz]"
# a run never starts or ends inside a word ("Call" must not turn into "Ca11")
_RUN = re.compile(r"(?<![A-Za-z\u0600-\u06FF])" + _CH + r"(?:[ \-]?" + _CH + r")+(?![A-Za-z\u0600-\u06FF])")


def ocr_fix(text):
    """Same length as `text`, so positions still line up. Only touches runs that are mostly digits."""
    def fix(m):
        run = m.group()
        core = re.sub(r"[ \-]", "", run)
        d = sum(c.isdigit() for c in core)
        if len(core) >= 9 and d >= 6 and d / len(core) >= 0.6:
            return run.translate(_CONFUSABLE)
        return run
    return _RUN.sub(fix, text)


# ---------------------------------------------------------------- R2 / R3: lenient finds
_LONG = re.compile(r"(?<!\d)\d(?:[ \-]?\d){8,}(?!\d)")
_IBAN_SHAPE = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b")


def extra_detections(fixed, text, existing):
    """Long numbers and IBAN-shaped text that no regular detection covers.
    `fixed` is ocr_fix(text); the value is taken from the raw `text`."""
    if MIN_DIGITS <= 0:
        return []
    out = []

    def free(s, e):
        return not any(s < d.end and e > d.start for d in list(existing) + out)

    for m in _IBAN_SHAPE.finditer(fixed):
        if free(m.start(), m.end()):
            out.append(Detection("IBAN", m.start(), m.end(), text[m.start():m.end()], 0.6, "ocr-rule"))
    for m in _LONG.finditer(fixed):
        d = digits(m.group())
        if len(d) >= MIN_DIGITS and len(set(d)) >= MIN_DISTINCT_DIGITS and free(m.start(), m.end()):
            kind = "NID" if len(d) == 14 else "LONG_NUMBER"
            out.append(Detection(kind, m.start(), m.end(), text[m.start():m.end()], 0.6, "ocr-rule"))
    return out
