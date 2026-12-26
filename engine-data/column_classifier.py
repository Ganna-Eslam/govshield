"""تصنيف الأعمدة (المرحلة التانية، أسبوع 1، الشخص 1).

لكل عمود بنحدد نوعه: MEASURE (رقم قابل للحساب) | CURRENCY | PERCENT | DATE | CODE | IDENTIFIER | TEXT
من ثلاث إشارات: اسم العمود (عربي وإنجليزي)، والقيم، وإحصائيات العمود (وكاشفات detect() على عينة).
لو الثقة أقل من MIN_CONFIDENCE: needs_confirmation=True والمستخدم لازم يأكد.

مهم: النتيجة (reasons وغيرها) مفيهاش قيم من الجدول أبداً، لأنها بتروح للـ Schema اللي الـ LLM بيشوفه.
"""
from __future__ import annotations

import datetime
import math
import re
from collections import Counter
from dataclasses import dataclass, field

import _paths  # noqa: F401
from _detect import safe_detect
from normalize import normalize

MEASURE, CURRENCY, PERCENT, DATE, CODE, IDENTIFIER, TEXT = (
    "MEASURE", "CURRENCY", "PERCENT", "DATE", "CODE", "IDENTIFIER", "TEXT")
KINDS = (MEASURE, CURRENCY, PERCENT, DATE, CODE, IDENTIFIER, TEXT)
MIN_CONFIDENCE = 0.6
SAMPLE = 200
STRONG = 0.9        # نسبة القيم اللي لازم تتطابق عشان نعتبر الإشارة قوية
SENSITIVE_SHARE = 0.3

# ---------------- اسم العمود ----------------
_AR = r"[\u0621-\u064A]"


def _words(*alts):
    return re.compile(r"(?<![A-Za-z\u0621-\u064A])(?:\u0627\u0644)?(?:" + "|".join(alts) + r")(?![A-Za-z\u0621-\u064A])",
                      re.IGNORECASE)


NAME_HINTS = {
    IDENTIFIER: _words(
        r"الاسم|اسم|الرقم\s*القومي|رقم\s*قومي|الموبايل|موبايل|تليفون|هاتف|الهاتف|ايميل|البريد|العنوان|عنوان|"
        r"جواز|الجواز|البطاقة|بطاقة|حساب|الحساب|اسم\s*العميل|المريض|الموظف",
        r"names?|full[_\s-]*name|first[_\s-]*name|last[_\s-]*name|nid|national[_\s-]*id|phone|mobile|tel|"
        r"e[_\s-]?mail|address|passport|iban|card|ssn|customer|patient|employee[_\s-]*name"),
    CURRENCY: _words(
        r"سعر|مبلغ|راتب|مرتب|تكلفة|تكلفه|ايراد|إيراد|ايرادات|مصروف|مصروفات|رصيد|اجر|أجر|ثمن|فاتورة|قيمة|قيمه",
        r"price|amount|salary|cost|revenue|expense|balance|wage|fee|income|profit|payment|invoice"),
    PERCENT: _words(
        r"نسبة|نسبه|معدل|بالمائة|بالمية",
        r"percent(?:age)?|pct|rate|ratio|share"),
    DATE: _words(
        r"تاريخ|ميلاد|يوم|شهر|سنة|سنه|وقت|موعد",
        r"dates?|day|month|year|created|updated|time(?:stamp)?|dob|birth(?:day)?|at"),
    CODE: _words(
        r"كود|رمز|الكود|رقم\s*الطلب|رقم\s*الفاتورة|مرجع",
        r"codes?|sku|ref(?:erence)?|order[_\s-]*(?:no|number|id)|invoice[_\s-]*(?:no|number)|serial"),
    MEASURE: _words(
        r"كمية|كميه|عدد|درجة|درجه|عمر|وزن|طول|مدة|مدّة|ساعات|مبيعات|نقاط",
        r"qty|quantity|count|number\s*of|score|age|weight|height|duration|hours|units|sales|points|total"),
}
_ID_SUFFIX = re.compile(r"(?:^|[_\s-])id$|^id(?:$|[_\s-])", re.IGNORECASE)


def name_hint(name: str):
    n = str(name)
    if _ID_SUFFIX.search(n.strip()):
        return CODE
    for kind in (IDENTIFIER, CURRENCY, PERCENT, CODE, DATE, MEASURE):
        if NAME_HINTS[kind].search(n):
            return kind
    return None


