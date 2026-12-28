import csv
import datetime
import json
import os
import random
import re
import string

rng = random.Random(42)  # ثابت عشان النتايج تتكرر
AR_DIG = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
GOVS = ["01", "02", "03", "04", "11", "12", "13", "14", "15", "16", "17", "18", "19",
        "21", "22", "23", "24", "25", "26", "27", "28", "29", "31", "32", "33", "34", "35"]
N_SENTENCES = 500
N_NEGATIVES = 100          # منهم كلمات ملتبسة (نور الشمس...) وأرقام عادية
TABLE_ROWS = 60


def digits(n):
    return "".join(str(rng.randint(0, 9)) for _ in range(n))


def rand_str(n, alphabet=string.ascii_letters + string.digits):
    return "".join(rng.choice(alphabet) for _ in range(n))


# ---------------- Generators ----------------
def gen_nid():
    century = rng.choice(["2", "3"])
    year = rng.randint(1950, 1999) if century == "2" else rng.randint(2000, 2010)
    d = datetime.date(year, rng.randint(1, 12), rng.randint(1, 28))
    raw = century + d.strftime("%y%m%d") + rng.choice(GOVS) + digits(4) + digits(1)
    style = rng.choice(["plain", "plain", "spaced", "arabic"])
    if style == "spaced":
        return " ".join([raw[0:4], raw[4:8], raw[8:12], raw[12:14]])
    if style == "arabic":
        return raw.translate(AR_DIG)
    return raw


def gen_phone():
    p = rng.choice(["010", "011", "012", "015"])
    rest = digits(8)
    style = rng.choice(["plain", "plain", "spaced", "dashed", "intl", "arabic"])
    if style == "spaced":
        return f"{p} {rest[:4]} {rest[4:]}"
    if style == "dashed":
        return f"{p}-{rest[:4]}-{rest[4:]}"
    if style == "intl":
        return f"+20{p[1:]}{rest}"
    if style == "arabic":
        return (p + rest).translate(AR_DIG)
    return p + rest


def gen_landline():
    style = rng.choice(["cairo", "cairo_sp", "alex", "gov"])
    if style == "cairo":
        return "02" + digits(8)
    if style == "cairo_sp":
        d = digits(8)
        return f"02 {d[:4]} {d[4:]}"
    if style == "alex":
        return "03" + digits(7)
    return rng.choice(["040", "045", "050", "055", "082", "096"]) + digits(7)


def gen_email():
    user = rng.choice(["ahmed", "mona", "omar.hassan", "sara_ali", "khaled", "nour"]) + digits(rng.randint(0, 3))
    return f"{user}@{rng.choice(['gmail.com', 'yahoo.com', 'company.com.eg', 'outlook.com'])}"


def luhn_check_digit(partial):
    total = 0
    for i, ch in enumerate(reversed(partial)):
        n = int(ch)
        if i % 2 == 0:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return str((10 - total % 10) % 10)


def gen_card():
    partial = rng.choice(["4", "5"]) + digits(14)
    raw = partial + luhn_check_digit(partial)
    groups = [raw[i:i + 4] for i in range(0, 16, 4)]
    return rng.choice([raw, " ".join(groups), "-".join(groups)])


def gen_iban():
    bban = digits(25)
    rearranged = bban + "EG" + "00"
    number = "".join(str(int(c, 36)) for c in rearranged)
    iban = f"EG{98 - int(number) % 97:02d}{bban}"
    if rng.random() < 0.5:
        iban = " ".join(iban[i:i + 4] for i in range(0, len(iban), 4))
    return iban


def gen_secret():
    kind = rng.choice(["pw", "pw_ar", "aws", "sk"])
    if kind == "pw":
        return "password: " + rand_str(10)
    if kind == "pw_ar":
        return "كلمة السر: " + rand_str(9)
    if kind == "aws":
        return "AKIA" + rand_str(16, string.ascii_uppercase + string.digits)
    return "sk-" + rand_str(32)


MALE = ["محمد", "أحمد", "محمود", "مصطفى", "عمر", "يوسف", "إبراهيم", "خالد", "كريم",
        "عبدالرحمن", "ياسين", "حمزة", "مازن", "تامر", "بهاء", "سيف", "أسامة", "وليد"]
