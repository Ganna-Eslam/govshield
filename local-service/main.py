import base64
import os
import secrets
import sys

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.join(BASE, "privacy-engine")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from pipeline import protect, restore  # noqa: E402

# ملفات مرفوعة: نفس المحرك، ومفاتيح التوجيه في file_protect.py
from file_protect import Blocked, protect_file_bytes  # noqa: E402

# Token للتحقق بين الـExtension والـService
TOKEN = os.environ.get("GOVSHIELD_TOKEN") or secrets.token_urlsafe(24)
if not os.environ.get("GOVSHIELD_TOKEN"):
    print("GOVSHIELD token:", TOKEN)

# الـMapping بيتخزن في الذاكرة بس ومبيرجعش للـExtension أبدًا
SESSIONS: dict[str, dict] = {}

# Who may read this service from a web page. The Chrome extension calls it from
# its service worker, which needs no CORS at all; this is only for a call made
# from the page's own context.
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get(
    "GOVSHIELD_ALLOWED_ORIGINS", "https://chatgpt.com").split(",") if o.strip()]

app = FastAPI(title="GOVSHIELD Local Service")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["content-type", "x-govshield-token"],
    max_age=600,
)


class ProtectRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    text: str = Field(default="", max_length=20000)
    # Batch form: every text part of one chat request in a single call, sharing
    # one mapping, so a token is never handed out twice with two meanings.
    texts: list[str] | None = Field(default=None, max_length=64)
    # The caller needs the map to put the original values back into the streamed
    # reply. Off by default: the map holds the original values.
    include_mapping: bool = False


class RestoreRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    text: str = Field(max_length=50000)


class BlockedText(Exception):
    def __init__(self, reason: str):
        self.reason = reason


def check_token(token: str | None):
    if not token or not secrets.compare_digest(token, TOKEN):
        raise HTTPException(status_code=401, detail="unauthorized")


def _protect_all(texts: list[str]) -> tuple[list[str], dict[str, str], int]:
    """Mask every text with one shared mapping, or raise BlockedText (fail-closed)."""
    for _ in range(4):
        safe_texts: list[str] = []
        mapping: dict[str, str] = {}
        issued = 0
        count = 0
        for t in texts:
            result = protect(t)
            if result["status"] != "protected":
                raise BlockedText(result["reason"])
            safe_texts.append(result["safe_text"])
            mapping.update(result["mapping"])
            issued += len(result["mapping"])
            count += result["count"]
        # A short token is random, so two texts can rarely draw the same one.
        # Retry instead of returning a map where a token means two values.
        if len(mapping) == issued:
            return safe_texts, mapping, count
    raise HTTPException(status_code=500, detail="token collision, retry the request")


@app.get("/api/v1/health")
def health():
    return {"status": "ok"}


@app.post("/api/v1/protect/text")
def protect_text(req: ProtectRequest, x_govshield_token: str | None = Header(default=None)):
    check_token(x_govshield_token)
    texts = req.texts if req.texts is not None else [req.text]
    if not texts:
        raise HTTPException(status_code=400, detail="text or texts is required")
    try:
        safe_texts, mapping, count = _protect_all(texts)
    except BlockedText as exc:
        return {"status": "blocked", "outbound_allowed": False, "reason": exc.reason}

    SESSIONS.setdefault(req.session_id, {}).update(mapping)
    payload = {
        "status": "protected",
        "safe_text": safe_texts[0],
        "detections_count": count,
        "outbound_allowed": True,
    }
    if req.texts is not None:
        payload["safe_texts"] = safe_texts
    if req.include_mapping:
        payload["mapping"] = mapping
    return payload


@app.post("/api/v1/protect/file")
async def protect_file(
    file: UploadFile = File(...),
    session_id: str = Form(..., min_length=1, max_length=64),
    mode: str = Form("token"),
    x_govshield_token: str | None = Header(default=None),
):
    """Mask the bytes of one uploaded file.

    The extension calls this before it lets the upload leave the browser. The
    answer carries the masked bytes (base64), the token map, and the mime type
    to send them as, or a refusal the caller must honour: on "blocked" nothing
    may be sent.
    """
    check_token(x_govshield_token)
    raw = await file.read()
    try:
        result = protect_file_bytes(raw, file.content_type or "", mode, file.filename or "")
    except Blocked as exc:
        return {"status": "blocked", "outbound_allowed": False, "reason": exc.reason}

    SESSIONS.setdefault(session_id, {}).update(result["mapping"])
    return {
        "status": "protected",
        "outbound_allowed": True,
        "kind": result["kind"],
        "mime_type": result["mime_type"],
        "size_in": len(raw),
        "size_out": len(result["bytes"]),
        "detections_count": result["count"],
        "bytes_b64": base64.b64encode(result["bytes"]).decode("ascii"),
        "mapping": result["mapping"],
        "notes": result["notes"],
    }


@app.post("/api/v1/restore/response")
def restore_response(req: RestoreRequest, x_govshield_token: str | None = Header(default=None)):
    check_token(x_govshield_token)
    mapping = SESSIONS.get(req.session_id, {})
    return {"text": restore(req.text, mapping)}
