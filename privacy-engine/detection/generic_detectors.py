import base64
import ipaddress
import json
import re

from base import RegexRecognizer

FLAGS = re.IGNORECASE | re.ASCII

# ---------- Validators ----------
def jwt_ok(s: str) -> bool:
    """الجزء الأول لازم يكون JSON فيه alg."""
    try:
        head = s.split(".")[0]
        head += "=" * (-len(head) % 4)
        obj = json.loads(base64.urlsafe_b64decode(head))
        return isinstance(obj, dict) and "alg" in obj
    except Exception:
        return False


def ipv6_ok(s: str) -> bool:
    try:
        ipaddress.IPv6Address(s)
    except ValueError:
        return False
    return any(c in "0123456789abcdefABCDEF" for c in s)   # يمنع "::" لوحدها


# ---------- Patterns ----------
# مفاتيح PEM الخاصة: الهيدر + الجسم + الفوتر. لو الفوتر ناقص (نسخ ناقص) بنمسك الهيدر على الأقل.
PEM = (r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----"
       r"(?:[\s\S]*?-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----)?")

JWT = r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]*"

# scheme://user:pass@host...  (postgres, mongodb+srv, redis, amqp, https بكلمة سر ... إلخ)
CRED_URI = (r"\b[A-Za-z][A-Za-z0-9+.\-]*://[^\s/:@'\"<>]+:[^\s/@'\"<>]+@"
            r"[^\s'\"<>]*[^\s'\"<>.,;:!?)\]]")

# ADO / ODBC style: Server=..;Database=..;User Id=..;Password=..;
ADO = (r"\b(?:Server|Data Source|Host)\s*=[^;\n]+;[^\n]*?"
       r"(?:Password|Pwd)\s*=[^;\n]+;?")

URL_CHARS = r"[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]"
URL = r"\b(?:(?:https?|ftp)://|www\.)" + URL_CHARS + r"*[A-Za-z0-9/_\-=#%]"

OCT = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
IPV4 = rf"(?<![\d.]){OCT}(?:\.{OCT}){{3}}(?!\d|\.\d)"
IPV6 = r"(?<![\w:])[0-9A-Fa-f:.]{1,44}[0-9A-Fa-f:](?![\w:])"

GENERIC_RECOGNIZERS = [
    RegexRecognizer("SECRET", PEM, pack="core", confidence=0.99),
    RegexRecognizer("SECRET", JWT, pack="core", validator=jwt_ok,
                    confidence=0.9, invalid_confidence=0.8, flags=FLAGS),
    RegexRecognizer("SECRET", CRED_URI, pack="core", confidence=0.99, flags=FLAGS),
    RegexRecognizer("SECRET", ADO, pack="core", confidence=0.95, flags=FLAGS),
    RegexRecognizer("URL", URL, pack="core", confidence=0.9, flags=FLAGS),
    RegexRecognizer("IP", IPV4, pack="core", confidence=0.9),
    RegexRecognizer("IP", IPV6, pack="core", validator=ipv6_ok,
                    require_valid=True, confidence=0.9),
]