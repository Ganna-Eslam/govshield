import datetime
import re

from base import Detection, Recognizer, RegexRecognizer, luhn_ok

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

# A national ID typed with a digit missing or one too many (13 or 15 digits). It cannot be
# checked (the date and the governorate sit at fixed places), but it is still meant as an ID,
# so it is masked like one: a mistyped ID must not leave the machine because of the typo.
# A 15-digit number that passes the card check is a card, not an ID, and is left to the card rules.
class _NidTypo(Recognizer):
    entity = "NID"
    pack = "core"
    _RE = re.compile(r"(?<!\d)[23](?:" + SEP + r"\d){12}(?!\d)|(?<!\d)[23](?:" + SEP + r"\d){14}(?!\d)")

    def find(self, text, norm):
        return [Detection("NID", m.start(), m.end(), text[m.start():m.end()], 0.6)
                for m in self._RE.finditer(norm)
                if not luhn_ok(re.sub(r"\D", "", m.group()))]


NID_TYPO = _NidTypo()

# ---------------- تليفون أرضي ----------------
# 02 + 8 أرقام (القاهرة/الجيزة) | 03 + 7 (إسكندرية) | كود محافظة (0XX) + 7 أرقام
# أكواد المحافظات المعروفة بس (مش أي رقمين)، عشان رقم عشوائي ميتحسبش أرضي.
LANDLINE_AREAS = {
    "40", "45", "46", "47", "48", "50", "55", "57",
    "62", "64", "65", "66", "68", "69",
    "82", "84", "86", "88", "89",
    "92", "93", "95", "96", "97",
}
_LL_AREAS = "|".join(sorted(LANDLINE_AREAS))


def landline_ok(s: str) -> bool:
    """مرحلة التحقق: كود محافظة معروف + عدد الأرقام الصح للكود."""
    d = re.sub(r"\D", "", s)
    if d.startswith("20"):        # +20 2 2345 6789
        d = "0" + d[2:]
    if not d.startswith("0"):
        return False
    if d.startswith("02"):        # القاهرة/الجيزة: 8 أرقام بعد الكود
        return len(d) == 10
    if d.startswith("03"):        # إسكندرية: 7 أرقام بعد الكود
        return len(d) == 9
    return len(d) == 10 and d[1:3] in LANDLINE_AREAS


LANDLINE = RegexRecognizer(
    "LANDLINE",
    r"(?<![\d+])\(?(?:\+?20[\s\-]?|0)"
    r"(?:2\)?(?:[\s\-.]?\d){8}"
    r"|3\)?(?:[\s\-.]?\d){7}"
    rf"|(?:{_LL_AREAS})\)?(?:[\s\-.]?\d){{7}})(?!\d)",
    pack="core", validator=landline_ok, confidence=0.9, invalid_confidence=0.7)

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

# ---------------- العنوان ----------------
# عنوان = كلمة دالة (شارع/عمارة/شقة/Street/Flat...) + رقم في نفس المقطع، وبعدها أجزاء
# العنوان لو هي كلمة دالة أو مكان معروف (الدقي، الجيزة).
# محافظ عن قصد: كلمة دالة من غير رقم = مش عنوان ("مشيت في شارع طويل" متتحسبش عنوان).
_AR_L = "\u0621-\u064A"

_ADDR_AR_ANCHOR = (
    "شارع|عمارة|عماره|برج|ميدان|طريق|كورنيش|حي|منطقة|منطقه|قرية|قريه|"
    "عزبة|عزبه|نجع|مدخل|عقار|بناية|بنايه|مجمع|كمبوند|فيلا|بلوك|شقة|شقه"
)
_ADDR_AR_CONT = "الدور|دور|الطابق|طابق|" + _ADDR_AR_ANCHOR
_ADDR_EN_STREET = ("Street|St|Road|Rd|Avenue|Ave|Boulevard|Blvd|Lane|Ln|"
                   "Square|Sq|Corniche|Cornish")
_ADDR_EN_ANCHOR = "Flat|Apartment|Apt|Floor|Fl|Villa|Building|Bldg|" + _ADDR_EN_STREET
# كلمات مش أسماء شوارع: "3 of the Road" مش عنوان
_EN_NOT_NAME = ("of|the|a|an|and|in|on|at|to|for|from|with|by|is|are|was|were|be|"
                "this|that|these|those|it|its|as|per|via|or|not|but|all|any|each|every")

