"""Builds fine-tuning data for GLiNER (labels: person, address) in the GLiNER training format.

    python tools/make_gliner_train.py            # writes tools/gliner_data/{train,val,test}.json
    python tools/make_gliner_train.py --n 6000   # more training sentences

Why it is built this way
  * names are split in two sets: TRAIN names appear only in train.json, TEST names only in val/test.json,
    so the score on test says whether the model learned "what a name looks like", not the list.
  * hard negatives are the words a model wrongly called a person (first-person words with a glued letter:
    باسمي ورقمي عنواني ...; cities; jobs; field labels) and noisy OCR-like text with NO entity.
  * everything is fake: no real person's data.
Format: [{"tokenized_text": [...words...], "ner": [[first_token, last_token_inclusive, "person"], ...]}]
"""
import argparse
import json
import random
import re
from pathlib import Path

M = ("أحمد محمد محمود مصطفى علي عمر يوسف إبراهيم إسماعيل حسن حسين خالد طارق عمرو هشام كريم سامح ياسر وائل أيمن رامي "
     "شريف تامر باسم عادل ماجد نبيل صلاح فتحي سعيد حاتم أسامة إيهاب مجدي رضا جمال عصام ممدوح سيف زياد مازن بلال "
     "عبدالله عبدالرحمن عبدالعزيز عبدالحميد فارس هاني أشرف ناصر صبري منير عماد وليد ثروت لطفي بهاء مدحت أنور "
     "حمادة كمال سمير رفعت شعبان رمضان جابر عوض فؤاد غريب قطب زكريا يحيى موسى عيسى داود سليمان نادر ضياء").split()
F = ("فاطمة عائشة مريم منى هدى سلمى نورهان دينا ياسمين آية أسماء إيمان شيماء رحاب هبة سارة ندى مروة رنا ريم "
     "لمياء ولاء سمر نهى هالة وفاء سناء أمل نجلاء نادية جيهان عبير رشا غادة داليا ميرفت سوسن إنجي بسمة "
     "هاجر جميلة زينب خديجة رقية صفاء سعاد ليلى لبنى مها نيرمين أميرة شهد رحمة جنى لينا تقى").split()
SUR = ("الشريف الجمل النجار الحداد السيد عبدالله الدسوقي المصري الشاذلي البحيري الطحان الفقي حجازي الجندي "
       "عثمان رمضان شحاتة سلامة بدوي خليل منصور فرج عيد زيدان جاد الله العدوي الشرقاوي البنا العطار القاضي "
       "مرسي نصار حافظ الصاوي الحلواني الجزار هلال الألفي صقر مهران").split()
# held-out names (never used in training sentences)
TEST_M = "رأفت صابر ماهر نشأت حازم أدهم عزت مكرم شادي بكر لؤي يسري عاطف جلال".split()
TEST_F = "علا ميادة فريدة سهير حنان مي أروى تغريد إلهام نيفين ريهام نسمة عفاف".split()
TEST_SUR = "الخولي مبروك الرفاعي القصبي سرحان الأشقر عوف الهواري نجيب كامل".split()
CITIES = ("القاهرة الجيزة الإسكندرية طنطا المنصورة أسيوط سوهاج الأقصر أسوان بنها الزقازيق دمياط بورسعيد السويس "
          "الإسماعيلية الفيوم بني سويف المنيا قنا شبين الكوم دمنهور كفر الشيخ الغردقة العبور الشروق مدينة نصر "
          "المعادي الدقي المهندسين الهرم 6 أكتوبر التجمع").split()
CITIES_EN = "Cairo Giza Alexandria Tanta Mansoura Assiut Luxor Aswan Zagazig Damietta Suez Ismailia Fayoum Minya".split()
STREETS = ["شارع التحرير", "شارع الجمهورية", "شارع النصر", "شارع الجيش", "شارع فيصل", "شارع الهرم", "كورنيش النيل",
           "شارع البحر", "شارع الثورة", "شارع جامعة الدول", "طريق الإسكندرية الصحراوي", "شارع المحطة", "شارع سعد زغلول"]
