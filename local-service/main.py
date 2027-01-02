import base64
import os
import secrets
import sys
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.join(BASE, "privacy-engine")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
# Real NER model is ON by default for the service (GLiNER, picked by eval/ner_bakeoff).
# Offline + pinned; if the model or the gliner package is missing the request is BLOCKED (fail closed).
# To turn it off on purpose: set GOVSHIELD_GLINER_MODEL=none before starting the service.
os.environ.setdefault("GOVSHIELD_GLINER_MODEL", "GannaEslam38/govshield-gliner-pii")
import pipeline  # noqa: E402
# Uploaded files: same engines, routing lives in file_protect.py
from file_protect import Blocked, protect_file_bytes  # noqa: E402
import local_calc  # noqa: E402  (hidden-number arithmetic, done locally)
import chat_code  # noqa: E402  (code a chat site wrote, run on the real table here)

# Extension policy: a plain secret (password, token) is REMOVED and the message continues;
# private keys and cloud keys BLOCK the whole message. GOVSHIELD_POLICY (if set) overrides.
SERVICE_POLICY = (pipeline.get_policy() if os.environ.get("GOVSHIELD_POLICY") else
                  pipeline.Policy.from_json({"types": {"SECRET": "REDACT"}, "hard_block": True}))
import file_protect  # noqa: E402
file_protect.set_policy(SERVICE_POLICY)  # uploads follow the same policy as typed text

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

# Who may read this service from a web page. The Chrome extension calls it from
# its service worker, which needs no CORS at all; this is only for a call made
# from the page's own context.
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get(
    "GOVSHIELD_ALLOWED_ORIGINS", "https://chatgpt.com").split(",") if o.strip()]

def _warm_up():
    """Load the detection models at startup, so the first real request is not slow.
    A request slower than the extension timeout is blocked (fail-closed)."""
    try:
        r = pipeline.protect("warm up: Ahmed Hassan, 01012345678 \u0623\u062d\u0645\u062f \u062d\u0633\u0646",
                             policy=SERVICE_POLICY)
        if r.get("session_id"):
            pipeline.close_session(r["session_id"])
        print("GOVSHIELD models ready")
    except Exception as exc:  # the service still starts; requests fail closed
        print("GOVSHIELD warm-up failed:", type(exc).__name__)


@asynccontextmanager
async def lifespan(_app):
    _warm_up()
    yield


app = FastAPI(title="GOVSHIELD Local Service", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["content-type", "x-govshield-token"],
    max_age=600,
)


class ProtectRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    text: str = Field(default="", max_length=20000)
    # Batch form: every text part of one chat request in a single call, sharing
    # one session (so one value gets one token across all the parts).
    texts: list[str] | None = Field(default=None, max_length=64)
    # The caller needs the map to put the original values back into the streamed
    # reply. Off by default: the map holds the original values.
    include_mapping: bool = False


class RunCodeRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    code: str = Field(min_length=1, max_length=40000)


class RestoreRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    text: str = Field(max_length=50000)


# Pairing: the extension asks for the token itself, so nobody has to copy it. The browser sets the
# Origin header of an extension and a web page cannot forge it, so only the listed extension IDs get
# the token. Both of our own IDs are always accepted: the unpacked/dev build and the Chrome Web Store build.
# GOVSHIELD_EXTENSION_IDS (comma separated) can add more.
DEV_EXTENSION_ID = "aiciifikkfcecnipcpccckgbgffijjip"
STORE_EXTENSION_ID = "kfiifdhegcnglhemjllgbbainijlamjk"
EXTENSION_IDS = {DEV_EXTENSION_ID, STORE_EXTENSION_ID} | {
    i.strip() for i in os.environ.get("GOVSHIELD_EXTENSION_IDS", "").split(",") if i.strip()}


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


@app.post("/api/v1/pair")
def pair(request: Request):
    """Give the token to our own Chrome extension. A web page, another extension or a request with a
    different Host (DNS rebinding) is refused."""
    origin = request.headers.get("origin", "")
    host = request.headers.get("host", "").rsplit(":", 1)[0].lower()
    if host not in ("127.0.0.1", "localhost") or origin not in {"chrome-extension://" + i for i in EXTENSION_IDS}:
        raise HTTPException(status_code=403, detail="forbidden")
    return {"token": TOKEN}


@app.get("/api/v1/health")
def health():
    return {"status": "ok"}