# محافظات ومناطق معروفة. بتستخدم بس كامتداد بعد كلمة دالة، عشان "أنا من الجيزة"
# لوحدها متتحسبش عنوان.
_ADDR_PLACES_AR = [
    "القاهرة", "الجيزة", "الإسكندرية", "الاسكندرية", "القليوبية", "الشرقية",
    "الدقهلية", "البحيرة", "المنوفية", "الغربية", "دمياط", "بورسعيد",
    "الإسماعيلية", "الاسماعيلية", "السويس", "حلوان", "الفيوم", "المنيا",
    "أسيوط", "اسيوط", "سوهاج", "قنا", "الأقصر", "الاقصر", "أسوان", "اسوان",
    "مطروح", "الدقي", "المهندسين", "الزمالك", "المعادي", "مصر الجديدة",
    "هليوبوليس", "مدينة نصر", "شبرا", "شبرا الخيمة", "الهرم", "فيصل", "العجوزة",
    "المقطم", "بولاق", "السيدة زينب", "التجمع الخامس", "الشيخ زايد", "العبور",
    "الشروق", "حدائق الأهرام", "جاردن سيتي", "روكسي", "مصر القديمة", "إمبابة",
    "الوراق", "المنيب", "دار السلام", "التبين", "طرة", "المعصرة", "القطامية",
    "الرحاب", "مدينتي", "طنطا", "المنصورة", "دمنهور", "الزقازيق", "بنها",
    "شبين الكوم", "المحلة", "الغردقة", "شرم الشيخ", "الجونة", "العين السخنة",
    "كفر الشيخ", "بني سويف", "الوادي الجديد", "البحر الأحمر", "شمال سيناء",
    "جنوب سيناء", "مرسى مطروح", "العريش", "الطور", "الخارجة", "سفاجا", "مرسى علم",
    "العاشر من رمضان", "برج العرب", "مدينة السادات", "بلبيس", "ملوي",
]
_ADDR_PLACES_EN = [
    "Cairo", "Giza", "Alexandria", "Dokki", "Mohandessin", "Zamalek", "Maadi",
    "Heliopolis", "Nasr City", "Shubra", "Haram", "Faisal", "Agouza", "Mokattam",
    "Downtown", "Bulaq", "Old Cairo", "New Cairo", "Fifth Settlement",
    "Sheikh Zayed", "6th of October", "Obour", "Shorouk", "Badr", "Garden City",
    "Helwan", "Imbaba", "Katameya", "Rehab", "Madinaty", "Mansoura", "Tanta",
    "Damanhour", "Zagazig", "Banha", "Port Said", "Suez", "Ismailia", "Aswan",
    "Luxor", "Hurghada", "Sharm El Sheikh", "El Gouna", "Fayoum", "Minya",
    "Sohag", "Assiut", "Qena", "Damietta", "Mahalla",
    "Kafr El Sheikh", "Beni Suef", "New Valley", "Red Sea", "North Sinai",
    "South Sinai", "Marsa Matruh", "El Arish", "Safaga", "10th of Ramadan",
    "Borg El Arab",
]


def _alt(words):
    """Arabic spelling is not fixed: the same governorate is written القاهرة or القاهره, أسوان or
    اسوان. Each word becomes a pattern that accepts those variants, so a place is recognised
    however the person typed it."""
    def flex(w):
        out = []
        for ch in w:
            if ch in "أإآا":
                out.append("[أإآا]")
            elif ch in "ةه":
                out.append("[ةه]")
            elif ch in "ىي":
                out.append("[ىي]")
            else:
                out.append(re.escape(ch))
        return "".join(out)
    return "|".join(sorted({flex(w) for w in words}, key=len, reverse=True))


_ADDR_PLACES = re.compile(
    "(?:" + _alt(_ADDR_PLACES_AR) + "(?![" + _AR_L + "]))"
    "|(?:(?<![A-Za-z])(?:" + _alt(_ADDR_PLACES_EN) + ")(?![A-Za-z]))",
    re.IGNORECASE)

# رقم + كلمة دالة ("12 شارع"، "7 Nile Corniche")
_ADDR_NUM_AR = re.compile(r"(?<!\d)(\d{1,4})[ \t]+(?:" + _ADDR_AR_ANCHOR + "|ش)(?![" + _AR_L + "])")
_ADDR_NUM_EN = re.compile(
    r"(?<!\d)(\d{1,4})(?:\s+(?!(?:" + _EN_NOT_NAME + r")\b)[A-Za-z][A-Za-z.'\-]*){1,4}"
    r"\s+(?:" + _ADDR_EN_STREET + r")(?![A-Za-z])", re.IGNORECASE)