TITLES = ["الدكتور", "الدكتورة", "المهندس", "المهندسة", "الأستاذ", "الأستاذة", "السيد", "السيدة", "أ/", "م/", "د/", "الحاج", "المستشار"]
TITLES_EN = ["Dr.", "Eng.", "Mr.", "Mrs.", "Ms.", "Prof."]
EN_FIRST = "Ahmed Mohamed Mahmoud Omar Youssef Khaled Tarek Hassan Karim Mona Sara Dina Nour Hana Laila Mariam Hossam Rania".split()
EN_LAST = "Ibrahim Mostafa Saleh Fathy Nasser Said Abdelrahman Elsayed Farouk Gamal".split()
TEST_EN_FIRST = "Adel Samir Heba Salma Walid Yara Hazem Nada Fady Reem".split()   # held out
TEST_EN_LAST = "Shaker Morsi Awad Zaki Lotfy Hamdy Selim".split()
ROLES = ["مهندس", "محاسب", "طبيب", "مدرس", "موظف", "مدير", "محامي", "صيدلي", "فني", "مندوب مبيعات", "مدير مبيعات",
         "رئيس الجامعة", "عميد الكلية", "معيد", "سكرتير", "مساعد", "مشرف"]
LABELS_AR = ["الاسم", "اسم العميل", "اسم الموظف", "العنوان", "المدينة", "الوظيفة", "رقم الهاتف", "الرقم القومي",
             "البريد الإلكتروني", "الجنسية", "تاريخ الميلاد", "الحالة الاجتماعية", "الاسم الكامل", "جهة العمل"]
# the words a model took for a person: first-person words, with and without a glued letter
SELF = ["اسمي", "باسمي", "رقمي", "ورقمي", "عنواني", "وعنواني", "بياناتي", "وبياناتي", "ايميلي", "وإيميلي", "تليفوني", "وتليفوني",
        "موبايلي", "بريدي", "مدينتي", "بلدي", "وظيفتي", "شغلي", "رقمي القومي", "ورقمي القومي", "بطاقتي", "جواز سفري",
        "my name", "my address", "my phone", "my email", "my data"]
PLAIN = ["المنصورة", "طنطا", "رقمي", "الفاتورة", "العقد", "الشركة", "المستند", "الطلب", "التقرير", "الاستمارة",
         "القرار", "الجامعة", "الإدارة", "الاجتماع", "الميزانية", "نور", "ورد", "حسن", "أمل", "عزة", "سلام", "بدر"]

TOK = re.compile(r"\w+|[^\w\s]", re.UNICODE)


def tok(text):
    return [(m.group(), m.start(), m.end()) for m in TOK.finditer(text)]


class Builder:
    """Builds a sentence from parts; parts tagged "person"/"address" become spans."""

    def __init__(self):
        self.parts = []

    def t(self, s):
        self.parts.append((s, None))
        return self

    def e(self, s, label):
        self.parts.append((s, label))
        return self

    def build(self):
        text, spans = "", []
        for s, lab in self.parts:
            if text and not text.endswith((" ", "\n")) and not s.startswith((" ", "،", ".", ":", ",", "؟", "!")):
                text += " "
            if lab:
                spans.append((len(text), len(text) + len(s), lab))
            text += s
        words = tok(text)
        ner = []
        for a, b, lab in spans:
            idx = [i for i, (_, s, e) in enumerate(words) if s >= a and e <= b]
            if idx:
                ner.append([idx[0], idx[-1], lab])
        return {"tokenized_text": [w for w, _, _ in words], "ner": ner}


def make_name(rng, male, female, sur, en=None):
    en_first, en_last = en or (EN_FIRST, EN_LAST)
    en_ok = True
    r = rng.random()
    if en_ok and r < 0.12:
        return f"{rng.choice(en_first)} {rng.choice(en_last)}" + (f" {rng.choice(en_last)}" if rng.random() < 0.3 else "")
    first = rng.choice(male if rng.random() < 0.55 else female)
    father = rng.choice(male)
    k = rng.random()
    if k < 0.15:
        return first
    if k < 0.35:
        return f"{first} {rng.choice(sur)}"
    if k < 0.75:
        return f"{first} {father}"
    return f"{first} {father} {rng.choice(male)}" + (f" {rng.choice(sur)}" if rng.random() < 0.3 else "")


