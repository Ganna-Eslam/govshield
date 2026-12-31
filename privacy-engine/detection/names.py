"""أسماء الأشخاص: قاموس + قواعد للكلمات الملتبسة (نور، حسن...) والأسماء المركبة (عبد الرحمن، عبدالله).

- الكلمة الملتبسة لوحدها (مثلاً "نور الشمس") مبتتحماش، إلا لو معاها سياق: لقب، اسم تاني جنبها، كنية أو "اسمه".
  GOVSHIELD_AMBIGUOUS=strict بيحميها حتى لوحدها (أمان أكتر وإنذارات كاذبة أكتر).
- أسماء إضافية: names_extra.txt، والكلمات الملتبسة: names_ambiguous.txt (الاتنين قابلين للتعديل).
"""
import os
import re
from pathlib import Path

from base import Detection, Recognizer

AR_LETTERS = str.maketrans("\u0623\u0625\u0622\u0629", "\u0627\u0627\u0627\u0647")

# Strict: أي اسم أول من القائمة يتحمي حتى لو لوحده (Fail-Closed). الـGUI بيغيّرها وقت التشغيل.
STRICT_NAMES = os.environ.get("GOVSHIELD_STRICT_NAMES", "1") == "1"
AMBIGUOUS_MODE = os.environ.get("GOVSHIELD_AMBIGUOUS", "context")   # context | strict

_HERE = Path(__file__).resolve().parent

FIRST_NAMES_RAW = """
محمد احمد محمود مصطفى علي عمر يوسف ابراهيم اسماعيل خالد حسن حسين طارق عمرو كريم ياسر
هشام ايمن سامح وائل اسلام عبد سعيد صلاح رضا ماجد مجدي رامي شريف امير ادم زياد مروان
هيثم سيد فتحي جمال نبيل عادل ماهر ممدوح طه حمدي حازم مصطفي
فاطمة مريم منى سارة نور هبة ايمان اية هدى دعاء رنا رحمة سلمى نادية امل داليا اميرة
شيماء نهى ريهام جنة ياسمين مي منة ندى هند سمر سلوى عايدة سعاد نجلاء
"""
TITLES_RAW = """
السيد السيدة الاستاذ الاستاذة استاذ استاذة المهندس المهندسة مهندس مهندسة
الدكتور الدكتورة دكتور دكتورة الحاج الحاجة المواطن المواطنة الموظف الموظفة
المريض المريضة العميل العميلة اسمه اسمها اسمي اسم الاسم يدعى تدعى المدعو المدعوة
"""
KUNYA_RAW = "ام ابو ابن بنت"
# كلمات لقب في الأصل بس بتبقى اسم أب لما تيجي بعد اسم ("هبة السيد إبراهيم")
FATHER_WORDS_RAW = "السيد"


def norm_ar(s: str) -> str:
    return s.translate(AR_LETTERS)


def _load_words(path) -> set:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return set()
    words = set()
    for line in text.splitlines():
        for w in line.split("#")[0].split():
            words.add(norm_ar(w))
    return words


FIRST_NAMES = {norm_ar(w) for w in FIRST_NAMES_RAW.split()} | _load_words(
    os.environ.get("GOVSHIELD_NAMES_EXTRA", _HERE / "names_extra.txt"))
AMBIGUOUS = _load_words(os.environ.get("GOVSHIELD_NAMES_AMBIGUOUS", _HERE / "names_ambiguous.txt"))
FIRST_NAMES |= AMBIGUOUS
TITLES = {norm_ar(w) for w in TITLES_RAW.split()}
KUNYA = {norm_ar(w) for w in KUNYA_RAW.split()}
FATHER_WORDS = {norm_ar(w) for w in FATHER_WORDS_RAW.split()}
WORD = re.compile(r"[\u0621-\u064A]+")
# أسماء مركبة بـ"الدين": سيف الدين، صلاح الدين، نور الدين... الكلمتين اسم واحد
DIN_PREFIX = {norm_ar(w) for w in "صلاح سيف نور علاء عز جمال محيي محي شمس بدر تقي زين نجم ضياء كمال فخر سعد حسام بهاء شهاب ناصر".split()}


