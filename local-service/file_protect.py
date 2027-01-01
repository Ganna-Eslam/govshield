"""Mask the bytes of an uploaded file with the engines that already exist.

Routing table (one place to change when a new kind lands):

    text, markdown, csv, tsv, json, log   -> detect() + mask(), the engine typed
                                             chat text uses, one token per value
    xlsx (OOXML)                          -> file_masker (TokenVault), in memory
    pdf with a text layer                 -> per-page text, tokens, rebuilt PDF
    scanned / hybrid pdf                  -> ocr_engine, token mode
    png, jpeg, bmp, tiff                  -> ocr_engine, token mode

Blocked only when the kind is genuinely unsupported or unknown: an archive, an
old or password-protected Excel file, a format the OCR engine cannot read, or
bytes that match nothing here. The refusal says which.

Tokens are minted by mask.py (text) and by the two vaults (files, OCR), so the
shape stays exactly what the rest of the project uses: [[PHONE_A1B2]] from text
and XLSX, [[PERSON_1]] from OCR.

Only privacy-engine modules are imported here. processors/ (Omnia's engine) has
a module called `pipeline` at the repo root that clashes with
privacy-engine/pipeline.py, and the local service already imports the latter, so
the text decoding and the PDF rebuild below are self-contained on purpose.
"""
import hashlib
import hmac
import html
import io
import os
import codecs
import re
import sys
import contextvars
import tempfile
import zipfile
from collections import Counter

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(BASE, "privacy-engine"),
           os.path.join(BASE, "privacy-engine", "policy"),
           os.path.join(BASE, "privacy-engine", "detection"),
           os.path.join(BASE, "privacy-engine", "masking"),
           os.path.join(BASE, "privacy-engine", "validation"),
           os.path.join(BASE, "privacy-engine", "files"),
           BASE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from detect import detect, normalize           # noqa: E402
from mask import mask                          # noqa: E402
from policy_engine import Action, default_policy  # noqa: E402

_POLICY = None


def set_policy(policy) -> None:
    """The local service hands its policy here, so an upload follows the same rules as
    typed text (a plain secret is removed, a private key or cloud key stops the file)."""
    global _POLICY
    _POLICY = policy


def _policy():
    return _POLICY if _POLICY is not None else default_policy()


def _marker(vtype: str) -> str:
    """What stays in the file where a value was removed for good (never stored, never restored)."""
    return "[[SECRET_REMOVED]]" if vtype == "SECRET" else "[[REDACTED_%s]]" % vtype


def _stopped(vtype: str) -> "Blocked":
    if vtype == "SECRET":
        return Blocked("the file contains a private key or a cloud key, so it was stopped")
    return Blocked("the file contains a %s that the policy does not allow, so it was stopped" % vtype)

# --- limits ----------------------------------------------------------------
# Total size accepted by the endpoint. Everything travels base64 inside one JSON
# answer, so this stays modest.
MAX_FILE_BYTES = 25 * 1024 * 1024
# Text files are slower per byte: detect() runs the NER models on 400-character
# windows. Raise this after measuring on the machine that runs the service.
MAX_TEXT_BYTES = 1024 * 1024
# Scanned PDFs cost one OCR pass per page, and a browser upload cannot wait for
# thirty of them. Mask bigger documents in the app and upload the masked copy.
OCR_PAGE_CAP = 5
MAX_PDF_PAGES = 50
# A picture inside a text-layer PDF is masked with the same engine as a picture
# uploaded on its own. These keep that near-free for a document that only carries
# a logo: a picture too small to hold a readable value is never opened, and a
# picture the OCR reads nothing in is left byte-identical.
# Measured on a rendered ID stamp: the text is still read at 110x39 (4290 px), and
# below that nothing legible survives, so anything smaller is a rule, an icon or a
# bullet and is never opened.
MIN_IMAGE_PIXELS = 4096         # 64x64
MIN_IMAGE_SIDE = 32
MAX_IMAGE_PIXELS = 40_000_000   # the OCR engine's own ceiling
MAX_IMAGES_OCR = 20             # per upload, after de-duplicating by xref

# Split documents on line boundaries so a recognizer that needs context
# ("رقم الملف الطبي: 12345") still sees it in one chunk.
CHUNK_CHARS = 3000
MIN_SWEEP_LEN = 4
# How many times the masked text is re-read before the result is accepted.
# One pass is the normal case; the rest is headroom for a value that only
# becomes visible after its neighbour has been replaced.
MAX_SEAL_PASSES = 4

KIND_TEXT = "text"
KIND_XLSX = "xlsx"
KIND_DOCX = "docx"
KIND_PPTX = "pptx"
KIND_CSV = "csv"
KIND_PDF_TEXT = "pdf_text"
KIND_PDF_OCR = "pdf_ocr"
KIND_IMAGE = "image"

_TEXT_MIMES = ("application/json", "application/xml", "application/x-yaml")
# Windows often labels a .csv as application/vnd.ms-excel; the bytes must still be text
_CSV_MIMES = ("text/csv", "application/csv", "text/tab-separated-values",
              "application/vnd.ms-excel")

# One vault for the life of the process: the OCR engine numbers tokens per type
# ([[PERSON_1]], [[PERSON_2]]), and a fresh vault per upload would hand out
# [[PERSON_1]] twice with two different values.
_IMAGE_VAULT = None


class Blocked(Exception):
    """The file must not leave the browser. `reason` is shown to the user."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


# ---------------------------------------------------------------- routing
def kind_of(mime: str, raw: bytes) -> str:
    """What this file is, from the bytes first and the mime type second."""
    m = (mime or "").lower().split(";")[0].strip()
    head = raw[:1024]

    if head.startswith(b"%PDF-"):
        return KIND_PDF_TEXT            # decided for real once the pages are read
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        if _looks_like_xlsx(raw):
            return KIND_XLSX
        if _looks_like_pptx(raw):
            return KIND_PPTX
        return KIND_DOCX if _looks_like_docx(raw) else "archive"
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return "ole2"                   # old .xls, or an encrypted .xlsx
    if head.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"II*\x00", b"MM\x00*", b"BM")):
        return KIND_IMAGE
    if _is_webp(head):
        return KIND_IMAGE               # ChatGPT sends every picture as WebP
    if head.startswith((b"GIF87a", b"GIF89a", b"RIFF")):
        return "image:" + (m or "unsupported image")
    if b"\x00" in raw[:8192]:
        return "binary"
    if m in _CSV_MIMES and _looks_like_text(raw):
        return KIND_CSV                 # read column by column, so a bare CVV or date is caught
    if m.startswith("text/") or m in _TEXT_MIMES:
        return KIND_TEXT
    if m in ("", "application/octet-stream", "binary/octet-stream", "application/unknown"):
        # Browsers and curl often send no useful type. The bytes decide.
        return KIND_TEXT if _looks_like_text(raw) else "binary"
    return "other:" + m


def _looks_like_text(raw: bytes) -> bool:
    sample = raw[:8192]
    if not sample:
        return True
    try:
        # A cut in the middle of a multi-byte character at the end of the sample is not an error.
        text = codecs.getincrementaldecoder("utf-8")().decode(sample, final=False)
    except UnicodeDecodeError:
        text = None
    if text is not None:
        # Valid UTF-8: judge the characters, not the bytes. Arabic letters are two bytes and many of
        # those bytes are below 0xA0, so a byte count wrongly calls an Arabic file "not text".
        if not text:
            return True
        ok = sum(1 for ch in text if ch.isprintable() or ch in "\t\r\n" or ch == "\ufeff")
        return (ok / len(text)) >= 0.95
    try:
        sample.decode("cp1256")
    except UnicodeDecodeError:
        return False
    printable = sum(1 for b in sample if 32 <= b < 127 or b >= 160 or b in (9, 10, 13))
    return (printable / len(sample)) >= 0.95


def _looks_like_xlsx(raw: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = set(zf.namelist())
        return "[Content_Types].xml" in names and any(n.startswith("xl/") for n in names)
    except Exception:
        return False


def _looks_like_docx(raw: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = set(zf.namelist())
        return "[Content_Types].xml" in names and "word/document.xml" in names
    except Exception:
        return False


def _looks_like_pptx(raw: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = set(zf.namelist())
        return "[Content_Types].xml" in names and "ppt/presentation.xml" in names
    except Exception:
        return False


_IMAGE_FORMATS = {"PNG": ".png", "JPEG": ".jpg", "BMP": ".bmp", "TIFF": ".tif",
                  "WEBP": ".webp"}
_EXT_MIMES = {".png": "image/png", ".jpg": "image/jpeg", ".tif": "image/tiff",
              ".bmp": "image/bmp", ".webp": "image/webp"}


def _is_webp(raw: bytes) -> bool:
    return raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"


def _image_format(raw: bytes) -> str:
    """The picture format as Pillow reads it from the bytes, or "" when it cannot."""
    import io as _io

    from PIL import Image

    try:
        with Image.open(_io.BytesIO(raw)) as im:
            return (im.format or "").upper()
    except Exception:
        return ""


def _image_ext(mime: str) -> str:
    """The extension to save an image under, so the output keeps its format."""
    m = (mime or "").lower()
    if "webp" in m:
        return ".webp"
    if "jpeg" in m or "jpg" in m:
        return ".jpg"
    if "tiff" in m or "tif" in m:
        return ".tif"
    if "bmp" in m:
        return ".bmp"
    return ".png"


# ---------------------------------------------------------------- text
def _plausible_text(text: str, encoding: str) -> bool:
    if not text:
        return True
    printable = sum(1 for ch in text if ch.isprintable() or ch in ("\r", "\n", "\t"))
    if (printable / len(text)) < 0.98:
        return False
    if encoding == "windows-1256":
        non_ascii = [ch for ch in text if ord(ch) > 127]
        if non_ascii:
            arabic = sum(1 for ch in non_ascii
                         if ("\u0600" <= ch <= "\u06FF") or ch in ("،", "؛", "؟", "«", "»", "ـ"))
            if (arabic / len(non_ascii)) < 0.60:
                return False
    return True


def _decode_text(raw: bytes):
    """UTF-8, UTF-8 with BOM, or Windows-1256. Same policy as the app's TXT tab."""
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            text = raw.decode("utf-8-sig")
            if _plausible_text(text, "utf-8-sig"):
                return text, "UTF-8-BOM"
        except UnicodeDecodeError:
            raise Blocked("the file says it is UTF-8 but is not, so it was not sent")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff", b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        raise Blocked("this file is UTF-16 or UTF-32; save it as UTF-8 and upload it again")
    try:
        text = raw.decode("utf-8")
        if _plausible_text(text, "utf-8"):
            return text, "UTF-8"
    except UnicodeDecodeError:
        pass
    try:
        text = raw.decode("cp1256")
        if _plausible_text(text, "windows-1256"):
            return text, "Windows-1256"
    except UnicodeDecodeError:
        pass
    raise Blocked("the file encoding is not one GovShield reads (UTF-8 or Windows-1256)")