# ---------------- القيم ----------------
_NUM = re.compile(r"^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?$")
_CUR_TOKEN = re.compile(
    r"EGP|USD|SAR|AED|EUR|GBP|KWD|L\.?E\.?|\$|€|£|\u062c\.?\s?\u0645\.?|\u062c\u0646\u064a\u0647|"
    r"\u0631\u064a\u0627\u0644|\u062f\u0648\u0644\u0627\u0631|\u062f\u0631\u0647\u0645|\u064a\u0648\u0631\u0648",
    re.IGNORECASE)
_DATE_PATTERNS = (
    re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T\s]\d{1,2}:\d{2}(?::\d{2})?)?$"),
    re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})(?:[T\s]\d{1,2}:\d{2}(?::\d{2})?)?$"),
)


def _clean(s: str) -> str:
    return normalize(str(s)).text.strip().replace("\u066c", ",").replace("\u066b", ".")


def _is_number(s: str) -> bool:
    return bool(_NUM.match(s.replace(" ", "")))


def _is_percent(s: str) -> bool:
    t = s.replace("\u066a", "%")
    return t.endswith("%") and _is_number(t[:-1].strip())


def _is_currency(s: str) -> bool:
    if not _CUR_TOKEN.search(s):
        return False
    return _is_number(_CUR_TOKEN.sub("", s).strip().replace(" ", ""))


def _is_date(s: str) -> bool:
    for i, rx in enumerate(_DATE_PATTERNS):
        m = rx.match(s)
        if not m:
            continue
        a, b, c = (int(x) for x in m.groups())
        y, mo, d = (a, b, c) if i == 0 else (c, b, a)
        if i == 1 and mo > 12 and d <= 12:      # ترتيب شهر/يوم
            mo, d = d, mo
        try:
            datetime.date(y, mo, d)
            return True
        except ValueError:
            return False
    return False


def _signature(s: str) -> str:
    return re.sub(r"[A-Za-z\u0621-\u064A]", "A", re.sub(r"\d", "9", s))


# نفس علامات "فاضي" اللي في govshield_data/values.py، عشان "-" في عمود نسب متبوّظش التصنيف
_NULL_TEXT = {"", "-", "--", "—", "–", "n/a", "na", "#n/a", "null", "none", "nan", "nil",
              "لا يوجد", "غير متوفر", "غير متاح", "لا ينطبق", "فارغ"}


def _is_null(v) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    return isinstance(v, str) and v.strip().lower() in _NULL_TEXT


@dataclass
class ColumnInfo:
    name: str
    kind: str
    confidence: float
    needs_confirmation: bool
    reasons: list = field(default_factory=list)       # أسباب نصية بدون قيم
    sensitive_types: list = field(default_factory=list)
    categorical: bool = False
    n_unique: int = 0
    n_values: int = 0