# ---------------------------------------------------------------- Latin-script names
# Egyptian and Arab first names written in English letters ("omnia magdy", "Ahmed Hassan"). The English
# NER model needs capital letters and a sentence around the name, so a lowercase name typed in a chat
# message slips past it. This list catches them regardless of case.
LATIN_FIRST_RAW = """
mohamed muhammad mohammed mohamad mohammad mahmoud mahmood mostafa mustafa moustafa ahmed ahmad ahmet
ali omar omer amr amro youssef yousef yusuf youssif ibrahim ibrahem ismail ismael khaled khalid hassan
hasan hussein hussain hosny hossam hossem tarek tarik karim kareem yasser yaser hesham hisham ayman
sameh samih wael islam said saeed salah salah-eldin reda rida maged majed magdy magdi mohsen ramy rami
sherif sherief amir ameer ziad ziyad marwan haitham haytham sayed sayyed fathy fathi gamal jamal nabil
adel adil maher mamdouh mamdooh taha hamdy hamdi hazem mina mena michael mark george peter fady fadi
bishoy kirollos kyrillos moaz moataz moemen mo'men akram anas bilal hatem refaat shady sabry essam
ghanem fahd louay mohannad hany hani wesam osama usama hamada hamza nasser naser abdelrahman abdallah
abdullah abdelaziz abdelfattah abdelhamid abdelmoneim abdelnasser abdelkader abdelhady abdelaal
fatma fatima fatimah mariam maryam mona mouna sara sarah nour noor heba hiba iman eman aya haya hoda
huda doaa dua rana rahma salma nadia nadya amal dalia dalya amira shaimaa shaymaa shimaa nouran nourhan
reham riham jannah janna yasmin yasmine yasmeen menna manna nada hend hind samar salwa aida ayda naglaa
omnia omneya omnya yara laila layla leila lina rawan joudy jody malak ghada ghadeer hanan hanaa heba
marwa mervat mirna mirette nermeen nirmeen noha nehal nancy rasha reem rowan sahar samah samia sawsan
shahd shereen sherine suzan suzanne tasneem walaa yomna zeinab zainab zeina
"""
LATIN_AMBIGUOUS_RAW = "nour noor mina mena mark may mai nada hope adam rana yara lina malak mo"
LATIN_FIRST = {w.lower() for w in LATIN_FIRST_RAW.split()}
LATIN_AMBIGUOUS = {w.lower() for w in LATIN_AMBIGUOUS_RAW.split()}
LATIN_TITLES = {"mr", "mrs", "ms", "miss", "dr", "eng", "prof", "mister", "madam", "name", "named", "called"}
LATIN_WORD = re.compile(r"(?<![\w@.\-/])([A-Za-z][A-Za-z'\-]{1,24})(?![\w@]|\.\w)")


def find_latin_names(text):
    """[(start, end, confidence)] for names typed in English letters, any case. A name is a known
    first name, followed by up to two more known names or Capitalised words. A known name alone is
    protected too (strict mode), unless it is also an ordinary word."""
    words = [(m.start(), m.end(), m.group(1)) for m in LATIN_WORD.finditer(text)]
    out, i = [], 0
    while i < len(words):
        s, e, w = words[i]
        lw = w.lower().strip("'-")
        introduced = (lw not in LATIN_FIRST and lw not in LATIN_INTRO_STOP and len(lw) > 1
                      and LATIN_INTRO.search(text[max(0, s - 40):s]) is not None)
        if lw not in LATIN_FIRST and not introduced:
            i += 1
            continue
        j = i
        while j + 1 < len(words) and j - i < 2 and text[words[j][1]:words[j + 1][0]] == " ":
            nw = words[j + 1][2]
            if nw.lower().strip("'-") in LATIN_FIRST or (nw[0].isupper() and nw[1:].islower() and len(nw) > 2):
                j += 1
            else:
                break
        multi = j > i
        titled = i > 0 and words[i - 1][2].lower() in LATIN_TITLES and text[words[i - 1][1]:s].strip(" :.") == ""
        if multi or titled or introduced:
            conf = 0.85
        elif STRICT_NAMES and lw not in LATIN_AMBIGUOUS:
            conf = 0.6
        elif STRICT_NAMES and AMBIGUOUS_MODE == "strict":
            conf = 0.5
        else:
            conf = None
        if conf is not None:
            out.append((s, words[j][1], conf))
        i = j + 1
    return out