def _chunks(text: str):
    start, n = 0, len(text)
    while start < n:
        end = min(start + CHUNK_CHARS, n)
        if end < n:
            cut = text.rfind("\n", start, end)
            if cut > start:
                end = cut + 1
        yield text[start:end]
        start = end


def _sweep(text: str, by_value: dict) -> str:
    """Replace a value that was already masked earlier in the same document.

    detect() can miss an occurrence that an earlier chunk had enough context to
    find. Replacing it here keeps the document usable instead of blocking it on
    the re-read below. The word-boundary form keeps the text readable; the plain
    replace after it catches an occurrence the boundary missed (a value that
    starts or ends with punctuation, or one glued to a neighbouring word).
    """
    if not by_value:
        return text
    for value, token in sorted(by_value.items(), key=lambda kv: -len(kv[0])):
        if len(value) < MIN_SWEEP_LEN:
            continue
        text = re.sub(r"(?<!\w)" + re.escape(value) + r"(?!\w)", token, text)
        if value in text:
            text = text.replace(value, token)
    return text


# ---------------------------------------------------------------- tokens
# A token has to come out the same for the same value every time a document is
# masked. The leak check below re-reads the masked text with the NER models, and
# a token whose random suffix changes between two runs changes what those models
# see next to it: a borderline name can come back as a person on one pass and not
# on the next, so the same file was refused once and accepted on the retry. A
# keyed digest of the value keeps the shape ([[PHONE_A1B2]]) and the length, and
# gives the same token for the same value for the life of the process. The key is
# random per process, so tokens from two runs cannot be linked to each other.
_TOKEN_KEY = os.urandom(16)
# fn(kind, value) -> token from the caller's session vault, set for the length of one call
_SESSION_TOKENIZER = contextvars.ContextVar("govshield_session_tokenizer", default=None)
_SESSION_ID = contextvars.ContextVar("govshield_session_id", default=None)   # the vault session (DOCX is masked through the text pipeline)
_TOKEN_RE = re.compile(r"\[\[([A-Z_]+)_([0-9A-F]{4,64})\]\]")
_ANY_TOKEN_RE = re.compile(r"\[\[[A-Z][A-Z_]*_[0-9A-F]{1,64}\]\]")
_BLOCK = "\u2588"


def _token_kind(token: str) -> str:
    m = _TOKEN_RE.fullmatch(token or "")
    return m.group(1) if m else "VALUE"


def _canonical_token(kind: str, value: str, taken: dict) -> str:
    """The stable token for this value, in the shape the rest of the project uses."""
    fn = _SESSION_TOKENIZER.get()
    if fn is not None:                  # the session's token: typed text and files agree
        try:
            tok = fn(kind, value)
        except Exception:
            tok = None
        if tok:
            return tok
    digest = hmac.new(_TOKEN_KEY, value.encode("utf-8"), hashlib.sha256).hexdigest().upper()
    token = ""
    for size in (4, 6, 8):              # four hex characters, then longer on a clash
        token = "[[%s_%s]]" % (kind, digest[:size])
        if token not in taken or taken[token] == value:
            break
    return token


def _neutralize(safe: str, mapping: dict) -> str:
    """The masked text with the tokens this operation minted replaced by blocks.

    Only the exact tokens in this operation's map are blanked, and only where they
    sit: a string that merely looks like a token and came inside the file is left
    alone, so the detectors still read it and a crafted file cannot hide a value
    behind that shape. The blocks are the same length as the token, so every
    offset a detector reports still points at the same character.
    """
    out = safe
    for s, e in reversed(_token_spans(safe, mapping)):
        out = out[:s] + _BLOCK * (e - s) + out[e:]
    return out


def _token_spans(safe: str, mapping: dict):
    return [m.span() for m in _TOKEN_RE.finditer(safe) if m.group(0) in mapping]


def _free_segments(a: int, b: int, spans):
    """The parts of [a, b) that are not inside a token."""
    segs = [(a, b)]
    for s, e in spans:
        nxt = []
        for cs, ce in segs:
            if e <= cs or s >= ce:
                nxt.append((cs, ce))
                continue
            if cs < s:
                nxt.append((cs, s))
            if e < ce:
                nxt.append((e, ce))
        segs = nxt
    return segs


def _seal(safe: str, mapping: dict, by_value: dict) -> str:
    """Mask whatever a detector still finds in the masked text.

    This is the leak check. A value the engine knows but could not place (a name
    the models tag only once its neighbour is gone, a number the boundary regex
    skipped) is masked here instead of being a reason to refuse the upload, so
    the same file always ends up masked instead of sometimes refused.
    """
    policy = _policy()
    for _ in range(MAX_SEAL_PASSES):
        residual = [d for d in detect(_neutralize(safe, mapping)) if d.end > d.start]
        if not residual:
            return safe
        spans = _token_spans(safe, mapping)
        for det in sorted(residual, key=lambda d: (-d.start, -d.end)):
            action = policy.action_for(det.type, det.value)[0]
            if action is Action.BLOCK:
                raise _stopped(det.type)
            for s, e in _free_segments(det.start, det.end, spans):
                while s < e and safe[s].isspace():
                    s += 1
                while e > s and safe[e - 1].isspace():
                    e -= 1
                if e - s < 3 or not any(ch.isalnum() for ch in safe[s:e]):
                    continue
                if action is Action.REDACT:
                    # removed for good: no token, nothing stored, nothing to restore
                    safe = safe[:s] + _marker(det.type) + safe[e:]
                    spans = _token_spans(safe, mapping)
                    continue
                value = safe[s:e]
                token = by_value.get(value) or _canonical_token(det.type, value, mapping)
                by_value.setdefault(value, token)
                mapping.setdefault(token, value)
                safe = safe[:s] + token + safe[e:]
                spans = _token_spans(safe, mapping)
    # out of passes: anything that must be removed and still reads here stops the file
    for det in detect(_neutralize(safe, mapping)):
        if det.end > det.start and policy.action_for(det.type, det.value)[0] in (Action.REDACT, Action.BLOCK):
            raise Blocked("a value that must be removed could not be removed, so the file was stopped")
    return safe