# كلمة دالة + رقم ("عمارة 7"، "شقة 12"، "Flat 12"، "شارع التحرير 12")
_ADDR_ANCHOR_NUM = re.compile(
    r"(?<![" + _AR_L + r"A-Za-z])(?:" + _ADDR_AR_ANCHOR + "|" + _ADDR_EN_ANCHOR + r")"
    r"(?![" + _AR_L + r"A-Za-z])(?:\s+(?:رقم|no\.?|number))?"
    r"(?:\s+[" + _AR_L + r"A-Za-z][" + _AR_L + r"A-Za-z.'\-]*){0,2}\s+\d{1,4}(?!\d)",
    re.IGNORECASE)
_ADDR_ORD_FLOOR = re.compile(r"(?<!\d)\d{1,2}(?:st|nd|rd|th)\s+(?:floor|fl)(?![A-Za-z])",
                             re.IGNORECASE)
# كلمة دالة + مكان معروف من غير رقم ("برج النيل كورنيش المعادي"، "شارع الهرم")
_ADDR_ANCHOR_PLACE = re.compile(
    r"(?<![" + _AR_L + r"A-Za-z])(?:" + _ADDR_AR_ANCHOR + "|" + _ADDR_EN_ANCHOR + r")"
    r"(?![" + _AR_L + r"A-Za-z])(?:\s+\S+){0,4}\s+(?:" + _ADDR_PLACES.pattern + r")",
    re.IGNORECASE)
# مكان بعد كلمة سكن: "وسكنى القاهره"، "ساكن في الإسكندرية". المكان نفسه بيتغطى، مش الكلمة قبله.
_ADDR_LOCATION = re.compile(
    r"(?:[وف]?(?:سكن[ىيهة]?|ساكن[هة]?|مقيم[هة]?|عايش[هة]?|أعيش|اعيش|أسكن|اسكن"
    r"|يسكن|بتسكن|بيتسكن|أقيم|اقيم))\s+(?:في\s+|فى\s+)?(" + _ADDR_PLACES.pattern + ")",
    re.IGNORECASE)

_ADDR_CONT = re.compile(
    r"(?<![" + _AR_L + r"A-Za-z])(?:" + _ADDR_AR_CONT + "|" + _ADDR_EN_ANCHOR + r")"
    r"(?![" + _AR_L + r"A-Za-z])", re.IGNORECASE)

# كلمة بتقفل العنوان: بعدها كلام تاني مش عنوان
_ADDR_STOP = re.compile(
    r"^(?:[وفث]?(?:موبايل|موبايله|موبايلي|موبيل|تليفون|تليفونه|تليفوني|هاتف|هاتفه|هاتفي"
    r"|رقم|رقمه|رقمي|ايميل|ايميله|بريد|واتساب|كلمني|اتصل|اتصلي|ساكن|ساكنه|يسكن|يعمل"
    r"|بتشتغل|بيشتغل|شغال|اسمه|اسمها)|في|من|على|عن)$"
    r"|^(?:phone|mobile|tel|telephone|call|email|e-mail|contact|whatsapp|name|and|of|the"
    r"|in|on|at|to|for|from|with|by)$",
    re.IGNORECASE)
# رقم طويل / ايميل / تاريخ / ساعة: مش جزء من العنوان
_ADDR_BREAK = re.compile(r"@|[:/\\]")
_SEG = re.compile(r"[^\n\r,،;؛.!?؟]+")


def _addr_break(word):
    return bool(_ADDR_BREAK.search(word)) or sum(c.isdigit() for c in word) >= 7


def _consume(text, pos, seg_end, cap):
    """يكمّل جوه المقطع كلمة كلمة (بحد أقصى cap) ويقف عند كلمة قافلة."""
    base, n = pos, 0
    for m in re.finditer(r"\S+", text[base:seg_end]):
        word = m.group()
        if n >= cap or _addr_break(word):
            break
        if n >= 1 and _ADDR_STOP.match(word):
            break
        pos = base + m.end()
        n += 1
    while pos > 0 and text[pos - 1].isspace():
        pos -= 1
    return pos


def _extend_chain(text, end, segs, j):
    """يمد العنوان على المقاطع اللي بعده: "، الدقي، الجيزة" / "، 3rd floor، 7 Nile Corniche"."""
    while j < len(segs):
        s, e = segs[j]
        gap = text[end:s]
        if "\n" in gap or gap.strip(" \t,،\u060c;؛") != "":
            break
        seg = text[s:e]
        m = _ADDR_PLACES.match(seg)
        if m:
            end, j = s + m.end(), j + 1
            continue
        for rx in (_ADDR_ORD_FLOOR, _ADDR_NUM_AR, _ADDR_NUM_EN, _ADDR_CONT):
            m = rx.match(seg)
            if m:
                break
        if m:
            end, j = _consume(text, s + m.end(), e, 2), j + 1
            continue
        break
    return end, j