@app.post("/api/v1/protect/text")
def protect_text(req: ProtectRequest, x_govshield_token: str | None = Header(default=None)):
    check_token(x_govshield_token)
    texts = req.texts if req.texts is not None else [req.text]
    if not texts:
        raise HTTPException(status_code=400, detail="text or texts is required")

    pid, created = _acquire(req.session_id)
    safe_texts: list[str] = []
    mapping: dict[str, str] = {}
    count = 0
    for t in texts:
        result = pipeline.protect(t, session_id=pid, policy=SERVICE_POLICY,
                                 return_mapping=req.include_mapping)
        if result["status"] != "protected":                  # Fail-closed: لو جزء واحد اتمنع، كله يتمنع
            if created:                                      # مفيش حاجة اتبعتت: منسيبش جلسة فاضية
                with _LOCK:
                    _close(req.session_id)
            return {"status": "blocked", "outbound_allowed": False, "reason": result["reason"]}
        safe_text, calc_map = local_calc.add_hint(t, result["safe_text"], pid, pipeline)
        safe_texts.append(safe_text)
        count += result["count"]
        if req.include_mapping:
            mapping.update(result["mapping"])
            mapping.update(calc_map)

    with _LOCK:                                              # a table was attached in this session: tell the site
        entry = SESSIONS.get(req.session_id)                 # how to answer a calculation (one code block)
        tables = list(entry.get("tables", [])) if entry else []
    print("[chat-code] text: %d table(s) in this session%s" % (len(tables), ", hint added" if tables else ", no hint"), flush=True)
    if tables:
        for i in range(len(safe_texts)):                     # first thing the model reads, before it picks a tool
            if safe_texts[i].strip():
                safe_texts[i] = chat_code.hint_for(tables) + "\n\n" + safe_texts[i]
                break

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
    site: str = Form("", max_length=80),
    x_govshield_token: str | None = Header(default=None),
):
    """Mask the bytes of one uploaded file.

    The extension calls this before it lets the upload leave the browser. The
    answer carries the masked bytes (base64), the token map and the mime type to
    send them as, or a refusal the caller must honour: on "blocked" nothing may
    be sent. The map of a file is kept in memory with the session (same TTL) so
    the restore endpoint can put the values back; it dies with the session.
    """
    check_token(x_govshield_token)
    raw = await file.read()
    pid, created = _acquire(session_id)     # the session's vault gives the file the same tokens as typed text

    def _drop_empty():
        if created:                          # nothing was sent: do not leave an empty session
            with _LOCK:
                _close(session_id)

    try:
        # in a worker thread: masking a file takes seconds, and on the event loop it would
        # hold every other request (a typed message right after an upload) until it finished
        result = await run_in_threadpool(
            protect_file_bytes, raw, file.content_type or "", mode, file.filename or "",
            tokenize=lambda kind, value: pipeline.tokenize(pid, kind, value), session_id=pid)
    except Blocked as exc:
        _drop_empty()
        return {"status": "blocked", "outbound_allowed": False, "reason": exc.reason}
    except Exception as exc:                 # Fail-closed; only the type, never the text
        _drop_empty()
        return {"status": "blocked", "outbound_allowed": False,
                "reason": "error: %s" % type(exc).__name__}

    real_table = None
    if result["kind"] in ("csv", "xlsx", "text"):            # keep the REAL table in memory for code runs
        want = {"csv": ".csv", "xlsx": ".xlsx", "text": ".txt"}[result["kind"]]
        fname = file.filename or ""
        if not fname.lower().endswith(want) and not (want == ".txt" and fname.lower().endswith(".csv")):
            print("[chat-code] file name ext %r does not match kind %s; using table%s" % (os.path.splitext(fname)[1][:8], result["kind"], want), flush=True)
            fname = "table" + want                 # the site may send a name without the real extension
        real_tables = await run_in_threadpool(chat_code.load_tables, fname, raw)
        real_table = real_tables[0] if real_tables else None
    with _LOCK:
        entry = SESSIONS.get(session_id)
        if entry is not None:
            entry.setdefault("files", {}).update(result["mapping"])
            if real_table is not None:
                chat_code.remember_many(entry, real_tables, file.filename or "")
    print("[chat-code] file kind=%s table_loaded=%s sheets=%d" % (result["kind"], real_table is not None, len(real_tables) if real_table is not None else 0), flush=True)
    out_bytes, out_mime, out_name = result["bytes"], result["mime_type"], ""
    if real_table is not None and site.strip().lower() == "gemini.google.com":
        # Gemini runs its own code tool on any attached table and ignores instructions, so it gets only a small
        # text card (column names and types, no values); the code it writes is run here on the real table.
        out_bytes = chat_code.schema_card(real_tables).encode("utf-8")
        out_mime, out_name = "text/plain", "table_schema.txt"
    return {
        "status": "protected",
        "outbound_allowed": True,
        "kind": result["kind"],
        "mime_type": out_mime,
        "size_in": len(raw),
        "size_out": len(out_bytes),
        "file_name": out_name,
        "detections_count": result["count"],
        "bytes_b64": base64.b64encode(out_bytes).decode("ascii"),
        "mapping": result["mapping"],
        "notes": result["notes"],
    }