def _check_integrity(safe: str, mapping: dict):
    """Refuse the upload if a value the file contained survived into the masked text.

    The refusal says how many survived and out of how many values were masked. It
    never says which: a refusal is written to a log and shown to the user, and the
    value itself must not travel there.
    """
    # tokens are random hex, so a short original (48200) can sit inside one by chance;
    # a token is not a leak, so the sweep looks at the text with the tokens taken out
    norm_safe = _ANY_TOKEN_RE.sub("\x00", normalize(safe))
    survivors = 0
    for original in mapping.values():
        if len(original) < MIN_SWEEP_LEN:
            continue
        if normalize(original) in norm_safe:
            survivors += 1
    if survivors:
        raise Blocked("a value from the file is still in the masked text (%d of %d values), "
                      "so it was not sent" % (survivors, len(mapping)))


def _mask_with_policy(chunk: str, dets):
    """Like mask(), but a type the policy REDACTs (card, CVV, card expiry) gets a
    marker instead of a token: it is never stored and never comes back. Every other
    type gets one token per value, exactly as mask() does."""
    policy = _policy()
    if all(policy.action_for(d.type, d.value)[0] is Action.TOKEN for d in dets):
        return mask(chunk, dets)         # the common case: the plain engine
    mapping, by_value = {}, {}
    out = chunk
    for d in sorted(dets, key=lambda d: d.start, reverse=True):
        action = policy.action_for(d.type, d.value)[0]
        if action is Action.BLOCK:
            raise _stopped(d.type)
        if action is Action.REDACT:
            repl = _marker(d.type)
        else:                            # TOKEN (and KEEP: keep nothing visible, tokenise)
            if d.value not in by_value:
                while True:
                    token = "[[%s_%s]]" % (d.type, os.urandom(2).hex().upper())
                    if token not in mapping:
                        break
                by_value[d.value] = token
                mapping[token] = d.value
            repl = by_value[d.value]
        out = out[:d.start] + repl + out[d.end:]
    return out, mapping


def _mask_piece(text: str, mapping: dict, by_value: dict):
    """Mask one piece of text (a chunk or a page) into an existing document map.

    Returns (safe, count, detections).
    """
    count = 0
    parts = []
    dets_all = []
    for chunk in _chunks(text):
        dets = detect(chunk)
        dets_all.extend(dets)
        if dets:
            safe, local = _mask_with_policy(chunk, dets)
            for token, value in local.items():
                known = by_value.get(value)
                canon = known or _canonical_token(_token_kind(token), value, mapping)
                if canon != token:
                    safe = safe.replace(token, canon)
                if not known:
                    by_value[value] = canon
                    mapping[canon] = value
            count += len(dets)
        else:
            safe = chunk
        safe = _sweep(safe, by_value)
        safe = _seal(safe, mapping, by_value)
        _check_integrity(safe, mapping)
        parts.append(safe)
    return "".join(parts), count, dets_all


def _mask_into(text: str, mapping: dict, by_value: dict):
    safe, count, _dets = _mask_piece(text, mapping, by_value)
    return safe, count


def protect_text_document(text: str):
    """Mask a whole text document. One value gets one token for the document."""
    if not text or not text.strip():
        raise Blocked("the file has no text to protect")
    mapping, by_value = {}, {}
    safe, count = _mask_into(text, mapping, by_value)
    return safe, mapping, count


def _protect_text(raw: bytes):
    if len(raw) > MAX_TEXT_BYTES:
        raise Blocked("this text file is %d bytes and the limit for text uploads is %d bytes; "
                      "mask it in the app and upload the masked copy"
                      % (len(raw), MAX_TEXT_BYTES))
    text, encoding = _decode_text(raw)
    safe, mapping, count = protect_text_document(text)
    return safe.encode("utf-8"), mapping, count, ["encoding: " + encoding]


# ---------------------------------------------------------------- xlsx and csv
def _protect_table(raw: bytes, ext: str = ".xlsx"):
    """A spreadsheet or a CSV, column by column: the header says what a column holds
    (so a bare CVV, expiry or date of birth is caught), every cell is also read as text,
    and the policy decides what happens to each value."""
    from file_masker import TokenVault, _make_mask_fn, _verify_output, process_file

    vault = TokenVault(_policy())
    vault.external = _SESSION_TOKENIZER.get()
    stats = Counter()
    with tempfile.TemporaryDirectory() as work:
        src = os.path.join(work, "in" + ext)
        dst = os.path.join(work, "out" + ext)
        with open(src, "wb") as f:
            f.write(raw)
        try:
            process_file(src, dst, _make_mask_fn(vault, stats), stats, 1, {})
            # the leak check covers what was removed for good as well as what got a token;
            # a 3-digit CVV and a short expiry would match unrelated cells, so they are left out
            check = {k: v for k, v in vault.check_map().items()
                     if not (k.startswith("[[CARD_CVV_") or k.startswith("[[CARD_EXPIRY_"))}
            _verify_output(dst, check)
        except Blocked:
            raise
        except Exception as exc:
            detail = str(exc) if type(exc).__name__ == "LeakDetected" else ""   # names the kind and the file part, never a value
            if detail:
                print("[file] leak check: " + detail, flush=True)
            raise Blocked("the %s could not be protected (%s)%s"
                          % ("spreadsheet" if ext == ".xlsx" else "table", type(exc).__name__,
                             (": " + detail) if detail else ""))
        with open(dst, "rb") as f:
            out = f.read()
    if ext == ".xlsx":
        notes = ["sheet names replaced with Sheet_1..N, images and metadata dropped"]
    else:
        out = out.decode("utf-8-sig").encode("utf-8")      # no byte-order mark in what the AI gets
        notes = ["columns recognised by their header, every cell checked"]
    return out, dict(vault.mapping), sum(stats.values()), notes


def _protect_xlsx(raw: bytes):
    return _protect_table(raw, ".xlsx")


# ---------------------------------------------------------------- docx
MAX_ZIP_ENTRIES = 2000
MAX_ZIP_UNPACKED = 150 * 1024 * 1024
MAX_ZIP_RATIO = 200