# "اسمي ..." / "my name is ...": the next word is a name even when no list knows it (a rare name, or a name that
# speech-to-text misspelled: "منا" for "منى").
INTRO_SURE = {"اسمي"}
# "اسمه تقرير" can be a file: after these the unknown word counts only when a known name follows it.
INTRO_MAYBE = {"اسمه", "اسمها", "الاسم", "اسم"}
INTRO_STOP = {norm_ar(w) for w in """
هو هي مش ليس في من على عن ده دي هنا موجود مكتوب متسجل مسجل بالكامل الكامل كامل الاول الاخير الثلاثي الرباعي
الحقيقي بالعربي بالانجليزي كان كانت لو بس كمان ايضا يا الاستاذ الاستاذة الدكتور الدكتورة المهندس المهندسة
""".split()}
LATIN_INTRO = re.compile(r"\bmy\s+(?:full\s+)?name(?:\s+is|['\u2019]s)\s+$", re.IGNORECASE)
LATIN_INTRO_STOP = {"not", "on", "in", "the", "a", "an", "also", "mr", "mrs", "ms", "miss", "dr", "eng", "prof",
                    "missing", "wrong", "written", "misspelled", "spelled", "there", "here", "still", "listed"}


def _mark_introduced(words, text):
    """Give the unknown word after an introduction the same mark as a known name ("عبد")."""
    for i in range(1, len(words)):
        s, e, w = words[i]
        cue = words[i - 1][2]
        if (w in FIRST_NAMES or w in KUNYA or w in TITLES or w in INTRO_STOP or len(w) < 2
                or text[words[i - 1][1]:s].strip(" :\t") or "\n" in text[words[i - 1][1]:s]):
            continue
        followed = (i + 1 < len(words) and words[i + 1][2] in FIRST_NAMES and _adjacent(text, e, words[i + 1][0]))
        if cue in INTRO_SURE or (cue in INTRO_MAYBE and followed):
            words[i] = (s, e, "عبد")
    return words


def _adjacent(text, a_end, b_start):
    return text[a_end:b_start].strip() == ""


_PREP_NEXT = re.compile(r"\s+(?:ال|[0-9\u0660-\u0669%])")


def _is_preposition(text: str, start: int, end: int) -> bool:
    """"علي" الحرف (على) مش الاسم: مكتوبة بالألف المقصورة، أو جاية قبل "ال..." أو رقم
    ("زوّد علي الرواتب 20%"). كلمة لوحدها بس، وأي اسم قبلها أو لقب بيخليها اسم (بيتفحص برّه)."""
    raw = text[start:end]
    if raw.endswith("\u0649"):
        return True
    return bool(_PREP_NEXT.match(text, end))


def _is_abd_compound(w: str) -> bool:
    """عبدالله / عبدالرحمن / عبدالعزيز... (مكتوبة ملزوقة)."""
    return w.startswith("عبد") and len(w) >= 6


