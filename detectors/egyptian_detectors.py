from dataclasses import dataclass
from datetime import date
import os
import re
import sys
from typing import List

# كاشف العنوان مشترك مع محرك الكشف (privacy-engine/detection) عشان النص والملفات
# يستخدموا نفس القواعد بالظبط.
_PE_DETECTION = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             "privacy-engine", "detection")
if _PE_DETECTION not in sys.path:
    sys.path.insert(0, _PE_DETECTION)

from egypt_detectors import find_address_spans  # noqa: E402


@dataclass(frozen=True)
class EntityMatch:
    entity_type: str
    start: int
    end: int
    replacement: str


# Approved governorate codes in the Egyptian National ID
_VALID_EG_GOVERNORATES = {
    "01", "02", "03", "04",
    "11", "12", "13", "14", "15", "16", "17", "18", "19",
    "21", "22", "23", "24", "25", "26", "27", "28", "29",
    "31", "32", "33", "34", "35",
    "88",  # Born abroad
}

_EG_NID_RE = re.compile(r"(?<!\d)([23]\d{13})(?!\d)")
_EG_PHONE_RE = re.compile(r"(?<!\d)((?:\+20|0020|0)?1[0125]\d{8})(?!\d)")

# تليفون أرضي: 02 + 8 أرقام | 03 + 7 | كود محافظة (0XX) + 7
_EG_LANDLINE_AREAS = {
    "40", "45", "46", "47", "48", "50", "55", "57",
    "62", "64", "65", "66", "68", "69",
    "82", "84", "86", "88", "89",
    "92", "93", "95", "96", "97",
}
_EG_LANDLINE_RE = re.compile(
    r"(?<![\d+])\(?(?:\+?20[\s\-]?|0)"
    r"(?:2\)?(?:[\s\-.]?\d){8}"
    r"|3\)?(?:[\s\-.]?\d){7}"
    r"|(?:" + "|".join(sorted(_EG_LANDLINE_AREAS)) + r")\)?(?:[\s\-.]?\d){7})(?!\d)"
)
_EG_IBAN_RE = re.compile(r"\b(EG\d{27})\b", re.IGNORECASE)
_EG_TAX_RE = re.compile(r"(?<!\d)(\d{3}-\d{3}-\d{3})(?!\d)")
_EG_PASSPORT_CONTEXT_RE = re.compile(
    r"(?:جواز\s*سفر|رقم\s*الجواز|passport\s*(?:no|number|#)?)\s*[:\-]?\s*([A-Z]\d{8})\b",
    re.IGNORECASE,
)


def is_valid_egyptian_national_id(nid: str) -> bool:
    if len(nid) != 14 or not nid.isdigit():
        return False
    century_digit = nid[0]
    if century_digit not in ("2", "3"):
        return False

    year_prefix = 1900 if century_digit == "2" else 2000
    year = year_prefix + int(nid[1:3])
    month = int(nid[3:5])
    day = int(nid[5:7])
    gov_code = nid[7:9]

    if gov_code not in _VALID_EG_GOVERNORATES:
        return False

    try:
        dob = date(year, month, day)
        if dob > date.today():
            return False
    except ValueError:
        return False

    return True


def is_valid_egypt_landline(value: str) -> bool:
    """كود محافظة معروف + عدد الأرقام الصح للكود (نفس قاعدة محرك الكشف)."""
    d = re.sub(r"\D", "", value)
    if d.startswith("20"):
        d = "0" + d[2:]
    if not d.startswith("0"):
        return False
    if d.startswith("02"):
        return len(d) == 10
    if d.startswith("03"):
        return len(d) == 9
    return len(d) == 10 and d[1:3] in _EG_LANDLINE_AREAS


def is_valid_iban_mod97(iban: str) -> bool:
    cleaned = iban.replace(" ", "").upper()
    if len(cleaned) != 29 or not cleaned.startswith("EG") or not cleaned[2:].isdigit():
        return False
    rearranged = cleaned[4:] + cleaned[:4]
    numeric_str = "".join(str(ord(ch) - 55) if ch.isalpha() else ch for ch in rearranged)
    return int(numeric_str) % 97 == 1


def detect_egyptian_entities(text: str) -> List[EntityMatch]:
    matches: List[EntityMatch] = []

    # 1. Egyptian National ID (14 digits with date and governorate validation)
    for m in _EG_NID_RE.finditer(text):
        candidate = m.group(1)
        if is_valid_egyptian_national_id(candidate):
            matches.append(EntityMatch("EG_NATIONAL_ID", m.start(1), m.end(1), "[EG_NATIONAL_ID]"))

    # 2. Egyptian mobile number (010 / 011 / 012 / 015 + international format +20)
    for m in _EG_PHONE_RE.finditer(text):
        matches.append(EntityMatch("EG_PHONE", m.start(1), m.end(1), "[EG_PHONE]"))

    # 3. Egyptian IBAN (EG + 27 digits with MOD-97 check)
    for m in _EG_IBAN_RE.finditer(text):
        candidate = m.group(1)
        if is_valid_iban_mod97(candidate):
            matches.append(EntityMatch("EG_IBAN", m.start(1), m.end(1), "[EG_IBAN]"))

    # 4. Egyptian tax registration number (XXX-XXX-XXX)
    for m in _EG_TAX_RE.finditer(text):
        matches.append(EntityMatch("EG_TAX_ID", m.start(1), m.end(1), "[EG_TAX_ID]"))

    # 5. Egyptian passport number preceded by context
    for m in _EG_PASSPORT_CONTEXT_RE.finditer(text):
        matches.append(EntityMatch("EG_PASSPORT", m.start(1), m.end(1), "[EG_PASSPORT]"))

    # 6. Egyptian landline (02 / 03 / governorate code + 7 digits, local or +20)
    for m in _EG_LANDLINE_RE.finditer(text):
        if is_valid_egypt_landline(m.group()):
            matches.append(EntityMatch("EG_LANDLINE", m.start(), m.end(), "[EG_LANDLINE]"))

    # 7. Egyptian addresses (street / building keyword + number, or keyword + known place)
    for start, end in find_address_spans(text):
        matches.append(EntityMatch("EG_ADDRESS", start, end, "[EG_ADDRESS]"))

    return matches