def _check_zip_bomb(raw: bytes, what: str) -> None:
    """A zip that unpacks into a huge amount of data must not be opened (checked before reading anything)."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            infos = zf.infolist()
    except zipfile.BadZipFile:
        raise Blocked("the %s file is corrupted" % what)
    total = sum(i.file_size for i in infos)
    if len(infos) > MAX_ZIP_ENTRIES or total > MAX_ZIP_UNPACKED or (
            total > 5 * 1024 * 1024 and total > MAX_ZIP_RATIO * max(1, len(raw))):
        raise Blocked("the %s file unpacks into too much data, so it was refused" % what)


def _protect_docx(raw: bytes):
    """A Word file, part by part (body, tables, headers, footers, comments, notes, tracked changes,
    metadata, pictures), through the same text pipeline and the same vault session as typed text:
    a name keeps one token in the chat and in the file, and the reply restores it."""
    import docx_masker
    import pipeline

    _check_zip_bomb(raw, "Word")
    pid, created = _SESSION_ID.get(), None
    if pid is None:
        pid = created = pipeline.new_session()
    tokens = set()
    base = docx_masker._default_protect(pid, _policy())

    def protect(text):
        r = base(text)
        if r.get("status") == "protected":
            tokens.update(m.group(0) for m in _TOKEN_RE.finditer(r["safe_text"]))
        return r

    try:
        res = docx_masker.protect_docx_bytes(raw, protect=protect, session_id=pid)
        vault = pipeline._vault(pid)
        mapping = {}
        for t in tokens:
            v = vault.reveal(t)
            if v is not None:
                mapping[t] = v
    except docx_masker.DocxBlocked as exc:
        raise Blocked("the Word file cannot be protected: %s" % exc)
    except Blocked:
        raise
    except Exception as exc:
        raise Blocked("the Word file could not be protected (%s)" % type(exc).__name__)
    finally:
        if created:
            pipeline.close_session(created)
    notes = ["%d paragraph(s) changed, %d picture(s) blanked, comment authors and document properties cleared"
             % (res.paragraphs_changed, res.images_blanked)]
    return res.data, mapping, sum(res.counts.values()), notes


# ---------------------------------------------------------------- pptx
_PPTX_KEEP = re.compile(
    r"\[Content_Types\]\.xml|(?:.*/)?_rels/[^/]*\.rels|ppt/(?:presentation|presProps|viewProps|tableStyles)\.xml"
    r"|ppt/(?:slides|slideLayouts|slideMasters|notesSlides|notesMasters|handoutMasters|theme|diagrams)/[^/]+\.xml"
    r"|docProps/(?:core|app|custom)\.xml")
_PPTX_PICTURE = re.compile(r"ppt/media/[^/]+\.(?:png|jpe?g|bmp|tiff?|gif|webp)", re.IGNORECASE)
# hold no slide content, so they are removed instead of refusing the file
_PPTX_DROP = re.compile(r"docProps/thumbnail\.\w+|ppt/printerSettings/.*|ppt/revisionInfo\.xml|ppt/changesInfos/.*")
_PPTX_TOKEN = re.compile(r"(<a:t(?:\s[^>]*)?>)([^<]*)(</a:t>)|</a:p>|<a:br\b|<a:tab\b")
_PPTX_SEP = "\n\u00a7\u00a7\u00a7\n"
_PPTX_EMPTY_PROPS = {
    "docProps/core.xml": '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"/>',
    "docProps/app.xml": '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"/>',
    "docProps/custom.xml": '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"/>',
}


def _protect_pptx_picture(name: str, data: bytes, vault_of):
    """One picture, the same engine as a picture uploaded on its own. It is always saved again,
    so EXIF data (place, camera, author) does not travel. Returns (bytes, was it masked)."""
    from PIL import Image, ImageChops

    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = im.format
            if getattr(im, "n_frames", 1) > 1:
                raise Blocked("an animated picture in the presentation cannot be masked")
            if im.width * im.height > MAX_IMAGE_PIXELS:
                raise Blocked("a picture in the presentation is too large to mask")
            im.load()
            original = im.copy()
    except Blocked:
        raise
    except Exception:
        raise Blocked("a picture in the presentation could not be read")

    result, masked = original, False
    if _worth_ocr(*original.size):
        import ocr_engine

        ready, reason = ocr_engine.ocr_ready()
        if not ready:
            raise Blocked("OCR is not available on this machine: " + reason)
        flat = _decode_picture(data)
        try:
            protected, _types = ocr_engine.protect_image_obj(flat, mode="token", vault=vault_of())
        except ocr_engine.OcrBlocked as exc:
            if "no readable text" not in str(exc):      # a drawing or a photo: nothing to mask
                raise Blocked("a picture in the presentation was stopped: %s" % exc)
        except Exception as exc:
            raise Blocked("a picture in the presentation could not be protected (%s)" % type(exc).__name__)
        else:
            if ImageChops.difference(flat, protected.convert("RGB")).getbbox() is not None:
                result, masked = protected.convert("RGB"), True

    if fmt == "JPEG" and result.mode not in ("RGB", "L"):
        result = result.convert("RGB")
    result.info.pop("exif", None)
    buf = io.BytesIO()
    result.save(buf, fmt, **({"quality": 90} if fmt in ("JPEG", "WEBP") else {}))
    return buf.getvalue(), masked


def _protect_pptx(raw: bytes):
    """Slide, notes, layout and SmartArt text is masked as text, pictures as pictures. What cannot
    be read (charts, video, embedded files, comments, EMF/SVG) refuses the whole file."""
    _check_zip_bomb(raw, "PowerPoint")
    parts, pictures = {}, {}
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for info in zf.infolist():
            name = info.filename
            if info.is_dir() or _PPTX_DROP.fullmatch(name):
                continue
            if _PPTX_PICTURE.fullmatch(name):
                pictures[name] = zf.read(info)
                continue
            if not _PPTX_KEEP.fullmatch(name):
                raise Blocked("this presentation has charts, comments, video, embedded files or "
                              "vector pictures (EMF, WMF, SVG), which GovShield cannot read yet")
            try:
                parts[name] = zf.read(info).decode("utf-8-sig")
            except UnicodeDecodeError:
                raise Blocked("this presentation has a part that is not UTF-8")
    if len(pictures) > MAX_IMAGES_OCR:
        raise Blocked("this presentation has more than %d pictures" % MAX_IMAGES_OCR)

    # one segment = the runs of one line, joined, because PowerPoint splits a number across runs
    segments = []                                   # (part name, [regex matches])
    for name, xml in parts.items():
        if name.endswith(".rels"):
            # links can carry an email address or a token; dropped parts must not stay referenced
            xml = re.sub(r"<Relationship\b[^>]*?/>", lambda m: (
                "" if re.search(r"thumbnail|printerSettings|revisionInfo|changesInfo", m.group())
                else re.sub(r'Target="[^"]*"', 'Target="about:blank"', m.group())
                if 'TargetMode="External"' in m.group() else m.group()), xml)
        elif name == "[Content_Types].xml":
            xml = re.sub(r'<Override\b[^>]*PartName="/(?:docProps/thumbnail|ppt/printerSettings/'
                         r'|ppt/revisionInfo|ppt/changesInfos/)[^>]*?/>', "", xml)
        elif name in _PPTX_EMPTY_PROPS:
            xml = _PPTX_EMPTY_PROPS[name]
        else:
            if re.search(r"<(?!a:)\w+:t[\s>]", xml):
                raise Blocked("this presentation has equations or text GovShield cannot read")
            xml = re.sub(r"<(?:p|dgm):cNvPr\b[^>]*>",   # alt text and shape names
                         lambda m: re.sub(r'\s(name|descr|title)="[^"]*"', r' \1=""', m.group()), xml)
            run = []
            for m in _PPTX_TOKEN.finditer(xml):
                if m.group(1):
                    run.append(m)
                elif run:
                    segments.append((name, run))
                    run = []
            if run:
                segments.append((name, run))
        parts[name] = xml

    texts = [html.unescape("".join(m.group(2) for m in run)) for _n, run in segments]
    joined = _PPTX_SEP.join(texts)
    if len(joined.encode("utf-8")) > MAX_TEXT_BYTES:
        raise Blocked("this presentation has too much text")
    mapping, by_value = {}, {}
    safe, count = _mask_into(joined, mapping, by_value)     # the whole deck: detectors get context
    masked_texts = safe.split(_PPTX_SEP)
    if len(masked_texts) != len(texts):                     # a match crossed two lines: go line by line
        mapping, by_value, count, masked_texts = {}, {}, 0, []
        for t in texts:
            piece, n = _mask_into(t, mapping, by_value)
            masked_texts.append(piece)
            count += n

    edits = {}
    for (name, run), old, new in zip(segments, texts, masked_texts):
        if old != new:                              # unchanged lines keep their formatting
            for k, m in enumerate(run):
                value = html.escape(new, quote=False) if k == 0 else ""
                edits.setdefault(name, []).append((m.start(2), m.end(2), value))
    for name, changes in edits.items():
        xml = parts[name]
        for s, e, value in sorted(changes, reverse=True):
            xml = xml[:s] + value + xml[e:]
        parts[name] = xml

    used = []

    def vault_of():                                 # created only when a picture needs it
        if not used:
            used.append(_vault())
            _seed_vault(used[0], mapping)
        return used[0]

    masked_pictures = 0
    for name, data in pictures.items():
        pictures[name], masked = _protect_pptx_picture(name, data, vault_of)
        masked_pictures += masked
    if used:
        for token, value in used[0].mapping.items():
            mapping.setdefault(token, value)

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new_zip:
        for name, xml in parts.items():
            new_zip.writestr(name, xml.encode("utf-8"))
        for name, data in pictures.items():
            new_zip.writestr(name, data)
    notes = ["%d picture(s) checked, %d masked" % (len(pictures), masked_pictures)]
    return out.getvalue(), mapping, count + masked_pictures, notes


# ---------------------------------------------------------------- pdf pictures
def _worth_ocr(width: int, height: int) -> bool:
    """Can this picture hold a value a person could read?"""
    if width <= 0 or height <= 0:
        return False
    return (min(width, height) >= MIN_IMAGE_SIDE
            and MIN_IMAGE_PIXELS <= width * height <= MAX_IMAGE_PIXELS)


def _image_png(doc, xref: int):
    """The picture at `xref` as PNG bytes, or None when it cannot be decoded."""
    import pymupdf

    try:
        pix = pymupdf.Pixmap(doc, xref)
        if pix.n - pix.alpha >= 4:            # CMYK: convert, the token colour must survive
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        return pix.tobytes("png")
    except Exception:
        return None


def _seed_vault(vault, mapping: dict) -> None:
    """Let a picture reuse the token the text layer already minted for a value.

    The text path mints hashed tokens ([[PHONE_F38E]]); the picture vault numbers
    its own ([[PHONE_1]]). Seeding it with the document's tokens keeps one token
    per value per document, so the reply restores a value from one entry and the
    reader sees the same token in the text and on the picture.
    """
    by = getattr(vault, "_by", None)
    key = getattr(vault, "_key", None)
    if by is None or key is None:      # a vault that changed shape just numbers its own
        return
    for token, value in mapping.items():
        kind = _token_kind(token)
        if kind == "VALUE":
            continue
        try:
            by.setdefault(key(kind, value), token)
            # the token must also be in the map the reply restores from, or a picture
            # that reuses it would hand out a token nothing can turn back
            vault.mapping.setdefault(by[key(kind, value)], value)
        except Exception:
            return


def _protect_pdf_images(doc, mapping: dict, by_value: dict):
    """Mask the pictures embedded in a text-layer PDF, in place.

    A picture inside a document is the same problem as a picture uploaded on its
    own, so it goes through the same engine with the same vault, and its tokens
    join the document map so the reply can put the values back. A picture that
    cannot be protected refuses the whole file: the text layer being clean is no
    promise about what is printed on the pictures.

    Returns (masked, checked, skipped). Adds the new picture tokens to `mapping`.
    """
    import io as _io

    import ocr_engine
    from PIL import Image, ImageChops

    vault = _vault()
    _seed_vault(vault, mapping)
    masked = checked = skipped = 0
    seen = set()
    for page_no, page in enumerate(doc, 1):
        try:
            infos = page.get_images(full=True)
        except Exception:
            raise Blocked("the pictures in this PDF could not be read, so it was not sent")
        for info in infos:
            xref, width, height = info[0], info[2], info[3]
            if xref in seen:
                continue                  # the same picture on several pages is checked once
            seen.add(xref)
            if not _worth_ocr(width, height):
                skipped += 1
                continue
            if checked >= MAX_IMAGES_OCR:
                raise Blocked("this PDF has more pictures to check than the upload path does "
                              "(%d), so it was not sent; mask it in the app and upload the "
                              "masked copy" % MAX_IMAGES_OCR)
            png = _image_png(doc, xref)
            if png is None:
                raise Blocked("a picture on page %d could not be read, so the file was not sent"
                              % page_no)
            try:
                original = Image.open(_io.BytesIO(png)).convert("RGB")
            except Exception:
                raise Blocked("a picture on page %d could not be read, so the file was not sent"
                              % page_no)
            checked += 1
            try:
                protected, _types = ocr_engine.protect_image_obj(original, mode="token",
                                                                 vault=vault)
            except ocr_engine.OcrBlocked as exc:
                if "no readable text" in str(exc):
                    # An illustration, not a document: there is nothing in it to mask.
                    skipped += 1
                    continue
                raise Blocked("the picture on page %d was stopped: %s" % (page_no, exc))
            except Exception as exc:
                raise Blocked("the picture on page %d could not be protected (%s)"
                              % (page_no, type(exc).__name__))
            if ImageChops.difference(original, protected.convert("RGB")).getbbox() is None:
                skipped += 1              # nothing sensitive in it: keep the original bytes
                continue
            buf = _io.BytesIO()
            protected.save(buf, "PNG")
            stream = buf.getvalue()
            if len(stream) > 4_000_000:   # a masked photograph: PNG would balloon the file
                buf = _io.BytesIO()
                protected.save(buf, "JPEG", quality=88)
                stream = buf.getvalue()
            try:
                page.replace_image(xref, stream=stream)
            except AttributeError:
                import pymupdf
                raise Blocked("this PyMuPDF (%s) is too old to replace a picture in place, so the "
                              "file was not sent; run pip install -U pymupdf and try again"
                              % (pymupdf.version[0],))
            except Exception:
                raise Blocked("a picture on page %d could not be replaced, so the file was not "
                              "sent" % page_no)
            masked += 1

    # The vault is per process, like the OCR path's: a token handed out for an
    # earlier upload is still the token for that value, so take the whole map and
    # let the reply restore from it.
    for token, value in vault.mapping.items():
        mapping.setdefault(token, value)
        by_value.setdefault(value, token)
    return masked, checked, skipped


# ---------------------------------------------------------------- pdf
class NeedsOcr(Exception):
    """The text layer is there but cannot be edited safely; use the scan path."""


def _pdf_pages_text(raw: bytes):
    """Per-page text, page count, and whether this PDF needs the OCR path."""
    import pdf_backend

    if not pdf_backend.have_pymupdf():
        # A build without PyMuPDF (it is AGPL): every PDF is read from its pixels.
        try:
            pages = pdf_backend.page_count(raw)
        except pdf_backend.PdfError as exc:
            if "encrypted" in str(exc):
                raise Blocked("this PDF is password-protected, so GovShield cannot read it")
            raise Blocked("the PDF could not be opened, so it was not sent")
        if pages > MAX_PDF_PAGES:
            raise Blocked("this PDF has %d pages and the limit is %d" % (pages, MAX_PDF_PAGES))
        return [""] * pages, pages, True

    import pymupdf

    try:
        doc = pymupdf.open(stream=raw, filetype="pdf")
    except Exception:
        raise Blocked("the PDF could not be opened, so it was not sent")
    try:
        if doc.needs_pass or doc.is_encrypted:
            raise Blocked("this PDF is password-protected, so GovShield cannot read it")
        pages = doc.page_count
        if pages == 0:
            raise Blocked("the PDF has no pages")
        if pages > MAX_PDF_PAGES:
            raise Blocked("this PDF has %d pages and the limit is %d" % (pages, MAX_PDF_PAGES))
        texts = [(page.get_text("text") or "") for page in doc]
    finally:
        doc.close()

    # A page with almost no text is a scan. Arabic text is no longer forced onto
    # the scan path: the token that replaces a value is plain ASCII, so nothing
    # Arabic is written back, and _find_value_rects locates the value in a text
    # layer that stores presentation forms.
    needs_ocr = any(len(re.sub(r"\s+", "", t)) < 25 for t in texts)
    return texts, pages, needs_ocr


def _fit_size(token: str, rect, start: float = 9.0, floor: float = 5.0) -> float:
    import pymupdf
    size = start
    width = max(rect.width - 0.5, 1.0)
    while size > floor and pymupdf.get_text_length(token, fontname="helv", fontsize=size) > width:
        size -= 0.5
    return size


_ARABIC_FOLD = str.maketrans({"\u0623": "\u0627", "\u0625": "\u0627", "\u0622": "\u0627",
                            "\u0649": "\u064a", "\u0629": "\u0647"})


def _pdf_norm(text: str) -> str:
    """Comparable form of a PDF word or value: presentation forms folded to letters,
    invisible marks dropped, Arabic digits to ASCII, alef/ya/ta unified, no spaces."""
    import unicodedata

    s = unicodedata.normalize("NFKC", text or "")
    s = re.sub(r"[\u200b-\u200f\u202a-\u202e\ufeff\u0640]", "", s)
    s = re.sub(r"[\u064b-\u0652]", "", s)
    s = s.translate(_ARABIC_FOLD)
    return re.sub(r"\s+", "", s).lower()


def _find_value_rects(page, value: str):
    """Rects covering `value` in a text layer that page.search_for cannot match.

    A PDF that stores Arabic as presentation forms (and splits words at ligatures)
    is invisible to search_for, so the words of each line are joined in their
    normalised form and the value is located in that joined string. The rects of
    the words the value covers are returned, or [] when it is not there."""
    import pymupdf

    target = _pdf_norm(value)
    if not target:
        return []
    try:
        words = page.get_text("words")
    except Exception:
        return []
    lines = {}
    for w in words:
        lines.setdefault((w[5], w[6]), []).append(w)
    found = []
    for key in sorted(lines):
        group = lines[key]
        starts, joined = [], ""
        for w in group:
            piece = _pdf_norm(w[4])
            starts.append((len(joined), len(joined) + len(piece)))
            joined += piece
        pos = joined.find(target)
        while pos >= 0:
            end = pos + len(target)
            hit = [w for w, (a, b) in zip(group, starts) if b > pos and a < end]
            if hit:
                found.append(pymupdf.Rect(min(h[0] for h in hit), min(h[1] for h in hit),
                                          max(h[2] for h in hit), max(h[3] for h in hit)))
            pos = joined.find(target, pos + 1)
    return found


def _pad_pdf(data: bytes, target: int) -> bytes:
    """Grow a finished PDF to exactly `target` bytes without breaking it.

    The upload declares the file size before the bytes are sent, so a masked copy
    that came out shorter would be refused. The padding is a comment line placed
    just before the final %%EOF, which the format allows between sections and
    which leaves every offset in the file untouched."""
    gap = target - len(data)
    if gap <= 0:
        return data
    if gap < 3:
        return data + b"\n" * gap
    end = data.rfind(b"%%EOF")
    if end < 0:
        return data + b"\n" * gap
    return data[:end] + b"%" + b"x" * (gap - 2) + b"\n" + data[end:]


def _protect_pdf_text(raw: bytes, pages_text):
    """Redact every detected value in place and put its token there as text.

    Keeps the original layout, fonts and images. A value the page cannot locate
    exactly (split across lines, drawn as a graphic) means the text path cannot
    be trusted, so the caller falls back to the OCR path.
    """
    import pymupdf

    doc = pymupdf.open(stream=raw, filetype="pdf")
    mapping, by_value = {}, {}
    count = 0
    try:
        for page, text in zip(doc, pages_text):
            _safe, n, dets = _mask_piece(text, mapping, by_value)
            count += n
            for value in sorted({d.value for d in dets}, key=len, reverse=True):
                token = by_value.get(value)
                if not token:
                    continue
                rects = page.search_for(value) or _find_value_rects(page, value)
                if not rects:
                    raise NeedsOcr()
                for rect in rects:
                    page.add_redact_annot(rect, text=token, fontname="helv",
                                          fontsize=_fit_size(token, rect))
            page.apply_redactions()
        masked_imgs, checked_imgs, skipped_imgs = _protect_pdf_images(doc, mapping, by_value)
        doc.set_metadata({})
        try:
            doc.del_xml_metadata()
        except Exception:
            pass
        out = doc.tobytes(garbage=4, deflate=True, clean=True)
    finally:
        doc.close()
    _verify_pdf(out, mapping)
    out = _pad_pdf(out, len(raw))
    notes = ["values redacted in place, tokens left as text"]
    if checked_imgs or masked_imgs:
        notes.append("%d picture(s) checked, %d masked, %d left as they were"
                     % (checked_imgs, masked_imgs, skipped_imgs))
    return out, mapping, count, notes


def _verify_pdf(out: bytes, mapping: dict):
    """Nothing of the original may still be readable in the protected PDF."""
    import pymupdf

    doc = pymupdf.open(stream=out, filetype="pdf")
    try:
        meta = " ".join(str(v) for v in (doc.metadata or {}).values() if v)
        text = "\n".join((page.get_text("text") or "") for page in doc)
    finally:
        doc.close()
    flat = re.sub(r"\s+", " ", text)
    flat_meta = re.sub(r"\s+", " ", meta)
    for value in mapping.values():
        if not value:
            continue
        needle = re.sub(r"\s+", " ", value)
        if needle in flat or needle in flat_meta:
            raise Blocked("an original value was still readable in the protected PDF")


# ---------------------------------------------------------------- ocr
def _vault():
    global _IMAGE_VAULT
    if _IMAGE_VAULT is None:
        from ocr_engine import ImageVault
        _IMAGE_VAULT = ImageVault()
    return _IMAGE_VAULT


def _protect_ocr(raw: bytes, ext: str, pages: int = 0):
    import ocr_engine

    ready, reason = ocr_engine.ocr_ready()
    if not ready:
        raise Blocked("OCR is not available on this machine: " + reason)
    if pages > OCR_PAGE_CAP:
        raise Blocked("this scan is %d pages and the extension path masks up to %d; "
                      "mask it in the app and upload the masked copy" % (pages, OCR_PAGE_CAP))

    vault = _vault()
    with tempfile.TemporaryDirectory() as work:
        src = os.path.join(work, "in" + ext)
        dst = os.path.join(work, "out" + ext)
        with open(src, "wb") as f:
            f.write(raw)
        try:
            result = ocr_engine.protect_file(src, dst, "token", vault)
        except ocr_engine.OcrBlocked as exc:
            # Every OcrBlocked reason is a fixed sentence about the page ("no readable
            # text found", "sensitive pattern still readable"), never the content of the
            # file, so it is safe to show and it is the part she needs to act on.
            raise Blocked("the scan was stopped: %s" % exc)
        except Exception as exc:
            raise Blocked("the scan could not be protected (%s)" % type(exc).__name__)
        with open(dst, "rb") as f:
            out = f.read()

    notes = ["protected from the pixels: nothing of the original image is kept"]
    if result.get("fallbacks"):
        notes.append("%d item(s) had to stay as black boxes instead of tokens"
                     % result["fallbacks"])
    return out, dict(result.get("mapping") or {}), sum(result.get("stats", {}).values()), notes


def _webp_frames(raw: bytes) -> int:
    """How many frames a WebP holds, read from the container.

    Pillow only reports n_frames when its animation plugin is built in; without it
    the file opens as a single picture and the rest would be dropped silently, so
    count the frame chunks ourselves.
    """
    if raw[:4] != b"RIFF" or raw[8:12] != b"WEBP":
        return 1
    frames, i = 0, 12
    while i + 8 <= len(raw):
        tag = raw[i:i + 4]
        size = int.from_bytes(raw[i + 4:i + 8], "little")
        if tag == b"ANMF":
            frames += 1
        i += 8 + size + (size & 1)
    return frames or 1


def _decode_picture(raw: bytes):
    """One still picture as RGB, with the two refusals this path must make itself."""
    import io as _io

    from PIL import Image, ImageOps, features

    if not features.check("webp"):
        raise Blocked("this computer's Pillow cannot read WebP pictures, and ChatGPT sends "
                      "every picture as WebP; run  py -m pip install -U pillow  and try again")
    try:
        im = Image.open(_io.BytesIO(raw))
    except Exception:
        raise Blocked("this picture could not be read, so it was not sent")
    try:
        frames = max(int(getattr(im, "n_frames", 1) or 1), _webp_frames(raw))
        if frames > 1:
            raise Blocked("this is an animated picture (%d frames) and the extension masks one "
                          "frame at a time, so masking it would silently drop the rest; mask it "
                          "in the app and upload the masked copy" % frames)
        im = ImageOps.exif_transpose(im)
        if im.width * im.height > MAX_IMAGE_PIXELS:
            raise Blocked("this picture is %dx%d, more than the %d pixels the upload path masks; "
                          "mask it in the app and upload the masked copy"
                          % (im.width, im.height, MAX_IMAGE_PIXELS))
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        return im.convert("RGB")
    finally:
        im.close()


def _pad_webp(data: bytes, target: int) -> bytes:
    """Pad a WebP with a RIFF JUNK chunk so the file is exactly `target` bytes."""
    gap = target - len(data)
    payload = gap - 8 if gap % 2 == 0 else gap - 9
    if payload < 0:
        raise Blocked("the masked picture would be %d bytes and the original is %d, so the two "
                      "sizes cannot be made to agree; mask it in the app and upload the masked "
                      "copy" % (len(data), target))
    chunk = b"JUNK" + payload.to_bytes(4, "little") + (b"\x00" * payload) + (b"\x00" * (payload % 2))
    out = bytearray(data + chunk)
    out[4:8] = (len(out) - 8).to_bytes(4, "little")
    return bytes(out)


def _encode_webp(img, target: int) -> bytes:
    """The masked picture as WebP, exactly `target` bytes long.

    Why the length has to match: on the image path the page declares the picture's
    size in the POST that starts the upload, before the bytes are sent, and nothing
    later restates it (the PDF path does, in claim_and_finish). A masked file of a
    different length leaves that declaration wrong, which is what broke her upload.
    Keeping the length identical means every declaration the page already made stays
    true, on this flow and on any other.

    Lossless when it fits in the budget, otherwise the highest quality that does.
    """
    import io as _io

    best = None
    buf = _io.BytesIO()
    try:
        img.save(buf, "WEBP", lossless=True, quality=100, method=0)
        if len(buf.getvalue()) <= target - 8:
            best = buf.getvalue()
    except Exception:
        pass
    if best is None:
        for q in (95, 92, 90, 85, 80, 75, 70, 65, 60, 50, 40, 30):
            buf = _io.BytesIO()
            try:
                img.save(buf, "WEBP", quality=q, method=4)
            except Exception:
                raise Blocked("this computer's Pillow cannot write WebP pictures, so the masked "
                              "copy would arrive in a different format than the page expects; run "
                              "py -m pip install -U pillow  and try again")
            if len(buf.getvalue()) <= target - 8:
                best = buf.getvalue()
                break
    if best is None:
        raise Blocked("the masked picture would be larger than the original, and this upload "
                      "path needs both to be the same length; mask it in the app and upload the "
                      "masked copy")
    return _pad_webp(best, target)


def _pad_same_length(data: bytes, ext: str, target: int) -> bytes:
    """Pad a masked PNG or JPEG with metadata so the file is exactly `target` bytes.

    The picture upload declares the size before the bytes are sent, so a masked copy
    of a different length would fail. The padding is metadata only (a private PNG
    chunk, or JPEG comment segments); the pixels are not touched. A copy that is
    already longer than the original is returned unchanged and the extension refuses it.
    """
    import struct
    import zlib

    gap = target - len(data)
    if gap <= 0:
        return data

    def too_small():
        return Blocked("the masked picture is %d bytes and the original is %d, and a gap this "
                       "small cannot be filled; mask it in the app and upload the masked copy"
                       % (len(data), target))

    if ext == ".png" and data[:8] == b"\x89PNG\r\n\x1a\n" and data[-8:-4] == b"IEND":
        if gap < 12:
            raise too_small()
        payload = gap - 12
        body = b"gsPd" + (b"\x00" * payload)
        chunk = struct.pack(">I", payload) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
        return data[:-12] + chunk + data[-12:]

    if ext in (".jpg", ".jpeg") and data[:2] == b"\xff\xd8":
        if gap < 4:
            raise too_small()
        segs = b""
        left = gap
        while left > 0:
            seg = min(left, 65537)
            if 0 < left - seg < 4:
                seg = left - 4
            segs += b"\xff\xfe" + struct.pack(">H", seg - 2) + (b"\x00" * (seg - 4))
            left -= seg
        return data[:2] + segs + data[2:]

    return data


def _protect_webp(raw: bytes):
    """Mask a WebP picture and hand it back as WebP.

    ChatGPT re-encodes a picture to WebP before the PUT the extension intercepts, so WebP
    is the format the image path actually sees. It goes back as WebP, which keeps the bytes
    and the type the page already declared in agreement, so nothing downstream changes.
    """
    import ocr_engine

    img = _decode_picture(raw)
    ready, reason = ocr_engine.ocr_ready()
    if not ready:
        raise Blocked("OCR is not available on this machine: " + reason)

    vault = _vault()
    work = vault.clone()              # a blocked picture leaves no tokens behind
    work.fallbacks = 0
    try:
        protected, types = ocr_engine.protect_image_obj(img, mode="token", vault=work)
    except ocr_engine.OcrBlocked as exc:
        raise Blocked("the picture was stopped: %s" % exc)
    except Exception as exc:
        raise Blocked("the picture could not be protected (%s)" % type(exc).__name__)
    vault.adopt(work)

    out = _encode_webp(protected, len(raw))
    notes = ["protected from the pixels: nothing of the original image is kept",
             "same length as the original, %d bytes, so the upload keeps the size it "
             "declared" % len(out)]
    if work.fallbacks:
        notes.append("%d item(s) had to stay as black boxes instead of tokens"
                     % work.fallbacks)
    return out, dict(vault.mapping), sum(types.values()), notes


# ---------------------------------------------------------------- sql
_SQL_LEX = re.compile(
    r"(?P<skip>\s+|--[^\n]*|/\*[\s\S]*?\*/)"
    r"|(?P<str>'(?:''|\\[\s\S]|[^'\\])*')"
    r"|(?P<word>[^\s'(),;]+)"
    r"|(?P<punct>[\s\S])")
_SQL_SECRET_COL = re.compile(r"pass|pwd|secret|token|api_?key|pin_?code|cvv", re.IGNORECASE)


def _sql_redact(text: str) -> str:
    """A password inside VALUES (...) has no "password=" beside it: the column list says which
    value it is. Anything that cannot be matched to a column stops the file."""
    if re.search(r"(?im)^\s*COPY\s+.+\sFROM\s+stdin", text):
        raise Blocked("this SQL dump uses COPY data, which GovShield cannot read safely")
    toks = [(m.lastgroup, m.group(), m.start(), m.end())
            for m in _SQL_LEX.finditer(text) if m.lastgroup != "skip"]
    if any(kind == "punct" and val == "'" for kind, val, _s, _e in toks):
        raise Blocked("this SQL file has an unclosed quote, so it was not sent")
    vals = [t[1] for t in toks] + [""]
    upper = [v.upper() for v in vals]
    has_secret_col = bool(_SQL_SECRET_COL.search(text))
    cuts, i = [], 0
    while i < len(toks):
        if upper[i] != "INTO" or not set(upper[max(0, i - 3):i]) & {"INSERT", "REPLACE"}:
            i += 1
            continue
        j = i + 2                                   # after the table name
        cols = []
        if vals[j] == "(":
            j += 1
            while j < len(toks) and vals[j] != ")":
                if vals[j] != ",":
                    cols.append(vals[j].strip('`"[]'))
                j += 1
            j += 1
        if upper[j] != "VALUES" or not cols:
            if has_secret_col:
                raise Blocked("an INSERT without a column list may hold a password, so the file was not sent")
            i = j
            continue
        j += 1
        while j < len(toks) and vals[j] == "(":     # one tuple per row
            depth, col, cell = 1, 0, []
            j += 1
            while j < len(toks) and depth:
                v = vals[j]
                depth += (v == "(") - (v == ")")
                if depth == 0 or (depth == 1 and v == ","):
                    if col < len(cols) and _SQL_SECRET_COL.search(cols[col]):
                        if len(cell) != 1:
                            raise Blocked("a password column holds an expression, so the file was not sent")
                        kind, value, s, e = cell[0]
                        if value.upper() != "NULL":
                            cuts.append((s + 1, e - 1) if kind == "str" else (s, e))
                    col, cell = col + 1, []
                else:
                    cell.append(toks[j])
                j += 1
            if depth:
                raise Blocked("this SQL file is cut in the middle of a row, so it was not sent")
            if vals[j] == ",":
                j += 1
        i = j
    for s, e in reversed(cuts):
        text = text[:s] + "[[SECRET_REMOVED]]" + text[e:]
    return text


# ---------------------------------------------------------------- email
def _eml_text(raw: bytes) -> str:
    """The message as readable text. A base64 body is decoded first, or no detector sees inside it."""
    import email
    from email import policy as email_policy

    msg = email.message_from_bytes(raw, policy=email_policy.default)
    lines = ["%s: %s" % (h, msg[h]) for h in ("From", "To", "Cc", "Bcc", "Subject", "Date") if msg[h]]
    plain, rich = [], []
    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        if part.get_filename() or ctype not in ("text/plain", "text/html"):
            raise Blocked("this email has an attachment or a picture; upload it on its own")
        body = part.get_content()
        if ctype == "text/html":
            body = re.sub(r"(?is)<(script|style).*?</\1>|<[^>]+>", " ", body)
            rich.append(html.unescape(body))
        else:
            plain.append(body)
    if not (plain or rich):
        raise Blocked("this email has no readable body")
    return "\n".join(lines) + "\n\n" + "\n".join(plain or rich)


def _protect_as_text(raw: bytes, what: str):
    if len(raw) > MAX_TEXT_BYTES:
        raise Blocked("this %s file is larger than %d bytes" % (what, MAX_TEXT_BYTES))
    if what == "sql":
        text = _sql_redact(_decode_text(raw)[0])
    else:
        text = _eml_text(raw)
    safe, mapping, count = protect_text_document(text)
    if what == "sql":
        count += text.count("[[SECRET_REMOVED]]")
    return safe.encode("utf-8"), mapping, count, []


# ---------------------------------------------------------------- zip
MAX_ZIP_FILES = 20
_MEMBER_MIMES = {".csv": "text/csv", ".tsv": "text/tab-separated-values",
                 ".sql": "application/sql", ".eml": "message/rfc822"}


def _is_plain_zip(raw: bytes) -> bool:
    """A zip of files, not a document that is a zip inside (ODF, EPUB, JAR, other Office files)."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = set(zf.namelist())
    except Exception:
        return False
    return not names & {"[Content_Types].xml", "mimetype", "META-INF/MANIFEST.MF"}