def make_address(rng):
    k = rng.random()
    city = rng.choice(CITIES)
    if k < 0.15:
        return city
    if k < 0.45:
        return f"{rng.randint(1, 120)} {rng.choice(STREETS)}، {city}"
    if k < 0.75:
        return f"{rng.choice(STREETS)} عمارة {rng.randint(1, 60)} الدور {rng.randint(1, 9)}، {city}"
    if k < 0.9:
        return f"{rng.randint(1, 90)} {rng.choice(['Tahrir St', 'Nile Corniche', 'Gamal Abdel Nasser St'])}, {rng.choice(CITIES_EN)}"
    return f"{city}، {rng.choice(['مصر', 'محافظة ' + rng.choice(CITIES[:20])])}"


PERSON_T = [
    lambda n, r: [("اسمي", None), (n, "person")],
    lambda n, r: [("اسمه", None), (n, "person")],
    lambda n, r: [("العميل", None), (n, "person"), ("اشتكى من الفاتورة", None)],
    lambda n, r: [("قابلت", None), (r.choice(TITLES), None), (n, "person"), ("امبارح", None)],
    lambda n, r: [("الاسم:", None), (n, "person")],
    lambda n, r: [("ابعت العقد ل", None), (n, "person"), ("النهاردة", None)],
    lambda n, r: [("الموظف", None), (n, "person"), ("بيشتغل", None), ("في", None), (r.choice(["الحسابات", "المبيعات", "الموارد البشرية"]), None)],
    lambda n, r: [("حلل", None), ("شكوى", None), (n, "person")],
    lambda n, r: [(r.choice(TITLES), None), (n, "person"), ("راجع الملف", None)],
    lambda n, r: [("Please send the report to", None), (n, "person"), ("by Friday", None)],
    lambda n, r: [("Customer name:", None), (n, "person")],
    lambda n, r: [("تم تعيين", None), (r.choice(TITLES), None), (n, "person"), ("بوظيفة", None), (r.choice(ROLES), None)],
    lambda n, r: [(n, "person"), ("قال إن الاجتماع اتأجل", None)],
    lambda n, r: [("بيانات", None), (n, "person"), ("ومعاه", None), (r.choice(["أخوه", "زميله", "مديره"]), None)],
]
ADDR_T = [
    lambda a, r: [("عنواني", None), (a, "address")],
    lambda a, r: [("ساكن في", None), (a, "address")],
    lambda a, r: [("العنوان:", None), (a, "address")],
    lambda a, r: [("ابعت الطرد على", None), (a, "address")],
    lambda a, r: [("Delivery address:", None), (a, "address")],
    lambda a, r: [("مقر الشركة في", None), (a, "address")],
]
BOTH_T = [
    lambda n, a, r: [("اسمي", None), (n, "person"), ("وعنواني", None), (a, "address")],
    lambda n, a, r: [("العميل", None), (n, "person"), ("ساكن في", None), (a, "address")],
    lambda n, a, r: [("الاسم:", None), (n, "person"), ("العنوان:", None), (a, "address")],
    lambda n, a, r: [("My name is", None), (n, "person"), ("and I live at", None), (a, "address")],
]