FEMALE = ["منى", "سارة", "نور", "هبة", "إيمان", "آية", "بسمة", "ميرنا", "ريم",
          "جيهان", "نيرة", "دينا", "لمياء", "شروق"]
FATHERS = ["محمد", "علي", "حسن", "إبراهيم", "السيد", "عبدالله", "فتحي", "مصطفى",
           "عبدالعزيز", "سليمان"]


def gen_person():
    parts = [rng.choice(MALE + FEMALE), rng.choice(FATHERS)]
    if rng.random() < 0.3:
        parts.append(rng.choice(FATHERS))
    return " ".join(parts)


def gen_person_en():
    return rng.choice(["Ahmed Mohamed", "Mona Ali", "Omar Hassan", "Sara Ibrahim", "Khaled Mostafa"])


LETTERS = "أبجدرسصطعفقكلمنهوي"


def gen_plate():
    return " ".join(rng.choice(LETTERS) for _ in range(3)) + " " + str(rng.randint(100, 9999))


def gen_taxid():
    d = digits(9)
    return rng.choice([d, f"{d[:3]}-{d[3:6]}-{d[6:]}"])


def gen_commercial():
    return digits(rng.randint(5, 7))


def gen_passport():
    return rng.choice("ABC") + digits(8)


CITIES = ["القاهرة", "الجيزة", "الإسكندرية", "المنصورة", "أسيوط", "طنطا", "الأقصر", "أسوان", "بورسعيد", "الزقازيق"]


def gen_city():
    return rng.choice(CITIES)


def gen_url():
    return f"https://{rng.choice(['portal', 'www', 'app'])}.{rng.choice(['example.gov.eg', 'company.com', 'service.org'])}/{rand_str(6, string.ascii_lowercase)}"


def gen_ip():
    return ".".join(str(rng.randint(1, 254)) for _ in range(4))


def gen_mrn():
    return digits(rng.randint(6, 9))


def gen_empid():
    return digits(rng.randint(4, 6))


def gen_salary():
    v = rng.randint(2, 40) * 500
    return f"{v:,}" if v >= 1000 and rng.random() < 0.5 else str(v)


def gen_caseno():
    return f"{rng.randint(1, 9999)} لسنة {rng.randint(2015, 2025)}"


GEN = {"PERSON": gen_person, "PERSON_EN": gen_person_en, "NID": gen_nid, "PHONE": gen_phone,
       "LANDLINE": gen_landline, "EMAIL": gen_email, "CARD": gen_card, "IBAN": gen_iban,
       "SECRET": gen_secret, "CAR_PLATE": gen_plate, "TAX_ID": gen_taxid,
       "COMMERCIAL_REG": gen_commercial, "PASSPORT": gen_passport, "URL": gen_url, "IP": gen_ip,
       "ADDRESS": gen_city, "MRN": gen_mrn, "EMPLOYEE_ID": gen_empid, "SALARY": gen_salary, "CASE_NO": gen_caseno}

# ---------------- Templates ----------------
TEMPLATES = [
    "حلل شكوى {PERSON}، رقمه القومي {NID}، وتليفونه {PHONE}",
    "المواطن {PERSON} بيشتكي من تأخر الطلب، كلمه على {PHONE}",
    "ابعت الرد على {EMAIL} وخلي {PERSON} يراجعه",
    "الموظفة {PERSON} رقمها {PHONE} وإيميلها {EMAIL}",
    "الرقم القومي للمريض {NID}",
    "تم التحويل على البطاقة {CARD} النهاردة",
    "حسابي البنكي {IBAN} ومحتاج أراجع الحركات",
    "اسمه {PERSON} وساكن في {ADDRESS}",
    "{PERSON} و{PERSON} حضروا الاجتماع",
    "الإعداد اللي عندي هو {SECRET} وعايز أدخل",
    "كلمني على {PHONE} لو في أي حاجة",
    "بيانات العميل: {PERSON} - {NID} - {EMAIL}",
    "Please summarize the complaint from {PERSON_EN}, phone {PHONE}",
    "Send the invoice to {EMAIL} for {PERSON_EN}",
    "My card number is {CARD} and my IBAN is {IBAN}",
    "Here is my config: {SECRET}",
    "تليفون المكتب {LANDLINE} داخلي 12",
    "اتصل بالفرع على {LANDLINE} أو على {PHONE}",
    "لوحة العربية {CAR_PLATE} اتسرقت امبارح",
    "البطاقة الضريبية {TAX_ID} للشركة",
    "رقم التسجيل الضريبي {TAX_ID} والسجل التجاري {COMMERCIAL_REG}",
    "جواز السفر رقم {PASSPORT} ينتهي السنة الجاية",
    "passport no: {PASSPORT} for {PERSON_EN}",
    "السيرفر على {IP} واللوحة على {URL}",
    "الدخول من الرابط {URL} بعد الظهر",
    "رقم الملف الطبي {MRN} للمريض {PERSON}",
    "الرقم الوظيفي {EMPLOYEE_ID} للموظف {PERSON}",
    "المرتب {SALARY} جنيه شهرياً للموظف {PERSON}",
    "قضية رقم {CASE_NO} متأجلة للأسبوع الجاي",
]