@app.post("/api/v1/chat/run-code")
async def chat_run_code(req: RunCodeRequest, x_govshield_token: str | None = Header(default=None)):
    """Run the code a chat site wrote on the real table of this session (kept in memory only).
    The code is checked and runs in the same locked-down child process as the table agent."""
    check_token(x_govshield_token)
    with _LOCK:
        entry = SESSIONS.get(req.session_id)
        tables = list(entry.get("tables", [])) if entry else []
        pid = entry["pid"] if entry else None
        if entry:
            entry["last"] = _clock()
    if not tables:
        return {"ok": False, "code": "NO_TABLE", "line": 0}
    code = chat_code.restore_tokens(req.code, lambda tok: pipeline._vault(pid).reveal(tok))
    res = await run_in_threadpool(chat_code.run, code, tables)
    new_df = res.pop("_new_df", None)
    if new_df is not None:                                   # the code changed the table: keep it for the next request
        with _LOCK:
            entry = SESSIONS.get(req.session_id)
            if entry and entry.get("tables") and entry["tables"][0] is tables[0]:
                entry["tables"][0] = new_df
    if res.get("ok"):
        return {k: res.get(k) for k in ("ok", "columns", "rows", "truncated", "charts", "output", "title", "style")}
    return {"ok": False, "code": res.get("code", "RUNTIME_ERROR"), "line": res.get("line", 0)}


@app.get("/api/v1/data/status")
def data_status(x_govshield_token: str | None = Header(default=None)):
    """Is the table agent usable here? (needs its engine files and an LLM key on this computer)"""
    check_token(x_govshield_token)
    try:
        import data_qa
    except Exception as exc:
        return {"available": False, "llm_configured": False, "reason": "engine: %s" % type(exc).__name__}
    return {"available": True, "llm_configured": data_qa.llm_configured(),
            "provider": data_qa.llm_provider() if data_qa.llm_configured() else ""}


@app.get("/api/v1/data/last-request")
def data_last_request(x_govshield_token: str | None = Header(default=None)):
    """The exact text the table agent last sent to the external model (kept on this computer only)."""
    check_token(x_govshield_token)
    try:
        import data_qa
    except Exception:
        return {"found": False}
    doc = data_qa.last_request()
    return {"found": True, **doc} if doc else {"found": False}


class LlmKeyRequest(BaseModel):
    api_key: str = Field(min_length=20, max_length=300)
    model: str = Field(default="", max_length=80)
    provider: str = Field(default="", max_length=20)


@app.post("/api/v1/data/llm-key")
def data_llm_key(req: LlmKeyRequest, x_govshield_token: str | None = Header(default=None)):
    """Save the AI key on this computer (never logged, never returned)."""
    check_token(x_govshield_token)
    try:
        import data_qa
        data_qa.save_llm_key(req.api_key, req.model, provider=req.provider)
    except ValueError:
        raise HTTPException(status_code=400, detail="bad key")
    except Exception as exc:
        return {"status": "error", "detail": type(exc).__name__}
    return {"status": "saved"}


@app.post("/api/v1/data/inspect")
async def data_inspect(file: UploadFile = File(...), x_govshield_token: str | None = Header(default=None)):
    """Does this table hold sensitive data? Answers a flag and counts only."""
    check_token(x_govshield_token)
    raw = await file.read()
    try:
        import data_qa
    except Exception:
        return {"status": "ok", "sensitive": True, "unknown": True}
    return await run_in_threadpool(data_qa.inspect_table, raw, file.filename or "table.csv")


@app.post("/api/v1/data/ask")
async def data_ask(
    file: UploadFile = File(...),
    file2: UploadFile | None = File(None),
    file3: UploadFile | None = File(None),
    file4: UploadFile | None = File(None),
    question: str = Form(..., min_length=1, max_length=1000),
    lang: str = Form("ar"),
    sheet: int = Form(0, ge=0, le=50),
    min_group: int = Form(5, ge=2, le=50),
    advanced: bool = Form(False),
    session: str = Form("", max_length=64),
    x_govshield_token: str | None = Header(default=None),
):
    """A question about one table (CSV/XLSX). The rows stay on this computer; an external LLM only
    gets column aliases, kinds, safe labels and the masked question. The answer is already through
    the output guard. Any failure is {"status": "error", "code": ...} (codes, never values)."""
    check_token(x_govshield_token)
    raw = await file.read()
    try:
        import data_qa
    except Exception as exc:                 # pandas or the engine files missing: closed-fail
        return {"status": "error", "code": "ENGINE_MISSING", "message": "The table engine is not installed.",
                "detail": type(exc).__name__}
    if advanced:
        extras = []
        for i, f in enumerate((file2, file3, file4), start=2):
            if f is not None:
                extras.append((await f.read(), f.filename or f"table{i}.csv"))
        return await run_in_threadpool(data_qa.ask_advanced, raw, file.filename or "table.csv", question, lang,
                                       sheet=sheet, session=session, extras=extras)
    return await run_in_threadpool(data_qa.ask_table, raw, file.filename or "table.csv", question, lang,
                                   sheet=sheet, min_group=min_group)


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
        text = pipeline.restore_text(req.text, entry["pid"])
        for tok, val in entry.get("files", {}).items():   # tokens minted for uploaded files
            text = text.replace(tok, val)
        return {"text": text, "restored": True}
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
