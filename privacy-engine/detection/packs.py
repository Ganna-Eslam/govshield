"""باكات gov / hr / health (أساسية): كلها بسياق (كلمة مفتاحية + رقم)، والرقم بس هو اللي بيتغطى.
مفيش كاشف بدون سياق هنا عن قصد: الأرقام دي بتتشابه مع أرقام عادية كتير.
"""
from egypt_detectors import ContextRecognizer

_NUM = r"(?<![A-Za-z0-9])([A-Z]{0,3}-?\d{%s})(?![A-Za-z0-9])"
_GAP = r"[^\d\n]{0,20}?"

# ---------------- health ----------------
MRN = ContextRecognizer(
    "MRN",
    r"(?:رقم\s*الملف\s*الطبي|الملف\s*الطبي|رقم\s*المريض|MRN|medical\s*record(?:\s*(?:no|number))?)"
    + _GAP + _NUM % "5,10", pack="health")

HEALTH_INS = ContextRecognizer(
    "HEALTH_INS",
    r"(?:رقم\s*الت[أا]مين\s*الصحي|الت[أا]مين\s*الصحي|بطاقة\s*العلاج|"
    r"health\s*insurance(?:\s*(?:no|number|id))?)"
    + _GAP + _NUM % "8,14", pack="health")

# ---------------- hr ----------------
EMPLOYEE_ID = ContextRecognizer(
    "EMPLOYEE_ID",
    r"(?:(?:الرقم|رقم|رقمه|رقمها|رقمي)\s*(?:ال)?وظيفي|كود\s*الموظف|رقم\s*الموظف|employee\s*(?:id|no|number|code)|staff\s*id)"
    + _GAP + _NUM % "3,10", pack="hr")

SOCIAL_INS = ContextRecognizer(
    "SOCIAL_INS",
    r"(?:رقم\s*الت[أا]مينات|الت[أا]مينات\s*الاجتماعية|الرقم\s*الت[أا]ميني|"
    r"social\s*insurance(?:\s*(?:no|number))?)"
    + _GAP + _NUM % "8,10", pack="hr")

SALARY = ContextRecognizer(
    "SALARY",
    r"(?:(?:ال)?(?:مرتب|راتب)(?:ي|ك|ه|ها|نا|كم|هم)?|salary|salaries|wage|wages)"
    r"[^\d\n]{0,15}?(?<![\d.,])(\d{1,3}(?:[,\u066C]\d{3})+(?:\.\d{1,2})?|\d{3,9}(?:\.\d{1,2})?)(?![\d])",
    pack="hr")

# Pay words other than "salary" (I earn 5000, بقبض 5000, income 3000$, 10k bonus). A price with a currency
# but no pay word ("4,200 EGP for 3 items") is NOT sensitive and stays visible. Same type as SALARY.
SALARY_PAY = ContextRecognizer(
    "SALARY",
    r"(?:\b(?:earn|earns|earning|earned|income|bonus|paid\s+me|pays?\s+me)\b|\u0628\u0642\u0628\u0636|\u0628\u064a\u0642\u0628\u0636|"
    r"\u0628\u062a\u0642\u0628\u0636|\u0628\u064a\u0623\u062e\u062f|\u0628\u064a\u0627\u062e\u062f|\u0628\u0623\u062e\u062f|\u0628\u0627\u062e\u062f|"
    r"\u062f\u062e\u0644\u064a?|\u0627\u062c\u0631\u064a?|\u0623\u062c\u0631\u064a?|\u0645\u0643\u0627\u0641\u0623\u0629|\u0628\u0648\u0646\u0635)"
    r"[^\d\n]{0,15}?[$\u20ac\u00a3]?\s?(?<![\d.,])"
    r"(\d{1,3}(?:[,\u066C]\d{3})+(?:\.\d{1,2})?[kKmM]?|\d{3,9}(?:\.\d{1,2})?[kKmM]?|\d{1,3}(?:\.\d)?[kK])(?![\dA-Za-z])",
    pack="hr")

# ---------------- gov ----------------
CASE_NO = ContextRecognizer(
    "CASE_NO",
    r"(?:قضية|قضيه|دعوى|دعوي|محضر|جنحة|جناية)\s*(?:رقم\s*)?"
    r"(\d{1,6}\s*(?:/|لسنة|لسنه)\s*\d{2,4})", pack="gov")

LICENSE_NO = ContextRecognizer(
    "LICENSE_NO",
    r"(?:رخصة\s*(?:القيادة|قيادة|السيارة|سيارة)|رخصه\s*(?:القياده|قياده)|"
    r"driving\s*licen[sc]e|licen[sc]e\s*(?:no|number))"
    + _GAP + _NUM % "6,12", pack="gov")

PACK_RECOGNIZERS = [MRN, HEALTH_INS, EMPLOYEE_ID, SOCIAL_INS, SALARY, SALARY_PAY, CASE_NO, LICENSE_NO]