class NameRecognizer(Recognizer):
    entity = "PERSON"
    pack = "core"

    def find(self, text, norm):
        words, attached = [], set()          # attached: "عبدالله" مكتوبة ملزوقة (مش محتاجة تتدمج مع الكلمة اللي بعدها)
        for m in WORD.finditer(text):
            s, e, w = m.start(), m.end(), norm_ar(m.group())
            # واو العطف اللازقة: "وأحمد" -> "أحمد" و"وأبو" -> "أبو"
            if (w not in FIRST_NAMES and w not in KUNYA and w.startswith("\u0648")
                    and (w[1:] in FIRST_NAMES or w[1:] in KUNYA or _is_abd_compound(w[1:]))):
                s, w = s + 1, w[1:]
            # "وعبدالرحمن" / "وعبدالله": واو العطف لازقة في اسم "عبد..." (كانت بتفوّت الاسم كله)
            if (w not in FIRST_NAMES and w.startswith("\u0648") and _is_abd_compound(w[1:])
                    and w[1:] not in FIRST_NAMES):
                s, w = s + 1, w[1:]
            if _is_abd_compound(w) and w not in FIRST_NAMES:
                w = "عبد"
                attached.add(s)
            words.append([s, e, w])

        # "عبد الرحمن" / "عبد الله": الكلمتين اسم واحد
        merged, k = [], 0
        while k < len(words):
            cur = words[k]
            if (cur[2] == "عبد" and cur[0] not in attached and k + 1 < len(words)
                    and words[k + 1][2].startswith("ال") and _adjacent(text, cur[1], words[k + 1][0])):
                merged.append([cur[0], words[k + 1][1], "عبد"])
                k += 2
            else:
                merged.append(cur)
                k += 1
        # "سيف الدين" / "صلاح الدين": الكلمتين اسم واحد (بنعامله زي "عبد" عشان يتحمي)
        merged2, k = [], 0
        while k < len(merged):
            cur = merged[k]
            if (cur[2] in DIN_PREFIX and k + 1 < len(merged) and merged[k + 1][2] == "الدين"
                    and _adjacent(text, cur[1], merged[k + 1][0])):
                merged2.append([cur[0], merged[k + 1][1], "عبد"])
                k += 2
            else:
                merged2.append(cur)
                k += 1
        words = _mark_introduced([tuple(w) for w in merged2], text)

        results = []
        i = 0
        while i < len(words):
            # كنية: أم/أبو/ابن/بنت + اسم
            if (words[i][2] in KUNYA and i + 1 < len(words)
                    and words[i + 1][2] in FIRST_NAMES
                    and _adjacent(text, words[i][1], words[i + 1][0])):
                j = i + 1
                while (j + 1 < len(words) and j - i < 3
                       and (words[j + 1][2] in FIRST_NAMES or words[j + 1][2] in FATHER_WORDS)
                       and _adjacent(text, words[j][1], words[j + 1][0])):
                    j += 1
                s, e = words[i][0], words[j][1]
                results.append(Detection("PERSON", s, e, text[s:e], 0.85, "dictionary"))
                i = j + 1
                continue

            if words[i][2] in FIRST_NAMES:
                j = i
                while (j + 1 < len(words) and j - i < 3
                       and (words[j + 1][2] in FIRST_NAMES or words[j + 1][2] in FATHER_WORDS)
                       and _adjacent(text, words[j][1], words[j + 1][0])):
                    j += 1
                titled = (i > 0 and words[i - 1][2] in TITLES
                          and _adjacent(text, words[i - 1][1], words[i][0]))
                multi = (j - i + 1) >= 2
                if (not multi and not titled and words[i][2] == "علي"
                        and _is_preposition(text, words[i][0], words[i][1])):
                    i = j + 1                 # "علي" حرف جر في الجملة، مش اسم
                    continue
                firm = any(words[x][2] not in AMBIGUOUS for x in range(i, j + 1))
                if multi or titled:
                    conf = 0.85
                elif STRICT_NAMES and firm:
                    conf = 0.6
                elif STRICT_NAMES and AMBIGUOUS_MODE == "strict":
                    conf = 0.5            # كلمة ملتبسة لوحدها: بتتحمي بس في الوضع الصارم
                else:
                    conf = None
                if conf is not None:
                    s, e = words[i][0], words[j][1]
                    results.append(Detection("PERSON", s, e, text[s:e], conf, "dictionary"))
                i = j + 1
            else:
                i += 1
        for a, b, conf in find_latin_names(text):
            results.append(Detection("PERSON", a, b, text[a:b], conf, "dictionary"))
        return results