def find_address_spans(text):
    """(start, end) لكل عنوان في النص، من غير تداخل."""
    segs = []
    for m in _SEG.finditer(text):
        s, e = m.span()
        while s < e and text[s].isspace():
            s += 1
        while e > s and text[e - 1].isspace():
            e -= 1
        if e > s:
            segs.append((s, e))

    spans, i = [], 0
    while i < len(segs):
        s, e = segs[i]
        seg = text[s:e]
        best = None
        for rx in (_ADDR_NUM_AR, _ADDR_NUM_EN, _ADDR_ANCHOR_NUM, _ADDR_ANCHOR_PLACE):
            m = rx.search(seg)
            if m and (best is None or m.start() < best.start()):
                best = m
        i += 1
        if best is None:
            continue
        end = _consume(text, s + best.end(), e, 5)
        end, i = _extend_chain(text, end, segs, i)
        if end > s + best.start():
            spans.append((s + best.start(), end))
    for m in _ADDR_LOCATION.finditer(text):
        s, e = m.span(1)
        if not any(s < se and e > ss for ss, se in spans):
            spans.append((s, e))
    # a place name straight after the address ("، الجيزة") belongs to it
    extended = []
    for s, e in spans:
        while True:
            m = re.match(r"[\s،,\-–]+" + _ADDR_PLACES.pattern, text[e:e + 60])
            if not m:
                break
            e += m.end()
        extended.append((s, e))
    return extended


class AddressRecognizer(Recognizer):
    """العنوان كله بيتغطى (المبنى والشارع والحي)، مش الرقم لوحده."""
    entity = "ADDRESS"
    pack = "core"

    def __init__(self, confidence=0.8):
        self.confidence = confidence

    def find(self, text, norm):
        return [Detection("ADDRESS", s, e, text[s:e], self.confidence, "context")
                for s, e in find_address_spans(text)]


EGYPT_RECOGNIZERS = [NID, NID_TYPO, LANDLINE, CAR_PLATE, TAX_ID, COMMERCIAL_REG,
                     PASSPORT_CTX, PASSPORT_SHAPE, AddressRecognizer()]

# ---- card extras: CVV / expiry are removed together with the card; date of birth is a token ----
CARD_CVV = ContextRecognizer(
    "CARD_CVV",
    r"(?i)(?<![A-Za-z])(?:cvv2?|cvc2?|csc|cid|security\s*code"
    r"|\u0643\u0648\u062f\s*(?:\u0627\u0644)?[\u0623\u0627]\u0645\u0627\u0646"
    r"|\u0631\u0645\u0632\s*(?:\u0627\u0644)?[\u0623\u0627]\u0645\u0627\u0646)"
    r"[^\d\n]{0,12}?(?<!\d)(\d{3,4})(?!\d)",
    pack="finance")

CARD_EXPIRY = ContextRecognizer(
    "CARD_EXPIRY",
    r"(?i)(?<![A-Za-z])(?:exp(?:iry|iration)?(?:\s*date)?|valid\s*(?:thru|until|through)"
    r"|\u062a\u0627\u0631\u064a\u062e\s*(?:\u0627\u0644)?[\u0625\u0627]?\u0646\u062a\u0647\u0627\u0621"
    r"|\u064a\u0646\u062a\u0647\u064a)"
    r"[^\d\n]{0,12}?(?<!\d)((?:0[1-9]|1[0-2])\s*[/\-]\s*(?:\d{4}|\d{2}))(?!\d)",
    pack="finance")

DOB = ContextRecognizer(
    "DOB",
    r"(?i)(?<![A-Za-z])(?:born(?:\s*on)?|birth\s*date|date\s*of\s*birth|d\.?o\.?b\.?"
    r"|\u062a\u0627\u0631\u064a\u062e\s*(?:\u0627\u0644)?\u0645\u064a\u0644\u0627\u062f"
    r"|\u0645\u0648\u0644\u0648\u062f\u0629?(?:\s*(?:\u0641\u064a|\u0628\u062a\u0627\u0631\u064a\u062e))?"
    r"|\u0645\u064a\u0644\u0627\u062f\u064a)"
    r"[^\d\n]{0,15}?(?<!\d)(\d{1,4}\s*[/\-.]\s*\d{1,2}\s*[/\-.]\s*\d{1,4})(?!\d)",
    pack="core")

EGYPT_RECOGNIZERS = list(EGYPT_RECOGNIZERS) + [CARD_CVV, CARD_EXPIRY, DOB]
