"""بتطبّق قرارات الـPolicy على النص وبتستخدم الـVault للتوكنز."""
from __future__ import annotations

from dataclasses import dataclass, field

from policy_engine import Action, DecisionLog, Policy


@dataclass
class Outcome:
    status: str                      # "protected" | "blocked"
    safe_text: str = ""
    reason: str = ""
    log: DecisionLog = field(default_factory=DecisionLog)
    mapping: dict = field(default_factory=dict)   # token -> original (مؤقت للـvalidate، مش بيتخزن)
    check_text: str = ""                          # نسخة للـvalidate: التوكنز محايدة والقيم KEEP متشالة
    removed: list = field(default_factory=list)   # [(type, original)] اتشالت نهائياً (REDACT): لفحص التسريب بس
    count: int = 0


def _redact_marker(vtype: str) -> str:
    return "[[SECRET_REMOVED]]" if vtype == "SECRET" else f"[[REDACTED_{vtype}]]"


def apply_policy(text: str, detections, policy: Policy, vault) -> Outcome:
    log = DecisionLog()
    decisions = policy.decide(detections, log)

    # أي BLOCK = نوقف قبل ما نخزن أي حاجة في الـVault
    for i, (d, act) in enumerate(decisions):
        if act is Action.BLOCK:
            if log.entries[i].rule == "hard_block":
                reason = "private key or cloud key detected"
            else:
                reason = "secret detected" if d.type == "SECRET" else f"{d.type} blocked by policy"
            return Outcome("blocked", reason=reason, log=log)

    out = chk = text
    mapping: dict[str, str] = {}
    removed: list = []
    prev_start = len(text) + 1
    for d, act in sorted(decisions, key=lambda x: x[0].start, reverse=True):
        if d.end > prev_start:
            raise RuntimeError("overlapping detections reached apply_policy")
        prev_start = d.start
        if act is Action.KEEP:
            chk = chk[:d.start] + "[[KEPT]]" + chk[d.end:]
            continue
        if act is Action.REDACT:
            repl = _redact_marker(d.type)
            removed.append((d.type, d.value))
        else:  # TOKEN
            repl = vault.tokenize(d.type, d.value)
            mapping[repl] = d.value
        out = out[:d.start] + repl + out[d.end:]
        # للـvalidate: التوكن بيتبدل بعلامة محايدة، عشان فحصه ميتلخبطش بشكل التوكن (underscore / 12 hex)
        chk = chk[:d.start] + ("[[T]]" if act is Action.TOKEN else repl) + chk[d.end:]

    return Outcome("protected", safe_text=out, log=log, mapping=mapping, count=len(decisions),
                   check_text=chk, removed=removed)