def negative(rng):
    k = rng.random()
    b = Builder()
    if k < 0.30:                                    # first-person words (the real bug): NO entity
        w = rng.choice(SELF)
        b.t(rng.choice(["اكتبلي رسالة رسمية", "ابعتلي", "عايز أكتب بيانات", "حط", "Write a letter with", "فيه مشكلة في"])).t(w)
        if rng.random() < 0.6:
            b.t(rng.choice(["وتليفوني", "ورقمي القومي", "وإيميلي", "and my phone", "ورقم الهاتف"]))
    elif k < 0.45:                                  # label + value is not a name
        b.t(rng.choice(LABELS_AR)).t(":").t(rng.choice(["مطلوب", "غير متاح", "—", rng.choice(ROLES), "........"]))
    elif k < 0.60:                                  # job titles / roles
        b.t("وظيفته").t(rng.choice(ROLES)).t("في").t(rng.choice(["الشركة", "الجامعة", "المستشفى", "البنك"]))
    elif k < 0.72:                                  # plain words, ambiguous words used as words
        b.t(rng.choice(["النهاردة", "بنراجع", "ابعت لي"])).t(rng.choice(PLAIN)).t(rng.choice(["بسرعة", "بكرة", "من فضلك"]))
    elif k < 0.80:                                  # ambiguous name-words used as normal words
        b.t(rng.choice(["الجو", "الورد", "الأمل", "النور"])).t(rng.choice(["جميل", "كتير", "بيزيد", "اتقطع"])).t(rng.choice(["النهاردة", "هنا", "قوي"]))
    else:                                           # noisy OCR-like text: no entity at all
        n = rng.randint(6, 16)
        letters = "ابتثجحخدذرزسشصضطظعغفقكلمنهوي"
        words = ["".join(rng.choice(letters) for _ in range(rng.randint(2, 7))) for _ in range(n)]
        for i in range(n):
            if rng.random() < 0.3:
                words[i] = rng.choice(["eae", "Moy", "Coa", "Say", "po", "ate", "ut", "ott", "gm", "Aye", "ment", "sill", "—", "٠", "١٤"])
        b.t(" ".join(words))
    return b.build()


def sentence(rng, male, female, sur, en=None):
    k = rng.random()
    if k < 0.40:
        n = make_name(rng, male, female, sur, en)
        return Builder_from(PERSON_T[rng.randrange(len(PERSON_T))](n, rng))
    if k < 0.55:
        return Builder_from(ADDR_T[rng.randrange(len(ADDR_T))](make_address(rng), rng))
    if k < 0.70:
        return Builder_from(BOTH_T[rng.randrange(len(BOTH_T))](make_name(rng, male, female, sur, en), make_address(rng), rng))
    if k < 0.80:                                    # a city alone / with "في": address only, never a person
        return Builder_from([("بنزور", None), ("فرع", None), (rng.choice(CITIES), "address")]) if rng.random() < 0.5 else \
            Builder_from([("Tanta", None)] if rng.random() < 0.0 else [("السفر ل", None), (rng.choice(CITIES), "address")])
    return negative(rng)


def Builder_from(parts):
    b = Builder()
    for s, lab in parts:
        (b.e(s, lab) if lab else b.t(s))
    return b.build()


def convert_jsonl(path):
    """Hend's char-span jsonl (text, entities) -> GLiNER format, keeping only PERSON/ADDRESS."""
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        words = tok(r["text"])
        ner = []
        for e in r.get("entities", []):
            lab = {"PERSON": "person", "ADDRESS": "address"}.get(e["type"])
            if not lab:
                continue
            idx = [i for i, (_, s, en) in enumerate(words) if s >= e["start"] and en <= e["end"]]
            if idx:
                ner.append([idx[0], idx[-1], lab])
        out.append({"tokenized_text": [w for w, _, _ in words], "ner": ner})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=5000)
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "gliner_data"))
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--extra-test", nargs="*", default=[], help="Hend's jsonl files (kept out of training)")
    a = ap.parse_args()
    rng = random.Random(a.seed)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    train = [sentence(rng, M, F, SUR) for _ in range(a.n)]
    val = [sentence(rng, TEST_M, TEST_F, TEST_SUR, (TEST_EN_FIRST, TEST_EN_LAST)) for _ in range(max(300, a.n // 10))]
    test = [sentence(rng, TEST_M, TEST_F, TEST_SUR, (TEST_EN_FIRST, TEST_EN_LAST)) for _ in range(max(500, a.n // 8))]
    for f in a.extra_test:
        test += convert_jsonl(f)
    for name, data in (("train", train), ("val", val), ("test", test)):
        (out / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        ents = sum(len(d["ner"]) for d in data)
        print(f"{name}: {len(data)} sentences, {ents} entities, {sum(1 for d in data if not d['ner'])} with none")
    print("written to", out)


if __name__ == "__main__":
    main()
