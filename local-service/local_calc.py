"""Local arithmetic on hidden numbers.

The AI never sees a salary or a budget: it sees a token. So it cannot answer "half of
this salary". Here the calculation is done on this computer, from the real value, and
only the RESULT is handed to the AI as one more token ([[CALC_XXXX]]). The AI writes
the token in its answer and the normal restore puts the number back. The original
value is never sent, and a result is only a number the person asked for.

Only a small set of plain operations is understood (half, double, third, quarter,
monthly -> yearly, X% of / after +X% / after -X%, and sum / average of several hidden values). Anything
else is left alone and behaves as before. This module never blocks a request.
"""
import re

NUMERIC_TYPES = ("SALARY", "BUDGET", "AMOUNT")
_TOKEN_RE = re.compile(r"\[\[(?:" + "|".join(NUMERIC_TYPES) + r")_[0-9A-F]+\]\]")
_DIGITS = str.maketrans("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669\u066b\u066c",
                        "0123456789.,")
_W = r"(?<![\w\u0600-\u06FF])"
_E = r"(?![\w\u0600-\u06FF])"

HALF = ("half", "halve", "\u0646\u0635", "\u0646\u0635\u0641", "\u0627\u0644\u0646\u0635\u0641")
DOUBLE = ("double", "twice", "\u0636\u0639\u0641", "\u0636\u0639\u0641\u064a\u0646", "\u0627\u0644\u0636\u0639\u0641",
          "\u0645\u0636\u0627\u0639\u0641")
THIRD = ("third", "\u062b\u0644\u062b", "\u0627\u0644\u062b\u0644\u062b", "\u062a\u0644\u062a", "\u0627\u0644\u062a\u0644\u062a")
QUARTER = ("quarter", "\u0631\u0628\u0639", "\u0627\u0644\u0631\u0628\u0639")
UP = ("increase", "raise", "bonus", "rise", "plus", "\u0632\u064a\u0627\u062f\u0629", "\u0632\u0648\u062f", "\u0632\u0648\u0651\u062f",
      "\u0639\u0644\u0627\u0648\u0629", "\u0627\u0631\u0641\u0639", "\u0631\u0641\u0639", "\u062a\u0632\u064a\u062f")
DOWN = ("decrease", "discount", "deduct", "deduction", "reduce", "tax", "\u062e\u0635\u0645", "\u0627\u062e\u0635\u0645",
        "\u0627\u0633\u062a\u0642\u0637\u0627\u0639", "\u0646\u0642\u0635", "\u0636\u0631\u064a\u0628\u0629", "\u062a\u062e\u0641\u064a\u0636")
SUM = ("sum", "total", "add", "\u0645\u062c\u0645\u0648\u0639", "\u0627\u0644\u0645\u062c\u0645\u0648\u0639", "\u0627\u062c\u0645\u0627\u0644\u064a",
       "\u0625\u062c\u0645\u0627\u0644\u064a", "\u0627\u062c\u0645\u0639", "\u062c\u0645\u0639")
AVG = ("average", "avg", "mean", "\u0645\u062a\u0648\u0633\u0637", "\u0645\u0639\u062f\u0644")
YEAR = ("year", "yearly", "annual", "annually", "annum", "\u0633\u0646\u0629", "\u0633\u0646\u0647", "\u0627\u0644\u0633\u0646\u0629",
        "\u0627\u0644\u0633\u0646\u0647", "\u0633\u0646\u0648\u064a", "\u0633\u0646\u0648\u064a\u0627", "\u0627\u0644\u0639\u0627\u0645", "\u0639\u0627\u0645")
MONTH = ("month", "monthly", "\u0634\u0647\u0631", "\u0627\u0644\u0634\u0647\u0631", "\u0634\u0647\u0631\u064a", "\u0634\u0647\u0631\u064a\u0627")
_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|\u066a|percent|\u0628\u0627\u0644\u0645\u064a\u0629|\u0628\u0627\u0644\u0645\u0627\u0626\u0629|"
                     r"\u0641\u064a \u0627\u0644\u0645\u064a\u0629|\u0641\u064a \u0627\u0644\u0645\u0627\u0626\u0629|\u0641\u0627\u0644\u0645\u064a\u0629)")


def _has(words, text):
    return re.search(_W + "(?:" + "|".join(re.escape(w) for w in words) + ")" + _E, text) is not None


def parse_amount(s):
    s = str(s).translate(_DIGITS).replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s?([kKmM])?", s)
    if not m:
        return None
    n = float(m.group(1))
    return n * {"k": 1_000, "m": 1_000_000}.get((m.group(2) or "").lower(), 1)


def fmt(x):
    x = round(x, 2)
    return str(int(x)) if x == int(x) else f"{x:.2f}".rstrip("0")


def compute(question, values):
    """question: the person's own text. values: the hidden numbers in it.
    Returns [(label, number)]; empty when no known operation is asked."""
    t = question.translate(_DIGITS).lower()
    out = []
    if len(values) == 1:
        v = values[0]
        if _has(YEAR, t) and _has(MONTH, t):
            out.append(("per year (12 months)", v * 12))
        if _has(HALF, t):
            out.append(("half", v / 2))
        if _has(DOUBLE, t):
            out.append(("double", v * 2))
        if _has(THIRD, t):
            out.append(("one third", v / 3))
        if _has(QUARTER, t):
            out.append(("one quarter", v / 4))
        for p in dict.fromkeys(_PCT_RE.findall(t)):
            p = float(p)
            pl = fmt(p)
            out.append((f"{pl}% of the value", v * p / 100))
            up, down = _has(UP, t), _has(DOWN, t)
            if up or not down:
                out.append((f"the value after an increase of {pl}%", v * (1 + p / 100)))
            if down or not up:
                out.append((f"the value after a decrease of {pl}%", v * (1 - p / 100)))
    elif len(values) >= 2:
        if _has(SUM, t):
            out.append(("sum", sum(values)))
        if _has(AVG, t):
            out.append(("average", sum(values) / len(values)))
    return out


def add_hint(question, safe_text, session_id, pipeline):
    """Returns (safe_text with the hint appended, {token: value}). Never raises."""
    try:
        vault = pipeline._vault(session_id)
        values = []
        for tok in dict.fromkeys(_TOKEN_RE.findall(safe_text)):
            raw = vault.reveal(tok)
            n = parse_amount(raw) if raw is not None else None
            if n is not None:
                values.append(n)
        if not values:
            return safe_text, {}
        results = compute(question, values)
        if not results:
            return safe_text, {}
        extra, parts = {}, []
        for label, num in results[:8]:
            value = fmt(num)
            tok = pipeline.tokenize(session_id, "CALC", value)
            extra[tok] = value
            parts.append(f"{label} = {tok}")
        hint = ("\n\n[GovShield: the calculation was already done locally on the hidden value. "
                + "; ".join(parts)
                + ". Give these placeholders as the answer exactly as written and do not compute them yourself.]")
        return safe_text + hint, extra
    except Exception:
        return safe_text, {}
