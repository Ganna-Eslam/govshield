"""The user's question may contain sensitive values. It reaches an external LLM only through here.

detect() is Person 1's function: detect(text) -> [Detection(type, start, end, ...)]. Anything it
finds becomes a placeholder like [PHONE_1]; the originals stay in `replacements`, on this machine.
Closed-fail: if detect() breaks, or still finds something in the masked text, the question is blocked.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


class QuestionBlocked(Exception):
    """The question must not be sent out. `code` says why; there is never any text in the message."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass
class GatedQuestion:
    text: str                                                   # safe to send to an external LLM
    replacements: dict[str, str] = field(default_factory=dict, repr=False)   # placeholder -> original (local only)


def _field(d, name):
    return d[name] if isinstance(d, dict) else getattr(d, name)


def gate_question(question: str, detect, *, max_len: int = 1000) -> GatedQuestion:
    if not isinstance(question, str) or not question.strip():
        raise QuestionBlocked("EMPTY_QUESTION")
    if len(question) > max_len:
        raise QuestionBlocked("QUESTION_TOO_LONG")
    try:
        found = list(detect(question))
    except Exception:
        raise QuestionBlocked("DETECT_FAILED") from None

    # القاعدة الموحدة للأسرار: السر مبيتخزنش ومبيترجعش. السؤال اللي فيه سر بيتمنع كله (مفيش placeholder ليه).
    if any(str(_field(d, "type")).upper() == "SECRET" for d in found):
        raise QuestionBlocked("SECRET_IN_QUESTION")

    spans = sorted(((int(_field(d, "start")), int(_field(d, "end")), str(_field(d, "type"))) for d in found),
                   key=lambda x: (x[0], -(x[1] - x[0])))
    merged: list[tuple[int, int, str]] = []
    for s, e, t in spans:
        if not (0 <= s < e <= len(question)):
            raise QuestionBlocked("BAD_DETECTION")
        if merged and s < merged[-1][1]:                 # overlap: keep the first (longest at that start)
            if e > merged[-1][1]:
                merged[-1] = (merged[-1][0], e, merged[-1][2])
            continue
        merged.append((s, e, t))

    out, last, counters, seen, repl = [], 0, {}, {}, {}
    for s, e, t in merged:
        original = question[s:e]
        key = (re.sub(r"[^A-Z0-9]+", "_", t.upper()).strip("_") or "VALUE", original)
        if key not in seen:
            counters[key[0]] = counters.get(key[0], 0) + 1
            seen[key] = f"[{key[0]}_{counters[key[0]]}]"
            repl[seen[key]] = original
        out += [question[last:s], seen[key]]
        last = e
    out.append(question[last:])
    masked = "".join(out)

    try:                                                  # second look at what we are about to send
        left = [d for d in detect(masked)]
    except Exception:
        raise QuestionBlocked("DETECT_FAILED") from None
    if left:
        raise QuestionBlocked("RESIDUAL_SENSITIVE")
    return GatedQuestion(masked, repl)