NEGATIVES = [
    "الاجتماع الساعة 5 يوم الخميس في القاعة الكبيرة",
    "المبلغ المطلوب 5000 جنيه والباقي 12000",
    "رقم الطلب 1234567890 بتاع الشحنة",
    "الطقس النهاردة حلو ونور الشمس جميلة",
    "اكتبلي ملخص عن تاريخ مصر القديمة",
    "الاجتماع يوم 20 يناير 2024 الساعة 10",
    "رقم الشحنة 123456789012 وصل المخزن",
    "The meeting is at 5 pm in room 12",
    "Order number 123456789012 shipped yesterday",
    "Please write a summary of the quarterly report",
    "نص عادي مفيهوش حاجة",
    "عايز أعرف الفرق بين الخطة الشهرية والسنوية",
    # كلمات ملتبسة (مش أسماء)
    "نور القمر ظاهر الليلة دي",
    "حسن الخلق من أهم صفات الموظف",
    "كان عندنا امل كبير في المشروع",
    "الهدى والرحمة في كل مكان",
    "جمال الطبيعة هناك بيخطف القلب",
    # أرقام قريبة من الحساسة
    "الخطة تتكون من 3 مراحل و 14 نشاط",
    "الميزانية 450000 والمصروفات 123456",
    "المبنى فيه 12 دور و 240 مكتب",
]

SLOT = re.compile(r"\{(\w+)\}")


def render(template):
    out, ents, pos = "", [], 0
    for m in SLOT.finditer(template):
        out += template[pos:m.start()]
        val = GEN[m.group(1)]()
        etype = "PERSON" if m.group(1) == "PERSON_EN" else m.group(1)
        ents.append({"type": etype, "start": len(out), "end": len(out) + len(val)})
        out += val
        pos = m.end()
    out += template[pos:]
    return out, ents


def make_table(path_csv, path_gold):
    """جدول للتقييم على الملفات: قيم حساسة معروفة في أعمدة ومعاها ملاحظات فيها قيم تانية."""
    header = ["الاسم", "الرقم القومي", "رقم الموبايل", "الايميل", "ملاحظات"]
    rows, gold = [], []
    for _ in range(TABLE_ROWS):
        name, nid, phone, mail = gen_person(), gen_nid(), gen_phone(), gen_email()
        other_phone = gen_phone()
        note = rng.choice([f"كلمني على {other_phone}", f"الرقم القومي للزوج {gen_nid()}", "مفيش ملاحظات"])
        rows.append([name, nid, phone, mail, note])
        gold.append({"cells": [name, nid, phone, mail], "note": note})
    with open(path_csv, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    with open(path_gold, "w", encoding="utf-8") as f:
        json.dump(gold, f, ensure_ascii=False)


if __name__ == "__main__":
    base = os.path.dirname(os.path.abspath(__file__))
    os.makedirs(os.path.join(base, "dataset"), exist_ok=True)
    path = os.path.join(base, "dataset", "data.jsonl")
    rows = []
    for _ in range(N_SENTENCES - N_NEGATIVES):
        text, ents = render(rng.choice(TEMPLATES))
        rows.append({"text": text, "entities": ents})
    for _ in range(N_NEGATIVES):
        rows.append({"text": rng.choice(NEGATIVES), "entities": []})
    rng.shuffle(rows)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    make_table(os.path.join(base, "dataset", "table.csv"), os.path.join(base, "dataset", "table_gold.json"))
    print(f"wrote {len(rows)} sentences to {path} + table of {TABLE_ROWS} rows")
