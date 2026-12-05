import os
import secrets
import sys
import threading
import time

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "privacy-engine"))
import pipeline  # noqa: E402

# Token للتحقق بين الـExtension والـService
TOKEN = os.environ.get("GOVSHIELD_TOKEN") or secrets.token_urlsafe(24)
if not os.environ.get("GOVSHIELD_TOKEN"):
    print("GOVSHIELD token:", TOKEN)

# مدة الجلسة الخاملة (ثواني) وأقصى عدد جلسات متزامنة. بعدها الجلسة بتتقفل وبتتمسح من الذاكرة.
SESSION_TTL = float(os.environ.get("GOVSHIELD_SESSION_TTL", "900"))
MAX_SESSIONS = int(os.environ.get("GOVSHIELD_MAX_SESSIONS", "200"))

_clock = time.monotonic
_LOCK = threading.Lock()
# client session_id -> {"pid": جلسة الـVault (AES-GCM في الذاكرة)، "last": آخر استخدام}
# الـmapping نفسه جوه الـVault مشفّر، ومبيرجعش للـExtension أبدًا.
SESSIONS: dict[str, dict] = {}

app = FastAPI(title="GOVSHIELD Local Service")


class ProtectRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    text: str = Field(max_length=20000)


class RestoreRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    text: str = Field(max_length=50000)


def check_token(token: str | None):
    if not token or not secrets.compare_digest(token, TOKEN):
        raise HTTPException(status_code=401, detail="unauthorized")


def _close(client_id: str):
    entry = SESSIONS.pop(client_id, None)
    if entry:
        pipeline.close_session(entry["pid"])


def _gc(now: float):
    """بيقفل الجلسات الخاملة. بيتنادى جوه الـlock."""
    for cid in [c for c, e in SESSIONS.items() if now - e["last"] > SESSION_TTL]:
        _close(cid)


def _acquire(client_id: str):
    """(pid, created). بيرجّع جلسة الـVault بتاعة العميل، أو بيعمل واحدة جديدة."""
    with _LOCK:
        now = _clock()
        _gc(now)
        entry = SESSIONS.get(client_id)
        if entry and pipeline.session_alive(entry["pid"]):
            entry["last"] = now
            return entry["pid"], False
        _close(client_id)
        while len(SESSIONS) >= MAX_SESSIONS:                 # الأقدم استخدامًا يتشال
            _close(min(SESSIONS, key=lambda c: SESSIONS[c]["last"]))
        pid = pipeline.new_session(ttl_seconds=SESSION_TTL)
        SESSIONS[client_id] = {"pid": pid, "last": now}
        return pid, True


@app.get("/api/v1/health")
def health():
    return {"status": "ok"}


@app.post("/api/v1/protect/text")
def protect_text(req: ProtectRequest, x_govshield_token: str | None = Header(default=None)):
    check_token(x_govshield_token)
    pid, created = _acquire(req.session_id)
    result = pipeline.protect(req.text, session_id=pid)
    if result["status"] != "protected":
        if created:                                          # مفيش حاجة اتخزنت: منسيبش جلسة فاضية
            with _LOCK:
                _close(req.session_id)
        return {"status": "blocked", "outbound_allowed": False, "reason": result["reason"]}
    return {
        "status": "protected",
        "safe_text": result["safe_text"],
        "detections_count": result["count"],
        "outbound_allowed": True,
    }


@app.post("/api/v1/restore/response")
def restore_response(req: RestoreRequest, x_govshield_token: str | None = Header(default=None)):
    check_token(x_govshield_token)
    with _LOCK:
        _gc(_clock())
        entry = SESSIONS.get(req.session_id)
        if entry:
            entry["last"] = _clock()
    if not entry:
        return {"text": req.text, "restored": False}        # جلسة مجهولة أو منتهية: النص زي ما هو
    try:
        return {"text": pipeline.restore_text(req.text, entry["pid"]), "restored": True}
    except KeyError:
        with _LOCK:
            _close(req.session_id)
        return {"text": req.text, "restored": False}


@app.delete("/api/v1/session/{session_id}")
def end_session(session_id: str, x_govshield_token: str | None = Header(default=None)):
    check_token(x_govshield_token)
    with _LOCK:
        _close(session_id)
    return {"status": "closed"}
