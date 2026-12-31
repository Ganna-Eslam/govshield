"""Policy engine: لكل نوع إجراء (KEEP / TOKEN / REDACT / BLOCK) + overrides من JSON.

قواعد ثابتة (مينفعش تتغير بالـoverrides):
- KEEP ممنوع للأسرار والكروت والـIBAN والهويات (NID/جواز/بطاقة ضريبية) سواء كنوع كامل أو كقيمة ثابتة.
- SECRET: BLOCK أو REDACT فقط (إزالة نهائية، مبتتخزنش ومبتتسترجعش).
- سجل القرارات مفيهوش قيم.
"""
from __future__ import annotations

import ipaddress
import json
import re
from urllib.parse import urlsplit
from dataclasses import dataclass
from enum import Enum
import os
from pathlib import Path

from canonical import canonical


class Action(str, Enum):
    KEEP = "KEEP"
    TOKEN = "TOKEN"
    REDACT = "REDACT"
    BLOCK = "BLOCK"


class PolicyError(ValueError):
    pass


DEFAULT_ACTIONS = {
    "SECRET": Action.BLOCK,
    "CARD": Action.REDACT,
    "CARD_CVV": Action.REDACT,
    "CARD_EXPIRY": Action.REDACT,
    "DOB": Action.TOKEN,
    "IBAN": Action.TOKEN,
    "NID": Action.TOKEN,
    "PASSPORT": Action.REDACT,
    "TAX_ID": Action.TOKEN,
    "COMMERCIAL_REG": Action.TOKEN,
    "PHONE": Action.TOKEN,
    "LANDLINE": Action.TOKEN,
    "CAR_PLATE": Action.TOKEN,
    "EMAIL": Action.TOKEN,
    "PERSON": Action.TOKEN,
    "URL": Action.KEEP,      # عام وبدون بيانات (شوف _keep_ok). غير كده TOKEN
    "IP": Action.KEEP,       # عام بس. الخاص/المحلي TOKEN
    "ADDRESS": Action.TOKEN,
    "MRN": Action.TOKEN,
    "HEALTH_INS": Action.TOKEN,
    "EMPLOYEE_ID": Action.TOKEN,
    "SOCIAL_INS": Action.TOKEN,
    "SALARY": Action.TOKEN,
    "AMOUNT": Action.TOKEN,
    "CASE_NO": Action.TOKEN,
    "LICENSE_NO": Action.TOKEN,
}
FALLBACK = Action.TOKEN            # نوع مش معروف = Fail-Closed
NEVER_KEEP = frozenset({"SECRET", "CARD", "CARD_CVV", "CARD_EXPIRY", "IBAN", "NID", "PASSPORT", "TAX_ID",
                        "SOCIAL_INS", "HEALTH_INS", "MRN", "LICENSE_NO"})
SECRET_ALLOWED = frozenset({Action.BLOCK, Action.REDACT})
_TYPE_RE = re.compile(r"^[A-Z][A-Z_]*$")
_TOP_KEYS = {"types", "allow_values", "hard_block"}
# private keys and cloud keys: the whole message is BLOCKED even when SECRET is REDACT
HARD_BLOCK_RE = re.compile(r"PRIVATE KEY|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")


def _public_ip(value: str) -> bool:
    try:
        return ipaddress.ip_address(value.strip().strip("[]")).is_global
    except ValueError:
        return False


def _plain_url(value: str) -> bool:
    """URL يتساب (KEEP) بس لو مفيهوش يوزر/باسورد ولا query ولا fragment ولا عنوان IP خاص."""
    v = value.strip()
    try:
        u = urlsplit(v if "://" in v else "http://" + v)
        host = u.hostname or ""
    except ValueError:
        return False
    if u.username or u.password or u.query or u.fragment or not host:
        return False
    try:
        ipaddress.ip_address(host)
        return _public_ip(host)
    except ValueError:
        return "." in host and host.lower() not in ("localhost",)


def _keep_ok(vtype: str, value) -> bool:
    if vtype == "IP":
        return bool(value) and _public_ip(value)
    if vtype == "URL":
        return bool(value) and _plain_url(value)
    return True