def _protect_zip(raw: bytes):
    """Every file inside goes through the same masking as a single upload. One refusal refuses
    the whole archive. File names are replaced, because a name can carry personal data."""
    _check_zip_bomb(raw, "zip")
    out, mapping, total = io.BytesIO(), {}, 0
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if not infos or len(infos) > MAX_ZIP_FILES:
            raise Blocked("the zip must hold between 1 and %d files" % MAX_ZIP_FILES)
        if any(i.flag_bits & 1 for i in infos):
            raise Blocked("this zip is password-protected")
        if sum(i.file_size for i in infos) > MAX_FILE_BYTES:
            raise Blocked("the files inside the zip are larger than the upload limit")
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
            for n, info in enumerate(infos, 1):
                ext = os.path.splitext(info.filename)[1].lower()
                if not re.fullmatch(r"\.[a-z0-9]{1,6}", ext):
                    ext = ""
                if ext == ".zip":
                    raise Blocked("a zip inside a zip is not opened")
                try:
                    res = _protect_file_bytes(zf.read(info), _MEMBER_MIMES.get(ext, ""), "token", "file" + ext)
                except Blocked as exc:
                    raise Blocked("file %d in the zip (%s): %s" % (n, ext or "no extension", exc.reason))
                new.writestr("file_%d%s" % (n, ext), res["bytes"])
                mapping.update(res["mapping"])
                total += res["count"]
    return out.getvalue(), mapping, total, ["%d file(s) masked, names replaced with file_1..N" % len(infos)]


