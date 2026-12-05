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
    r"(?:المرتب|الراتب|مرتبه|راتبه|مرتبها|راتبها|salary)"
    r"[^\d\n]{0,15}?(?<![\d.,])(\d{1,3}(?:[,\u066C]\d{3})+(?:\.\d{1,2})?|\d{3,9}(?:\.\d{1,2})?)(?![\d])",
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

PACK_RECOGNIZERS = [MRN, HEALTH_INS, EMPLOYEE_ID, SOCIAL_INS, SALARY, CASE_NO, LICENSE_NO]
