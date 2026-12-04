import os
import sys
import threading
import uuid

_base = os.path.dirname(os.path.abspath(__file__))
for sub in ("detection", "masking", "validation", "vault", "policy"):
    sys.path.insert(0, os.path.join(_base, sub))

from detect import detect
from validate import validate
from session_vault import Vault
from policy_engine import Policy
from apply_policy import apply_policy

_SESSIONS: dict[str, Vault] = {}
_LOCK = threading.Lock()
_POLICY = None


def get_policy() -> Policy:
    """GOVSHIELD_POLICY=path/to/policy.json لو عايزة overrides."""
    global _POLICY
    if _POLICY is None:
        path = os.environ.get("GOVSHIELD_POLICY")
        _POLICY = Policy.from_json(path) if path else Policy()
    return _POLICY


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


def restore_text(text: str, session_id: str) -> str:
    """بترجّع التوكنز لقيمها. الأسرار مستحيل ترجع (مبتتخزنش)."""
    with _LOCK:
        v = _SESSIONS.get(session_id)
    if v is None or v.closed:
        raise KeyError("unknown or closed session")
    return v.restore(text)


def protect(text, session_id=None, policy=None, return_mapping=False):
    created = None
    try:
        policy = policy or get_policy()
        if session_id is None:
            created = session_id = new_session()
        with _LOCK:
            vault = _SESSIONS.get(session_id)
        if vault is None or vault.closed:
            return {"status": "blocked", "reason": "unknown or expired session"}

        dets = detect(text)
        res = apply_policy(text, dets, policy, vault)
        if res.status == "blocked":
            if created:
                close_session(created)
            return {"status": "blocked", "reason": res.reason, "decisions": res.log.to_dicts()}

        ok, reason = validate(res.safe_text, res.mapping)
        if not ok:
            if created:
                close_session(created)
            return {"status": "blocked", "reason": reason}  # Fail-closed

        out = {"status": "protected", "safe_text": res.safe_text, "count": res.count,
               "session_id": session_id, "decisions": res.log.to_dicts()}
        if return_mapping:           # للتوافق مع كود قديم بس. الأفضل متستخدميهاش.
            out["mapping"] = res.mapping
        return out
    except Exception as e:
        if created:
            close_session(created)
        return {"status": "blocked", "reason": f"error: {type(e).__name__}"}  # Fail-closed