def _to_action(x, where: str) -> Action:
    try:
        return Action(str(x).upper())
    except ValueError:
        raise PolicyError(f"{where}: unknown action {x!r}") from None


@dataclass(frozen=True)
class Decision:
    type: str
    start: int
    end: int
    action: str
    rule: str
    confidence: float


class DecisionLog:
    """سجل قرارات: النوع والمكان والإجراء والقاعدة. مفيهوش قيم أبداً."""

    def __init__(self):
        self.entries: list[Decision] = []

    def add(self, d: Decision):
        self.entries.append(d)

    def to_dicts(self):
        return [vars(e).copy() for e in self.entries]


class Policy:
    def __init__(self, types: dict | None = None, allow_values: dict | None = None,
                 hard_block: bool = False):
        self._hard_block = bool(hard_block)
        self._actions: dict[str, Action] = dict(DEFAULT_ACTIONS)
        self._allow: dict[str, set[str]] = {}

        for t, a in (types or {}).items():
            if not _TYPE_RE.match(t):
                raise PolicyError(f"bad type name {t!r}")
            act = _to_action(a, f"types.{t}")
            self._check(t, act)
            self._actions[t] = act

        for t, vals in (allow_values or {}).items():
            if not _TYPE_RE.match(t):
                raise PolicyError(f"bad type name {t!r}")
            if t in NEVER_KEEP:
                raise PolicyError(f"KEEP of fixed values is not allowed for {t}")
            if not isinstance(vals, list) or not all(isinstance(v, str) for v in vals):
                raise PolicyError(f"allow_values.{t} must be a list of strings")
            self._allow[t] = {canonical(t, v) for v in vals}

    @staticmethod
    def _check(t: str, act: Action):
        if act is Action.KEEP and t in NEVER_KEEP:
            raise PolicyError(f"KEEP is not allowed for {t}")
        if t == "SECRET" and act not in SECRET_ALLOWED:
            raise PolicyError("SECRET must be BLOCK or REDACT")

    @classmethod
    def from_json(cls, src) -> "Policy":
        if isinstance(src, (str, Path)):
            data = json.loads(Path(src).read_text(encoding="utf-8"))
        elif isinstance(src, dict):
            data = src
        else:
            raise PolicyError("policy source must be a path or dict")
        if not isinstance(data, dict):
            raise PolicyError("policy must be a JSON object")
        extra = set(data) - _TOP_KEYS
        if extra:
            raise PolicyError(f"unknown keys: {sorted(extra)}")
        return cls(data.get("types"), data.get("allow_values"), bool(data.get("hard_block", False)))

    def action_for(self, vtype: str, value: str):
        if self._hard_block and vtype == "SECRET" and value and HARD_BLOCK_RE.search(value):
            return Action.BLOCK, "hard_block"
        if value is not None and canonical(vtype, value) in self._allow.get(vtype, ()):
            return Action.KEEP, "allow_value"
        if vtype in self._actions:
            if (self._actions[vtype] is Action.KEEP and vtype in ("IP", "URL")
                    and self._actions[vtype] == DEFAULT_ACTIONS.get(vtype) and not _keep_ok(vtype, value)):
                return Action.TOKEN, "not_public"
            src = "default" if self._actions[vtype] == DEFAULT_ACTIONS.get(vtype) else "override"
            return self._actions[vtype], src
        return FALLBACK, "fallback"

    def decide(self, detections, log: DecisionLog | None = None):
        out = []
        for d in detections:
            act, rule = self.action_for(d.type, d.value)
            if log is not None:
                log.add(Decision(d.type, d.start, d.end, act.value, rule, round(d.confidence, 3)))
            out.append((d, act))
        return out


_DEFAULT = None


def default_policy() -> "Policy":
    """GOVSHIELD_POLICY=path/to/policy.json لو عايزة overrides. نفس الـPolicy للنص والملفات."""
    global _DEFAULT
    if _DEFAULT is None:
        path = os.environ.get("GOVSHIELD_POLICY")
        _DEFAULT = Policy.from_json(path) if path else Policy()
    return _DEFAULT
