"""شكل موحّد للقيمة: نفس القيمة بأي كتابة (أرقام عربي، حروف خفية، فواصل) = نفس المفتاح."""
import re

from normalize import normalize

DIGIT_TYPES = {"NID", "PHONE", "LANDLINE", "CARD", "IBAN", "TAX_ID",
               "COMMERCIAL_REG", "PASSPORT"}


def canonical(vtype: str, value: str) -> str:
    t = normalize(value).text
    if vtype in DIGIT_TYPES:
        return re.sub(r"[\s\-]", "", t).upper()
    return " ".join(t.split()).casefold()