def classify_column(name, values, *, min_confidence: float = MIN_CONFIDENCE) -> ColumnInfo:
    vals = [v for v in list(values) if not _is_null(v)]
    n_total = len(vals)
    sample = vals[:SAMPLE]
    reasons: list[str] = []
    hint = name_hint(name)
    if hint:
        reasons.append(f"name suggests {hint}")

    if not sample:
        return ColumnInfo(str(name), TEXT, 0.3, True, reasons + ["no values to inspect"], [], False, 0, 0)

    # ---- إحصائيات ----
    is_dt = [isinstance(v, (datetime.date, datetime.datetime)) for v in sample]
    strs = [None if (isinstance(v, bool) or isinstance(v, (datetime.date, datetime.datetime)))
            else (_clean(v) if not isinstance(v, (int, float)) else str(v)) for v in sample]
    texts = [s for s in strs if s is not None]
    n = len(sample)
    r_date = (sum(is_dt) + sum(1 for s in texts if _is_date(s))) / n
    r_pct = sum(1 for s in texts if _is_percent(s)) / n
    r_cur = sum(1 for s in texts if _is_currency(s)) / n
    r_num = sum(1 for s in texts if _is_number(s.replace(" ", ""))) / n
    sig = Counter(_signature(s) for s in texts)
    top_sig, top_cnt = (sig.most_common(1)[0] if sig else ("", 0))
    r_sig = top_cnt / n
    code_like = (r_sig >= 0.8 and any(c.isdigit() for c in top_sig) and "A" in top_sig
                 and " " not in top_sig and len(top_sig) >= 3)
    uniq = {str(v) for v in vals}
    n_unique = len(uniq)
    categorical = n_unique <= 30 and (n_total <= 30 or n_unique / n_total <= 0.5)

    # ---- كاشفات الحساسية على عينة القيم الفريدة ----
    sens = Counter()
    uniq_sample = list({s for s in texts})[:SAMPLE]
    hit_values = 0
    for s in uniq_sample:
        found = {d.type for d in safe_detect(s)}
        if found:
            hit_values += 1
            sens.update(found)
    share = hit_values / max(1, len(uniq_sample))
    sensitive_types = sorted(sens)

    # ---- القرار ----
    kind, conf = TEXT, 0.5
    if share >= SENSITIVE_SHARE:
        kind, conf = IDENTIFIER, 0.9 + (0.05 if hint == IDENTIFIER else 0.0)
        reasons.append("values match sensitive-data detectors")
    elif r_date >= STRONG:
        kind, conf = DATE, 0.9
        reasons.append("values look like dates")
    elif r_pct >= STRONG:
        kind, conf = PERCENT, 0.9
        reasons.append("values end with a percent sign")
    elif r_cur >= STRONG:
        kind, conf = CURRENCY, 0.9
        reasons.append("values carry a currency marker")
    elif r_num >= STRONG:
        if hint in (CURRENCY, PERCENT):
            kind, conf = hint, 0.85
            reasons.append("numeric values and the name agree")
        elif hint == DATE and all(1900 <= float(s.replace(",", "")) <= 2100 for s in texts if _is_number(s)):
            kind, conf = DATE, 0.7
            reasons.append("year-like numbers and a date-like name")
        elif hint in (CODE, IDENTIFIER):
            kind, conf = CODE, 0.5
            reasons.append("numbers, but the name suggests an identifier or code")
        elif hint == MEASURE:
            kind, conf = MEASURE, 0.95
            reasons.append("numeric values and the name agree")
        else:
            kind, conf = MEASURE, 0.8
            reasons.append("numeric values")
    elif code_like:
        kind, conf = CODE, 0.85
        reasons.append("values share one letters+digits pattern")
    elif hint == IDENTIFIER and r_num < 0.5:
        kind, conf = IDENTIFIER, 0.75
        reasons.append("the name suggests personal data")
    else:
        top_share = r_date + r_pct + r_cur + r_num
        if top_share >= 0.3:                     # عمود متلخبط: نص وأرقام/تواريخ مع بعض
            kind, conf = TEXT, 0.4
            reasons.append("mixed content")
        else:
            kind, conf = TEXT, 0.8
            reasons.append("free or categorical text")
    if sensitive_types and kind != IDENTIFIER:
        conf = min(conf, 0.55)
        reasons.append("some values look sensitive")
    if hint in (DATE, CURRENCY, PERCENT, MEASURE, CODE) and hint != kind and kind not in (IDENTIFIER,):
        conf = min(conf, 0.55)
        reasons.append(f"name suggests {hint} but values say {kind}")
    conf = round(min(conf, 1.0), 2)
    return ColumnInfo(str(name), kind, conf, conf < min_confidence, reasons, sensitive_types,
                      categorical, n_unique, n_total)


def classify_table(columns, *, min_confidence: float = MIN_CONFIDENCE) -> dict:
    """columns: DataFrame أو dict[str, list]. بترجّع dict اسم العمود -> ColumnInfo."""
    if hasattr(columns, "columns") and hasattr(columns, "__getitem__"):
        cols = {str(c): columns[c].tolist() for c in columns.columns}
    else:
        cols = {str(k): list(v) for k, v in columns.items()}
    return {name: classify_column(name, vals, min_confidence=min_confidence) for name, vals in cols.items()}


def apply_user_choice(info: ColumnInfo, kind: str) -> ColumnInfo:
    """المستخدم أكد/غيّر النوع بعد ما طلبنا التأكيد."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}")
    info.kind, info.confidence, info.needs_confirmation = kind, 1.0, False
    info.reasons.append("confirmed by user")
    return info