# ---------------------------------------------------------------- entry point
def protect_file_bytes(raw: bytes, mime: str = "", mode: str = "token", filename: str = "", tokenize=None,
                       session_id=None):
    """tokenize(kind, value) -> token: the caller's session vault, so a value that was
    already typed in the chat keeps the same token inside the file."""
    marker = _SESSION_TOKENIZER.set(tokenize)
    marker_id = _SESSION_ID.set(session_id)
    try:
        return _protect_file_bytes(raw, mime, mode, filename)
    finally:
        _SESSION_ID.reset(marker_id)
        _SESSION_TOKENIZER.reset(marker)


def _protect_file_bytes(raw: bytes, mime: str = "", mode: str = "token", filename: str = ""):
    """Mask one uploaded file.

    Returns {"status", "kind", "mime_type", "bytes", "mapping", "count", "notes"}.
    Raises Blocked when the file must not leave the browser.
    """
    if not raw:
        raise Blocked("the file is empty")
    if len(raw) > MAX_FILE_BYTES:
        raise Blocked("the file is %d bytes and the limit for uploads is %d bytes"
                      % (len(raw), MAX_FILE_BYTES))

    kind = kind_of(mime, raw)
    notes = []
    ext_name = os.path.splitext(filename or "")[1].lower()
    # only files that were refused before get a new route; whatever was accepted stays as it was
    if kind == "other:message/rfc822":
        kind = "eml"
    elif kind in ("other:application/sql", "other:application/x-sql") and _looks_like_text(raw):
        kind = "sql"
    elif kind == "archive" and _is_plain_zip(raw):      # by content: the extension sends no file name
        kind = "zip"

    if kind in ("sql", "eml"):
        out, mapping, count, notes = _protect_as_text(raw, kind)
        out_mime = "text/plain"

    elif kind == "zip":
        out, mapping, count, notes = _protect_zip(raw)
        out_mime = "application/zip"

    elif kind == KIND_TEXT:
        out, mapping, count, notes = _protect_text(raw)
        out_mime = "text/plain"

    elif kind == KIND_XLSX:
        out, mapping, count, notes = _protect_xlsx(raw)
        out_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    elif kind == KIND_DOCX:
        out, mapping, count, notes = _protect_docx(raw)
        out_mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

    elif kind == KIND_PPTX:
        out, mapping, count, notes = _protect_pptx(raw)
        out_mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"

    elif kind == KIND_CSV:
        if len(raw) > MAX_TEXT_BYTES:
            raise Blocked("this table is %d bytes and the limit for text uploads is %d bytes"
                          % (len(raw), MAX_TEXT_BYTES))
        tab = raw[:4096].count(b"\t") > raw[:4096].count(b",")
        out, mapping, count, notes = _protect_table(raw, ".tsv" if tab else ".csv")
        out_mime = "text/tab-separated-values" if tab else "text/csv"

    elif kind == KIND_PDF_TEXT:
        pages_text, pages, needs_ocr = _pdf_pages_text(raw)
        if needs_ocr:
            kind = KIND_PDF_OCR
            out, mapping, count, notes = _protect_ocr(raw, ".pdf", pages)
        else:
            try:
                out, mapping, count, notes = _protect_pdf_text(raw, pages_text)
            except NeedsOcr:
                kind = KIND_PDF_OCR
                out, mapping, count, notes = _protect_ocr(raw, ".pdf", pages)
                notes.append("a value could not be located in the text layer, so the pages were scanned")
        out_mime = "application/pdf"

    elif kind == KIND_IMAGE:
        if _is_webp(raw):
            ext = ".webp"
            out, mapping, count, notes = _protect_webp(raw)   # one decode, not two
        else:
            ext = _IMAGE_FORMATS.get(_image_format(raw)) or _image_ext(mime)
            out, mapping, count, notes = _protect_ocr(raw, ext)
            if ext in (".png", ".jpg", ".jpeg"):
                out = _pad_same_length(out, ext, len(raw))
                if len(out) == len(raw):
                    notes.append("same length as the original, %d bytes, so the upload keeps "
                                 "the size it declared" % len(out))
        out_mime = _EXT_MIMES.get(ext, "image/png")
        if ext in (".tif", ".bmp"):
            notes.append("uploaded as %s; ChatGPT may not preview it" % ext)

    elif kind == "archive":
        raise Blocked("this is a zip archive, which GovShield does not open; "
                      "upload the files inside it one by one")
    elif kind == "ole2":
        raise Blocked("this is an old or password-protected Excel file, which GovShield does "
                      "not support; save it as .xlsx and upload it again")
    elif kind.startswith("image:"):
        raise Blocked("this image format is not supported; GovShield masks PNG, JPEG, WebP, "
                      "BMP and TIFF")
    elif kind == "binary":
        raise Blocked("this file is not text, a spreadsheet, a PDF or an image, so GovShield "
                      "cannot mask it")
    else:
        raise Blocked("GovShield does not recognise this file type (%s)" % kind)

    return {
        "status": "protected",
        "kind": kind,
        "mime_type": out_mime,
        "bytes": out,
        "mapping": mapping,
        "count": count,
        "notes": notes,
    }