"""شكل موحّد للقيمة: نفس القيمة بأي كتابة (أرقام عربي، حروف خفية، فواصل) = نفس المفتاح."""
import re

from normalize import normalize

# الأنواع اللي الفواصل/المسافات فيها ملهاش معنى
DIGIT_TYPES = {"NID", "PHONE", "LANDLINE", "CARD", "IBAN", "TAX_ID",
               "COMMERCIAL_REG", "PASSPORT", "MRN", "HEALTH_INS",
               "EMPLOYEE_ID", "SOCIAL_INS", "LICENSE_NO"}


def canonical(vtype: str, value: str) -> str:
    t = normalize(value).text
    if vtype in DIGIT_TYPES:
        return re.sub(r"[\s\-]", "", t).upper()
    return " ".join(t.split()).casefold()
