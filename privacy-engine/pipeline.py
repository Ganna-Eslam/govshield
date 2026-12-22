import os
import sys
import threading
import uuid

_base = os.path.dirname(os.path.abspath(__file__))
for sub in ("detection", "masking", "validation", "vault", "policy"):
    sys.path.insert(0, os.path.join(_base, sub))

from detect import detect, rules_only
from merge import merge_detections
from validate import validate
from session_vault import Vault, TOKEN_RE
from policy_engine import Policy, default_policy as get_policy
from apply_policy import apply_policy

_SESSIONS: dict[str, Vault] = {}
_LOCK = threading.Lock()


def new_session(ttl_seconds: float = 900.0) -> str:
    sid = uuid.uuid4().hex
    with _LOCK:
        _SESSIONS[sid] = Vault(ttl_seconds=ttl_seconds)
    return sid


def close_session(session_id: str) -> None:
    with _LOCK:
        v = _SESSIONS.pop(session_id, None)
    if v:
        v.close()


def session_alive(session_id) -> bool:
    with _LOCK:
        v = _SESSIONS.get(session_id)
    return bool(v) and not v.closed


def session_size(session_id) -> int:
    with _LOCK:
        v = _SESSIONS.get(session_id)
    return len(v) if v else 0


def _vault(session_id):
    with _LOCK:
        v = _SESSIONS.get(session_id)
    if v is None or v.closed:
        raise KeyError("unknown or closed session")
    return v


def tokenize(session_id, vtype: str, value: str) -> str:
    """The session's own token for a value: the same value gets the same token in typed
    text and in every file of the session, so a question about a name finds it in the file."""
    return _vault(session_id).tokenize(vtype, value)


def restore_text(text: str, session_id: str) -> str:
    """بترجّع التوكنز لقيمها. الأسرار مستحيل ترجع (مبتتخزنش)."""
    return _vault(session_id).restore(text)


def restore_report(text: str, session_id: str):
    """(النص المسترجع, توكنز اتسترجعت, توكنز مش معروفة) للـGUI."""
    v = _vault(session_id)
    found = TOKEN_RE.findall(text)
    known = sorted({t for t in found if v.reveal(t) is not None})
    unknown = sorted({t for t in found if t not in known})
    return v.restore(text), known, unknown


MAX_CLEANUP_PASSES = 3
NO_SUBSTRING_CHECK = frozenset({"CARD_CVV", "CARD_EXPIRY"})  # short: would false-match elsewhere
# weak NER hits that are not people (e.g. the start of the word WhatsApp written with a leading waw)
KNOWN_FALSE_POSITIVES = frozenset({"\u0648\u0648\u0627", "\u0648\u0627", "\u0648\u0627\u062a\u0633", "\u0648\u0627\u062a\u0633\u0627\u0628", "\u0648\u0648\u0627\u062a\u0633\u0627\u0628"})


def _cover(text, value, marker):
    """Replace value by marker, but never inside an existing token."""
    out, last = [], 0
    for m in TOKEN_RE.finditer(text):
        out.append(text[last:m.start()].replace(value, marker))
        out.append(m.group(0))
        last = m.end()
    out.append(text[last:].replace(value, marker))
    return "".join(out)


def protect_verbose(text, session_id=None, policy=None, extra_detectors=(), adjust=None):
    """نفس protect بس بترجّع الخطوات والـdetections (فيها قيم: للعرض المحلي فقط، متتبعتش بره)."""
    steps, dets, created = [], [], None

    def blocked(reason, **kw):
        if created:
            close_session(created)
        return {"status": "blocked", "reason": reason, "steps": steps, "dets": dets, **kw}

    try:
        policy = policy or get_policy()
        if session_id is None:
            created = session_id = new_session()
        with _LOCK:
            vault = _SESSIONS.get(session_id)
        if vault is None or vault.closed:
            steps.append(("Error", False, "unknown or expired session"))
            return blocked("unknown or expired session")

        dets = list(detect(text))
        for extra in extra_detectors:
            dets += list(extra(text))
        if adjust:
            dets = adjust(dets, text)
        dets = merge_detections(dets, text)
        steps.append(("1. Detect", True, f"{len(dets)} sensitive item(s) found"))

        res = apply_policy(text, dets, policy, vault)
        if res.status == "blocked":
            steps.append(("2. Policy check", False, f"{res.reason} -> blocked (nothing stored)"))
            return blocked(res.reason, decisions=res.log.to_dicts())
        steps.append(("2. Policy check", True, "Policy applied (secrets are never stored)"))
        steps.append(("3. Mask", True, f"{len(res.mapping)} unique token(s) in this session"))

        vmap = dict(res.mapping)
        for i, (t, v) in enumerate(res.removed):      # القيم اللي اتشالت نهائياً: لازم متفضلش في الناتج
            if t in NO_SUBSTRING_CHECK:
                continue
            vmap[f"[[{t}_{i:08X}]]"] = v
        ok, reason = validate(res.check_text, vmap)
        safe, chk, covered = res.safe_text, res.check_text, 0
        for _ in range(MAX_CLEANUP_PASSES):
            if ok or reason != "sensitive pattern still present":
                break
            with rules_only():
                left = [d for d in detect(chk) if d.value.strip() not in KNOWN_FALSE_POSITIVES]
            if not left:                      # every leftover is a known false positive
                ok, reason = True, "ok"
                break
            before = safe
            for d in sorted(left, key=lambda x: len(x.value), reverse=True):
                marker = f"[[REDACTED_{d.type}]]"
                safe = _cover(safe, d.value, marker)
                chk = _cover(chk, d.value, marker)
                covered += 1
            if safe == before:                # nothing changed: cannot clean it, keep blocking
                break
            ok, reason = validate(chk, vmap)
        if not ok:
            steps.append(("4. Validate", False, reason))
            return blocked(reason)                       # Fail-closed
        note = f" ({covered} leftover item(s) covered)" if covered else ""
        steps.append(("4. Validate", True, "Nothing sensitive left in the output" + note))
        return {"status": "protected", "safe_text": safe, "count": res.count + covered,
                "session_id": session_id, "decisions": res.log.to_dicts(),
                "mapping": res.mapping, "steps": steps, "dets": dets}
    except Exception as e:
        steps.append(("Error", False, type(e).__name__))
        return blocked(f"error: {type(e).__name__}")     # Fail-closed، من غير نص الاستثناء


def protect(text, session_id=None, policy=None, return_mapping=False):
    r = protect_verbose(text, session_id, policy)
    if r["status"] != "protected":
        out = {"status": "blocked", "reason": r["reason"]}
        if "decisions" in r:
            out["decisions"] = r["decisions"]
        return out
    out = {k: r[k] for k in ("status", "safe_text", "count", "session_id", "decisions")}
    if return_mapping:           # للتوافق مع كود قديم بس. الأفضل متستخدميهاش.
        out["mapping"] = r["mapping"]
    return out
