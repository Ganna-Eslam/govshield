import datetime
import re

from base import Detection, Recognizer, RegexRecognizer

FLAGS = re.IGNORECASE

# ---------------- الرقم القومي ----------------
GOVERNORATES = {
    "01", "02", "03", "04", "11", "12", "13", "14", "15", "16", "17", "18", "19",
    "21", "22", "23", "24", "25", "26", "27", "28", "29",
    "31", "32", "33", "34", "35", "88",   # 88 = مولود بره مصر
}
SEP = r"[\s\-]?"


def nid_ok(s: str) -> bool:
    """مرحلة التحقق: قرن + تاريخ ميلاد حقيقي مش في المستقبل + كود محافظة معروف.
    (آخر رقم مفيش له خوارزمية checksum منشورة رسمياً، فمش بنتحقق منه.)"""
    d = re.sub(r"\D", "", s)
    if len(d) != 14:
        return False
    century = {"2": 1900, "3": 2000}.get(d[0])
    if not century:
        return False
    try:
        born = datetime.date(century + int(d[1:3]), int(d[3:5]), int(d[5:7]))
    except ValueError:
        return False
    if born > datetime.date.today():
        return False
    return d[7:9] in GOVERNORATES


NID = RegexRecognizer(
    "NID", r"(?<!\d)[23](?:" + SEP + r"\d){13}(?!\d)",
    pack="core", validator=nid_ok, confidence=0.9, invalid_confidence=0.7)

# ---------------- تليفون أرضي ----------------
# 02 + 8 أرقام (القاهرة/الجيزة) | 03 + 7 (إسكندرية) | كود محافظة 2 رقم + 7
LANDLINE = RegexRecognizer(
    "LANDLINE",
    r"(?<![\d+])\(?(?:\+?20[\s\-]?|0)"
    r"(?:2\)?(?:[\s\-.]?\d){8}"
    r"|3\)?(?:[\s\-.]?\d){7}"
    r"|(?:4\d|5\d|6[2-9]|8[2-9]|9[2-7])\)?(?:[\s\-.]?\d){7})(?!\d)",
    pack="core", confidence=0.9)

# ---------------- لوحات السيارات ----------------
_L = "[أاإبجدرسصطعفقكلمنهوىي]"
_AR = "\u0621-\u064A"
CAR_PLATE = RegexRecognizer(
    "CAR_PLATE",
    rf"(?<![{_AR}])(?:{_L}(?:[\s\-]{_L}){{2}}[\s\-]?\d{{1,4}}"
    rf"|{_L}[\s\-]{_L}[\s\-]?\d{{3,4}})(?![\d{_AR}])",
    pack="core", confidence=0.8)


# ---------------- كاشفات بالسياق (الرقم بس هو اللي بيتغطى) ----------------
class ContextRecognizer(Recognizer):
    """بتدور على كلمة مفتاحية + رقم، وبترجّع مكان الرقم بس (group 1)."""

    def __init__(self, entity, pattern, pack="core", confidence=0.9, flags=FLAGS):
        self.entity = entity
        self.pattern = re.compile(pattern, flags)
        self.pack = pack
        self.confidence = confidence

    def find(self, text, norm):
        out = []
        for m in self.pattern.finditer(norm):
            s, e = m.span(1)
            out.append(Detection(self.entity, s, e, text[s:e], self.confidence, "context"))
        return out


# رقم التسجيل الضريبي: 9 أرقام (غالباً 3-3-3)
TAX_ID = ContextRecognizer(
    "TAX_ID",
    r"(?:البطاقة\s*الضريبية|بطاقة\s*ضريبية|التسجيل\s*الضريبي|الملف\s*الضريبي|الرقم\s*الضريبي"
    r"|tax\s*(?:id|number|card|registration(?:\s*number)?))"
    r"[^\d\n]{0,20}?(?<!\d)(\d{3}[\s\-]?\d{3}[\s\-]?\d{3})(?!\d)")

COMMERCIAL_REG = ContextRecognizer(
    "COMMERCIAL_REG",
    r"(?:السجل\s*التجاري|سجل\s*تجاري|س\s*\.\s*ت"
    r"|commercial\s*regist(?:er|ration|ry))"
    r"[^\d\n]{0,20}?(?<!\d)(\d{4,10})(?!\d)")

PASSPORT_CTX = ContextRecognizer(
    "PASSPORT",
    r"(?:جواز\s*(?:ال)?سفر|رقم\s*الجواز|passport)"
    r"[^\d\n]{0,20}?(?<![A-Za-z0-9])([A-Z]{0,2}\d{7,9})(?![A-Za-z0-9])")

# بدون سياق: حرف كبير + 8 أرقام (شكل الجواز المصري الحديث). ثقة أقل لأنه ممكن يطابق أكواد تانية.
PASSPORT_SHAPE = RegexRecognizer(
    "PASSPORT", r"(?<![A-Za-z0-9])[A-Z]\d{8}(?![A-Za-z0-9])", pack="core", confidence=0.6)

EGYPT_RECOGNIZERS = [NID, LANDLINE, CAR_PLATE, TAX_ID, COMMERCIAL_REG,
                     PASSPORT_CTX, PASSPORT_SHAPE]
