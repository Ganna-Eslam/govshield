import os
import sys

_base = os.path.dirname(os.path.abspath(__file__))
for sub in ("detection", "masking", "validation"):
    sys.path.insert(0, os.path.join(_base, sub))

from detect import detect
from mask import mask, restore
from validate import validate


def _neutralize(safe, mapping):
    """The masked text with every token replaced by blocks of the same length.

    The leak check then depends on the text alone and never on the random part of
    a token. A token like [[EMPLOYEE_ID_E269]] sits right after the "Employee ID"
    keyword and reads back as an employee number, so the same text used to be
    refused or accepted depending on which characters the token happened to draw.
    """
    out = safe
    for token in sorted(mapping, key=len, reverse=True):
        out = out.replace(token, "\u2588" * len(token))
    return out


def protect(text):
    # A refusal is shown in the app and may be written to a log, so it carries a
    # reason and a count and never a value from the text.
    try:
        dets = detect(text)

        # الأسرار التقنية بتتمنع ومبتتحولش لـToken
        secrets_found = sum(1 for d in dets if d.type == "SECRET")
        if secrets_found:
            return {"status": "blocked", "reason": "secret detected (%d match(es))" % secrets_found}

        safe, mapping = mask(text, dets)
        ok, reason = validate(_neutralize(safe, mapping), mapping)
        if not ok:
            return {"status": "blocked",
                    "reason": "%s (%d value(s) masked)" % (reason, len(mapping))}  # Fail-closed
        return {"status": "protected", "safe_text": safe, "mapping": mapping, "count": len(dets)}
    except Exception as e:
        # The exception text can quote the input, so only its type is reported.
        return {"status": "blocked", "reason": "error: %s" % type(e).__name__}  # Fail-closed