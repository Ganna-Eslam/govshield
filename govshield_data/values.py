"""Reading cell values: numbers (Arabic and English), dates, nulls, and text keys.

All money and number maths in the engine goes through Decimal. A float never decides a result.
"""
from __future__ import annotations

import math
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

_DIGITS = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹",   # Arabic-Indic, Persian
    "01234567890123456789",
)
_NULL_TEXT = {
    "", "-", "--", "—", "–", "n/a", "na", "#n/a", "null", "none", "nan", "nil",
    "لا يوجد", "غير متوفر", "غير متاح", "لا ينطبق", "فارغ",
}
_CURRENCY = (
    "egp", "l.e.", "l.e", "le", "usd", "eur", "sar", "aed", "gbp",
    "جنيه", "جنيها", "جم", "ج.م", "ج.م.", "ج", "ريال", "دولار", "يورو", "درهم", "$", "€", "£",
)
_NUM_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$")
_MAX_CELL_LEN = 64


def is_null(x) -> bool:
    """True for None, NaN, pandas NA/NaT and the usual 'empty' spellings (Arabic included)."""
    if x is None:
        return True
    if isinstance(x, float) and math.isnan(x):
        return True
    if isinstance(x, str):
        return x.strip().lower() in _NULL_TEXT
    name = type(x).__name__
    if name in ("NAType", "NaTType"):
        return True
    return False


def _strip_currency(s: str) -> str:
    changed = True
    while changed:
        changed = False
        low = s.lower()
        for c in _CURRENCY:
            if low.startswith(c) and len(s) > len(c):
                s, changed = s[len(c):].strip(), True
                break
            if low.endswith(c) and len(s) > len(c):
                s, changed = s[: -len(c)].strip(), True
                break
    return s


def _fix_separators(s: str) -> str | None:
    has_dot, has_comma = "." in s, "," in s
    if has_dot and has_comma:
        dec = "." if s.rfind(".") > s.rfind(",") else ","
        thou = "," if dec == "." else "."
        int_part, _, frac = s.rpartition(dec)
        if dec in int_part:
            return None
        return int_part.replace(thou, "") + "." + frac
    if has_comma:
        if re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+", s):          # 1,234,567 -> thousands
            return s.replace(",", "")
        if s.count(",") == 1:                                    # 12,5 -> decimal comma
            return s.replace(",", ".")
        return None
    if has_dot and s.count(".") > 1:
        if re.fullmatch(r"[+-]?\d{1,3}(\.\d{3})+", s):          # 1.234.567 -> thousands
            return s.replace(".", "")
        return None
    return s


def parse_number(x) -> Decimal | None:
    """Return the cell as a finite Decimal, or None if it is empty or not a number.

    Rules (also in docs/COMPUTE_PLAN.md):
    - Arabic-Indic and Persian digits, ٫ decimal mark, ٬ thousands mark, ٪ percent are understood.
    - "1,234" is one thousand two hundred thirty-four; "12,5" is 12.5; "1.234" is 1.234.
    - "(50)" and "−50" are negative. A trailing % is dropped: "15%" is 15, not 0.15.
    - Currency words and symbols at either end are dropped. Anything else left over means None.
    """
    if is_null(x) or isinstance(x, bool):
        return None
    if isinstance(x, Decimal):
        return x if x.is_finite() else None
    if isinstance(x, int):
        return Decimal(x)
    if isinstance(x, float):
        return Decimal(repr(x)) if math.isfinite(x) else None
    if hasattr(x, "item") and not isinstance(x, str):          # numpy scalar
        try:
            return parse_number(x.item())
        except Exception:
            return None
    if not isinstance(x, str):
        return None
    s = x.strip()
    if not s or len(s) > _MAX_CELL_LEN:
        return None
    s = unicodedata.normalize("NFKC", s).translate(_DIGITS)
    s = (s.replace("٫", ".").replace("٬", ",").replace("،", ",").replace("٪", "%")
          .replace("−", "-").replace("\u00a0", " ").replace("\u202f", " ").replace("\u2009", " "))
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative, s = True, s[1:-1].strip()
    s = _strip_currency(s)
    if s.endswith("%"):
        s = s[:-1].strip()
    s = _strip_currency(s)
    s = s.replace(" ", "")
    s = _fix_separators(s)
    if s is None or not _NUM_RE.match(s):
        return None
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None
    return -d if negative else d


_DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y")


def parse_date(x) -> date | None:
    """Return a date, or None. Day-first for ambiguous forms: 03/04/2025 is 3 April 2025."""
    if is_null(x) or isinstance(x, bool):
        return None
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    if hasattr(x, "to_pydatetime"):                              # pandas Timestamp
        try:
            return x.to_pydatetime().date()
        except Exception:
            return None
    if not isinstance(x, str):
        return None
    s = unicodedata.normalize("NFKC", x.strip()).translate(_DIGITS)
    if len(s) > 32:
        return None
    if re.match(r"^\d{4}-\d{2}-\d{2}[T ]", s):
        s = s[:10]
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


_TASHKEEL = re.compile("[\u064b-\u065f\u0670\u06d6-\u06ed]")


def normalize_text(s: str) -> str:
    """Key used to compare and group category values.

    Same person typed differently should land in one group: diacritics, tatweel, hamza forms of
    alef, ى/ي, Arabic digits, case and spacing are unified. ة and ه are NOT merged (different words).
    """
    s = unicodedata.normalize("NFKC", s).translate(_DIGITS)
    s = _TASHKEEL.sub("", s).replace("ـ", "")
    s = re.sub("[إأآٱ]", "ا", s).replace("ى", "ي")
    return re.sub(r"\s+", " ", s).strip().casefold()
