from dataclasses import dataclass
from datetime import date
import re
from typing import List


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

    return matches