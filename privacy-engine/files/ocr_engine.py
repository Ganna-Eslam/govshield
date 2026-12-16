"""
OCR protection for images and scanned PDFs.

Flow (per image / page):
  1. Normalise the image (EXIF rotation, size limits).
  2. OCR with Tesseract (ara+eng), two passes with different preprocessing.
  3. Run the SAME detection used for text/CSV/XLSX on the recognised text.
  4. Map each detection back to word boxes and paint them over (irreversible).
     Words recognised with low confidence are painted too (fail-closed).
  5. Re-encode the pixels from scratch (drops EXIF / metadata) and re-OCR the
     result. If anything sensitive can still be read, the file is blocked.

Anything that cannot be completed or verified raises OcrBlocked, and no output
file is left behind. Nothing here ever logs or returns recognised text.

Two modes:
  redact (default)  black boxes, irreversible, no mapping. Safest.
  token             each sensitive item is replaced by a short token such as
                    [[PERSON_1]] drawn on a white box. The token -> value mapping
                    is returned to the caller (kept local, saved encrypted by
                    file_masker). It restores the AI's TEXT reply, not the image.
                    Anything that cannot be tokenised safely falls back to a black box.
"""
import copy
import io
import os
import re
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont, ImageOps

_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)

from file_masker import _resolve, find_addresses  # noqa: E402
from detect import detect  # noqa: E402
import ocr_rules  # noqa: E402
import ocr_ink  # noqa: E402
from ocr_rules import NEVER_TOKEN, TOKENIZABLE, ocr_fix, extra_detections  # noqa: E402
from ocr_rules import value_ok as _value_ok  # noqa: E402

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
PDF_EXTS = {".pdf"}
OCR_EXTS = IMAGE_EXTS | PDF_EXTS

LANGS = os.environ.get("GOVSHIELD_OCR_LANGS", "ara+eng")
MIN_WORD_CONF = float(os.environ.get("GOVSHIELD_OCR_MIN_CONF", "50"))       # below: paint anyway
MIN_PAGE_CONF = float(os.environ.get("GOVSHIELD_OCR_MIN_PAGE_CONF", "40"))  # below: block page
MAX_PIXELS = int(os.environ.get("GOVSHIELD_OCR_MAX_PIXELS", str(40_000_000)))
MAX_PAGES = int(os.environ.get("GOVSHIELD_OCR_MAX_PAGES", "30"))
TIMEOUT = int(os.environ.get("GOVSHIELD_OCR_TIMEOUT", "90"))                # seconds per OCR call
PDF_DPI = int(os.environ.get("GOVSHIELD_OCR_PDF_DPI", "250"))
ALLOW_NO_TEXT = os.environ.get("GOVSHIELD_OCR_ALLOW_NO_TEXT", "0") == "1"
REPAIR_ROUNDS = int(os.environ.get("GOVSHIELD_OCR_REPAIR_ROUNDS", "2"))
TOKEN_MIN_CONF = float(os.environ.get("GOVSHIELD_OCR_TOKEN_MIN_CONF", "60"))  # below: black box, no token
MIN_TOKEN_FONT = int(os.environ.get("GOVSHIELD_OCR_TOKEN_MIN_FONT", "13"))    # px, smaller is not legible
PASSES = ("gray_psm3", "binary_psm6")
MODES = ("redact", "token")

Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class OcrBlocked(Exception):
    """Protection could not be completed or verified. Reason contains no content."""


@dataclass
class Word:
    text: str
    left: int
    top: int
    width: int
    height: int
    conf: float
    start: int = 0   # character span inside the page text
    end: int = 0
    line: int = 0    # index of the OCR line this word belongs to


# ---------------------------------------------------------------- setup
def _configure():
    import pytesseract
    cmd = os.environ.get("GOVSHIELD_TESSERACT_CMD")
    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd
    tessdata = os.environ.get("GOVSHIELD_TESSDATA")
    if tessdata:
        os.environ["TESSDATA_PREFIX"] = tessdata
    return pytesseract


def ocr_ready():
    """(ok, reason). Used by the service /ready check and by the tests."""
    try:
        pt = _configure()
        have = set(pt.get_languages(config=""))
    except Exception:
        return False, "tesseract not available"
    missing = [l for l in LANGS.split("+") if l not in have]
    if missing:
        return False, f"missing OCR language data: {','.join(missing)}"
    return True, "ok"


# ---------------------------------------------------------------- image handling
def _load_image(path):
    try:
        with Image.open(path) as im:
            im.verify()
        im = Image.open(path)
        if getattr(im, "n_frames", 1) > 1:
            raise OcrBlocked("multi-frame image not supported")
        im = ImageOps.exif_transpose(im)
        if im.width * im.height > MAX_PIXELS:
            raise OcrBlocked("image too large")
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        return im.convert("RGB")
    except OcrBlocked:
        raise
    except Image.DecompressionBombError:
        raise OcrBlocked("image too large")
    except Exception:
        raise OcrBlocked("unreadable or corrupt image")


def _prepare(img, kind):
    """Returns (image for OCR, scale factor to original coordinates)."""
    g = ImageOps.autocontrast(img.convert("L"))
    longest = max(g.size)
    scale = 1.0
    # Upscaling buys legibility on a small picture, and costs Tesseract time in
    # proportion to the pixels it adds. Measured on a 1240x780 ID card: upscaling it
    # to 1999x1258 changed nothing it read (same three tokens, same black boxes) and
    # made each of the four OCR calls about twice as slow. So only a genuinely small
    # picture gets the boost.
    if longest < 1200:
        scale = min(3.0, 1200 / longest)
    elif longest > 5000:
        scale = 5000 / longest
    if scale != 1.0:
        g = g.resize((max(1, int(g.width * scale)), max(1, int(g.height * scale))), Image.LANCZOS)
    if kind.startswith("binary"):
        mean = sum(i * c for i, c in enumerate(g.histogram())) / max(1, g.width * g.height)
        g = g.point(lambda p, t=mean * 0.9: 255 if p > t else 0)
    return g, scale


def _ocr_words(img, kind):
    pt = _configure()
    prepared, scale = _prepare(img, kind)
    psm = 6 if kind.endswith("psm6") else 3
    try:
        data = pt.image_to_data(prepared, lang=LANGS, config=f"--psm {psm}",
                                output_type=pt.Output.DICT, timeout=TIMEOUT)
    except Exception:
        raise OcrBlocked("OCR failed or timed out")
    words, lines = [], {}
    for i, txt in enumerate(data["text"]):
        txt = (txt or "").strip()
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if not txt or conf < 0:
            continue
        w = Word(txt, int(data["left"][i] / scale), int(data["top"][i] / scale),
                 max(1, int(data["width"][i] / scale)), max(1, int(data["height"][i] / scale)), conf)
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        w.line = hash(key) & 0xFFFFFFF
        lines.setdefault(key, []).append(w)
        words.append(w)
    return list(lines.values())


def _build_text(lines):
    """Join words into page text and remember each word's character span."""
    parts, pos = [], 0
    for ln in lines:
        for j, w in enumerate(ln):
            if j:
                parts.append(" ")
                pos += 1
            w.start, w.end = pos, pos + len(w.text)
            parts.append(w.text)
            pos = w.end
        parts.append("\n")
        pos += 1
    return "".join(parts)


@dataclass
class Entity:
    type: str
    value: str
    words: list


def _analyze(lines):
    """-> (entities, low_conf_words, types Counter, mean confidence, word count)."""
    text = _build_text(lines)
    words = [w for ln in lines for w in ln]
    if not words:
        return [], [], Counter(), 0.0, 0
    fixed = ocr_fix(text)                      # R1: O->0, l->1 ... inside mostly-numeric runs
    found = detect(text) + (detect(fixed) if fixed != text else []) + find_addresses(text)
    dets = _resolve(found, text)
    for d in dets:
        d.value = text[d.start:d.end]          # keep what was actually read, not the corrected text
    dets += extra_detections(fixed, text, dets)  # R2/R3: long numbers, IBAN-shaped text
    entities, types, flagged = [], Counter(), set()
    for d in dets:
        types[d.type] += 1
        idx = [i for i, w in enumerate(words) if w.start < d.end and w.end > d.start]
        if idx:
            flagged.update(idx)
            entities.append(Entity(d.type, d.value, [words[i] for i in idx]))
    low = []
    for i, w in enumerate(words):
        if i not in flagged and w.conf < MIN_WORD_CONF:
            low.append(w)
            types["LOW_CONFIDENCE"] += 1
    mean_conf = sum(w.conf for w in words) / len(words)
    return entities, low, types, mean_conf, len(words)


def _paint(img, boxes):
    out = img.copy()
    draw = ImageDraw.Draw(out)
    for w in boxes:
        pad = max(3, int(w.height * 0.2))
        draw.rectangle([w.left - pad, w.top - pad, w.left + w.width + pad, w.top + w.height + pad],
                       fill=(0, 0, 0))
    return out


def _clean_copy(img):
    """New image object built from pixels only, so no EXIF / info survives."""
    clean = Image.new("RGB", img.size)
    clean.putdata(list(img.getdata()))
    return clean


# ---------------------------------------------------------------- is the value trustworthy?
# A token stores the value the OCR READ, so it is only given when the value passes its structure
# check (ocr_rules.value_ok) and both OCR passes read the same value at the same place.
# Everything else stays a black box with no mapping entry.
def _ent_rect(ent):
    return (min(w.left for w in ent.words), min(w.top for w in ent.words),
            max(w.left + w.width for w in ent.words), max(w.top + w.height for w in ent.words))


def _agreed(ent, others):
    """Another OCR pass found the same type and the same value at (about) the same place."""
    a = _ent_rect(ent)
    area_a = max(1, (a[2] - a[0]) * (a[3] - a[1]))
    key = _norm(ent.value)
    for o in others:
        if o.type != ent.type or _norm(o.value) != key:
            continue
        b = _ent_rect(o)
        ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
        iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
        if ix * iy >= 0.3 * min(area_a, max(1, (b[2] - b[0]) * (b[3] - b[1]))):
            return True
    return False


# ---------------------------------------------------------------- token mode
class ImageVault:
    """Same (type, value) -> same token, numbered per type: [[PERSON_1]], [[PHONE_1]]...
    Keep one vault per session so numbers never repeat across images. Mapping stays local."""

    def __init__(self):
        self.mapping = {}
        self._by = {}
        self._n = Counter()
        self.fallbacks = 0     # items that had to stay as black boxes in the last call

    @staticmethod
    def _key(etype, value):
        return etype, " ".join(value.split())

    def peek(self, etype, value):
        k = self._key(etype, value)
        return self._by.get(k) or f"[[{etype}_{self._n[etype] + 1}]]"

    def token_for(self, etype, value):
        k = self._key(etype, value)
        if k not in self._by:
            self._n[etype] += 1
            tok = f"[[{etype}_{self._n[etype]}]]"
            self._by[k] = tok
            self.mapping[tok] = value
        return self._by[k]

    def correct(self, token, new_value):
        """The user checked the image and fixed the value the OCR read."""
        if token not in self.mapping:
            raise KeyError(token)
        etype = token[2:token.rindex("_")]
        for k, t in list(self._by.items()):
            if t == token:
                del self._by[k]
        self.mapping[token] = new_value
        self._by[self._key(etype, new_value)] = token

    def clone(self):
        return copy.deepcopy(self)

    def adopt(self, other):
        self.__dict__.update(copy.deepcopy(other.__dict__))


_FONT_CACHE = {}


def _font(size):
    """A real TrueType font if any is available, else None (then no tokens are drawn)."""
    if size in _FONT_CACHE:
        return _FONT_CACHE[size]
    names = [os.environ.get("GOVSHIELD_TOKEN_FONT", ""), "arial.ttf", "DejaVuSans.ttf",
             "LiberationSans-Regular.ttf", "C:/Windows/Fonts/arial.ttf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    f = None
    for n in names:
        if not n:
            continue
        try:
            f = ImageFont.truetype(n, size)
            break
        except OSError:
            continue
    if f is None:
        try:
            f = ImageFont.load_default(size=size)
        except TypeError:
            f = None
    _FONT_CACHE[size] = f
    return f


def _has_arabic(text):
    return any("\u0600" <= c <= "\u06FF" for c in text)


def _hit(r1, r2):
    return r1[0] < r2[2] and r1[2] > r2[0] and r1[1] < r2[3] and r1[3] > r2[1]


def _word_rect(w):
    return (w.left, w.top, w.left + w.width, w.top + w.height)


def _plan_token(ent, tok, size, others, placed, extra=()):
    """Choose a rectangle and font so the token is legible. None -> use a black box."""
    W_img, H_img = size
    ws = list(ent.words) + list(extra)
    h = max(w.height for w in ws)
    pad = max(3, int(h * 0.2))
    l = max(0, min(w.left for w in ws) - pad)
    t = max(0, min(w.top for w in ws) - pad)
    r = min(W_img, max(w.left + w.width for w in ws) + pad)
    b = min(H_img, max(w.top + w.height for w in ws) + pad)
    H, W, margin = b - t, r - l, 4
    start = max(MIN_TOKEN_FONT, min(int(H * 0.7), 60))
    for fs in range(start, MIN_TOKEN_FONT - 1, -1):          # 1) shrink the font to fit
        f = _font(fs)
        if f is None:
            return None
        if f.getlength(tok) + 2 * margin <= W:
            return (l, t, r, b), f
    f = _font(max(MIN_TOKEN_FONT, min(int(H * 0.6), 40)))     # 2) widen into free space
    if f is None:
        return None
    extra = int(f.getlength(tok) + 2 * margin - W) + 1
    mine = {id(w) for w in ws}
    free = [_word_rect(w) for w in others if id(w) not in mine] + list(placed)
    order = ("left", "right") if _has_arabic(ent.value) else ("right", "left")
    for side in order:
        rect = (l - extra, t, r, b) if side == "left" else (l, t, r + extra, b)
        if rect[0] < 0 or rect[2] > W_img:
            continue
        if any(_hit(rect, o) for o in free):
            continue
        return rect, f
    return None


TOKEN_MIN_WORD_CONF = float(os.environ.get("GOVSHIELD_OCR_TOKEN_MIN_WORD_CONF", "30"))


def _conf_ok(ent):
    """Confidence needed for a reversible token. Values that check themselves (NID, phone, IBAN...)
    need every word >= TOKEN_MIN_CONF. A name or an address has no check, but Arabic text often has
    one weak word inside an otherwise well-read line, so it is judged on the AVERAGE of its words
    (>= TOKEN_MIN_CONF) with no word below TOKEN_MIN_WORD_CONF, and it still needs the two-pass
    agreement on place and type. The token holds what the OCR read; `review` lets a person check it."""
    confs = [w.conf for w in ent.words]
    if ent.type in AGREE_ON_TYPE:
        return (sum(confs) / len(confs) >= TOKEN_MIN_CONF) and min(confs) >= TOKEN_MIN_WORD_CONF
    return min(confs) >= TOKEN_MIN_CONF


def _render_token_page(img, entities, black_words, all_words, vault, trusted=None):
    """Black boxes first, then tokens on white boxes. Returns (image, tokens placed)."""
    ordered = sorted(entities, key=lambda e: (min(w.top for w in e.words), min(w.left for w in e.words)))
    # a box from the other OCR pass that sits on the same item is merged into the token box,
    # so no black sliver is left next to it; it still gets covered, just by the token box
    absorbed, extras = set(), {}
    for ent in ordered:
        u = (min(w.left for w in ent.words), min(w.top for w in ent.words),
             max(w.left + w.width for w in ent.words), max(w.top + w.height for w in ent.words))
        extras[id(ent)] = []
        for w in black_words:
            r = _word_rect(w)
            ix = max(0, min(u[2], r[2]) - max(u[0], r[0]))
            iy = max(0, min(u[3], r[3]) - max(u[1], r[1]))
            if ix * iy >= 0.3 * (w.width * w.height):
                extras[id(ent)].append(w)
    out = img.copy()
    draw = ImageDraw.Draw(out)
    placed, count, plans = [], 0, []
    for ent in ordered:
        ok = (ent.type not in NEVER_TOKEN
              and (trusted is None or id(ent) in trusted)
              and len({w.line for w in ent.words}) == 1
              and _conf_ok(ent))
        plan = (_plan_token(ent, vault.peek(ent.type, ent.value), img.size, all_words, placed, extras[id(ent)])
                if ok else None)
        if plan is None:
            vault.fallbacks += 1                  # cannot tokenise safely -> irreversible black box
            continue
        plans.append((ent, plan))
        placed.append(plan[0])
        for w in extras[id(ent)]:
            absorbed.add(id(w))
    boxes = [w for w in black_words if id(w) not in absorbed]
    done = {id(e) for e, _ in plans}
    boxes += [w for e in ordered if id(e) not in done for w in e.words]
    out = _paint(img, boxes)
    draw = ImageDraw.Draw(out)
    count, placements = 0, []
    for ent, plan in plans:
        tok = vault.token_for(ent.type, ent.value)
        rect, f = plan
        draw.rectangle(rect, fill=(255, 255, 255), outline=(0, 0, 0), width=2)
        draw.text(((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2), tok, font=f, fill=(0, 0, 0), anchor="mm")
        count += 1
        u = _ent_rect(ent)
        pad = 6
        placements.append({"token": tok, "type": ent.type, "value": ent.value, "rect": rect,
                           "box": (max(0, u[0] - pad), max(0, u[1] - pad),
                                   min(img.width, u[2] + pad), min(img.height, u[3] + pad))})
    return out, placements


def _leftover(text):
    """Anything sensitive still readable? Same rules as protection, including the OCR rules."""
    fixed = ocr_fix(text)
    found = detect(text) + (detect(fixed) if fixed != text else []) + find_addresses(text)
    return bool(found or extra_detections(fixed, text, []))


def _norm(s):
    return re.sub(r"[\W_]+", "", s.lower())



# Types whose value carries a check of its own (checksum, length, structure), so a misread would
# fail the check and never reach a token. These are trusted from a single OCR pass.
SELF_CHECKING = {"NID", "PHONE", "LANDLINE", "EMAIL", "IBAN"}
# No check of their own: these need the other pass to have found the SAME TYPE in the same place.
# A decorative card font makes the two passes read the words differently while both still see a
# person or an address there.
AGREE_ON_TYPE = {"ADDRESS", "PERSON"}


def _trusted_without_agreement(ent, others):
    """May this item be given a reversible token? Two passes reading the same string is the
    strongest signal, but not the only one: a value that validates itself does not need a second
    opinion, and a name or an address needs agreement on the place and the type, not the spelling."""
    if _agreed(ent, others):
        return True
    if ent.type in SELF_CHECKING:
        return True
    if ent.type in AGREE_ON_TYPE:
        a = _ent_rect(ent)
        area_a = max(1, (a[2] - a[0]) * (a[3] - a[1]))
        for o in others:
            if o.type != ent.type:
                continue
            b = _ent_rect(o)
            ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
            iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
            if ix * iy >= 0.3 * min(area_a, max(1, (b[2] - b[0]) * (b[3] - b[1]))):
                return True
    return False


def _deskew(img):
    """Straighten a slightly rotated photo/scan (|angle| 0.4..8 degrees). Tilted lines make the OCR
    guess and make the unread-ink cover merge many lines into one huge box. Pure PIL+numpy."""
    if os.environ.get("GOVSHIELD_OCR_DESKEW", "1") == "0":
        return img
    try:
        import numpy as np
        g = img.convert("L")
        s = 900.0 / max(g.size)
        if s < 1:
            g = g.resize((max(1, int(g.width * s)), max(1, int(g.height * s))))
        a = np.asarray(g, dtype=np.float32)
        ink = (a < min(float(a.mean()) - 25.0, 170.0))
        if ink.mean() < 0.003 or ink.mean() > 0.5:
            return img
        small = Image.fromarray((ink * 255).astype("uint8"))
        best_a, best_s = 0.0, -1.0
        for step in range(-24, 25):             # -6..+6 degrees, 0.25 steps
            ang = step * 0.25
            r = np.asarray(small.rotate(ang, resample=Image.BILINEAR), dtype=np.float32)
            sc = float(np.var(r.sum(axis=1)))
            if sc > best_s:
                best_a, best_s = ang, sc
        if abs(best_a) < 0.4:
            return img
        return img.rotate(best_a, resample=Image.BICUBIC, expand=False, fillcolor=(255, 255, 255))
    except Exception:
        return img


def _confirmed_low(passes):
    """Low-confidence words per pass, minus the ones another pass read confidently (>= MIN_WORD_CONF)
    at the same place: that ink WAS read. Entities are painted separately, so nothing sensitive is
    left; ink that no pass read at all is still covered here and by ocr_ink."""
    if os.environ.get("GOVSHIELD_OCR_LOWCONF_DEDUP", "1") == "0":
        return [list(low) for _l, _e, low in passes]
    good = [(_word_rect(w)) for lines, _e, _l in passes for ln in lines for w in ln
            if w.conf >= MIN_WORD_CONF and w.text.strip()]
    def read_elsewhere(w):
        x0, y0, x1, y1 = _word_rect(w)
        area = max(1.0, (x1 - x0) * (y1 - y0))
        cov, inside = 0.0, 0
        for r in good:
            ix = max(0.0, min(x1, r[2]) - max(x0, r[0]))
            iy = max(0.0, min(y1, r[3]) - max(y0, r[1]))
            cov += ix * iy
            cx, cy = (r[0] + r[2]) / 2.0, (r[1] + r[3]) / 2.0
            if x0 <= cx <= x1 and y0 <= cy <= y1:
                inside += 1
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        centre = any(r[0] <= cx <= r[2] and r[1] <= cy <= r[3] for r in good)
        # a wide junk box (a whole table row read as one word) is 'read' when good words sit inside it
        return centre or inside >= 2 or cov >= 0.3 * area
    return [[w for w in low if not read_elsewhere(w)] for _l, _e, low in passes]


def _protect_image_core(img, mode="redact", vault=None, review=None, max_unread=None):
    """Protect one PIL image. Returns (protected image, Counter of types).
    In token mode `vault` collects the token -> value mapping; if `review` is a list, a crop of the
    ORIGINAL pixels of every tokenised item is appended (in memory only) so a person can check
    what the OCR read."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    if mode == "token" and vault is None:
        raise ValueError("token mode needs a vault")
    img = _deskew(img)
    passes, types = [], Counter()
    total_words, best_conf = 0, 0.0
    for kind in PASSES:
        lines = _ocr_words(img, kind)
        ents, low, t, mean_conf, n = _analyze(lines)
        passes.append((lines, ents, low))
        total_words = max(total_words, n)
        best_conf = max(best_conf, mean_conf)
        for k, v in t.items():
            types[k] = max(types[k], v)   # same item seen by both passes counts once
    if total_words == 0:
        if ALLOW_NO_TEXT:
            return _clean_copy(img), types
        raise OcrBlocked("no readable text found (cannot verify)")
    if best_conf < MIN_PAGE_CONF:
        raise OcrBlocked("text too unclear to verify")

    # text-like ink that no OCR pass read: cover it (we cannot know what it says)
    read_words = [w for lines, _e, _l in passes for ln in lines for w in ln]
    found = ocr_ink.find_unread(img, read_words, max_unread)
    if found is None:
        raise OcrBlocked("too much unreadable content (cannot verify)")
    if found and ocr_ink.MODE == "block":
        raise OcrBlocked("text-like content the OCR could not read")
    unread = [Word("", l, t, w, h, 0.0) for l, t, w, h in found]
    if unread:
        types["UNREAD_TEXT"] += len(unread)

    originals = set()
    low_eff = _confirmed_low(passes)
    if mode == "redact":
        boxes = list(unread)
        for (_, ents, _low), low in zip(passes, low_eff):
            boxes += [w for e in ents for w in e.words] + low
        protected = _clean_copy(_paint(img, boxes))
        verify_img = protected
    else:
        # first pass decides the tokens; whatever the other pass found extra is a black box
        lines0, ents0, low0 = passes[0]
        black = list(low_eff[0]) + unread
        for (_, ents, _low), low in zip(passes[1:], low_eff[1:]):
            black += [w for e in ents for w in e.words] + low
        all_words = [w for ln in lines0 for w in ln]
        others = [e for _, ents, _low in passes[1:] for e in ents]
        trusted = {id(e) for e in ents0
                   if _value_ok(e) and _trusted_without_agreement(e, others)}
        rendered, placements = _render_token_page(img, ents0, black, all_words, vault, trusted)
        if review is not None:
            import io as _io
            for pl in placements:
                buf = _io.BytesIO()
                img.crop(pl["box"]).save(buf, "PNG")
                review.append({"token": pl["token"], "type": pl["type"], "crop": buf.getvalue()})
        protected = _clean_copy(rendered)
        verify_img = protected.copy()
        vd = ImageDraw.Draw(verify_img)
        for pl in placements:                       # the token text is ours; reading it back only adds noise
            r_ = pl["rect"]
            vd.rectangle([r_[0] - 2, r_[1] - 2, r_[2] + 2, r_[3] + 2], fill=(255, 255, 255))
        for _, ents, _low in passes:
            for e in ents:
                v = _norm(e.value)
                if len(v) >= 5:
                    originals.add(v)

    # verification: read the result again, nothing sensitive may remain. If something is still
    # readable (a second read can group the words differently), cover exactly those words and
    # check again; only black boxes are ever added, and the page is refused if anything is left
    # after the last round or if the leftover cannot be located.
    for attempt in range(REPAIR_ROUNDS + 1):
        repair = []
        reason = None
        for kind in PASSES:
            lines = _ocr_words(verify_img, kind)
            text = _build_text(lines)
            if _leftover(text):
                reason = reason or "sensitive pattern still readable after protection"
                ents, _low, _t, _c, _n = _analyze(lines)
                repair += [w for e in ents for w in e.words]
            elif originals and any(v in _norm(text) for v in originals):
                reason = reason or "an original value is still readable after protection"
        if reason is None:
            break
        if attempt == REPAIR_ROUNDS or not repair:
            raise OcrBlocked(reason)
        protected = _clean_copy(_paint(protected, repair))
        verify_img = _clean_copy(_paint(verify_img, repair))
        types["REPAIRED"] += len(repair)
    return protected, types


# Pages refused for these reasons are tried again on a cleaned copy (see id_card.py).
_RETRY_REASONS = ("too much unreadable content (cannot verify)", "text too unclear to verify",
                  "sensitive pattern still readable after protection",
                  "an original value is still readable after protection",
                  "no readable text found (cannot verify)")


def protect_image_obj(img, mode="redact", vault=None, review=None):
    """Protect one PIL image (see _protect_image_core). ID cards and other pictures with patterns,
    noise or a portrait are cleaned first (id_card.clean_card): in "auto" mode only when the plain
    picture is refused, so ordinary pictures are never touched. The cleaned copy is what is read,
    masked and returned; the original background and portrait never leave. A failed attempt leaves
    nothing in the vault or in `review`."""
    import id_card
    if id_card.MODE == "off":
        return _protect_image_core(img, mode, vault, review)

    def attempt(image, max_unread=None):
        v = vault.clone() if vault is not None else None
        rv = [] if review is not None else None
        out = _protect_image_core(image, mode, v, rv, max_unread)
        if vault is not None:
            vault.adopt(v)
        if review is not None:
            review.extend(rv)
        return out

    if id_card.MODE == "always":
        return attempt(id_card.clean_card(img), id_card.MAX_UNREAD)
    cleaned, portraits = id_card.clean_card(img, want_photos=True)
    if portraits:                            # a card or badge with a photo: the clean copy first
        try:
            return attempt(cleaned, id_card.MAX_UNREAD)
        except OcrBlocked as clean_fail:
            # the clean copy could not be verified: protect the plain picture instead and cover
            # the portraits on the result; if that fails too, report why and send nothing
            try:
                protected, types = attempt(img)
            except OcrBlocked:
                raise clean_fail
            draw = ImageDraw.Draw(protected)
            for x0, y0, x1, y1 in portraits:
                draw.rectangle([x0, y0, x1, y1], fill=id_card.GREY)
            return protected, types
    try:
        return attempt(img)
    except OcrBlocked as first:
        if str(first) not in _RETRY_REASONS:
            raise
        try:
            return attempt(cleaned, id_card.MAX_UNREAD)
        except OcrBlocked:
            raise first                      # report the plain reason, not the retry's




# ---------------------------------------------------------------- files
def _save_image(img, dst, target=None):
    ext = os.path.splitext(dst)[1].lower()
    if ext in (".jpg", ".jpeg"):
        img.save(dst, "JPEG", quality=95, optimize=True)
        # Same size rule as the PNG branch below, for a photo that was uploaded as
        # a JPEG: drop the quality until the masked copy fits the original length.
        if target and os.path.getsize(dst) > target:
            for quality in (85, 75, 65, 55, 45, 35):
                if os.path.getsize(dst) <= target:
                    break
                img.convert("RGB").save(dst, "JPEG", quality=quality, optimize=True)
    elif ext in (".tif", ".tiff"):
        img.save(dst, "TIFF")
    elif ext == ".bmp":
        img.save(dst, "BMP")
    else:
        img.save(dst, "PNG", optimize=True)
        # The upload declares the picture's size before the bytes are sent, so a
        # masked copy that came out longer than the original is refused. Drawing the
        # tokens adds ink, which can push a PNG over that line; a palette copy is
        # usually far smaller and still keeps the tokens readable.
        if target and os.path.getsize(dst) > target:
            flat = img
            if flat.mode in ("RGBA", "LA", "P"):
                base = Image.new("RGB", flat.size, (255, 255, 255))
                rgba = flat.convert("RGBA")
                base.paste(rgba, mask=rgba.split()[3])
                flat = base
            if flat.mode not in ("RGB", "L"):
                flat = flat.convert("RGB")
            for colors in (256, 128, 64, 32):
                if os.path.getsize(dst) <= target:
                    break
                flat.convert("P", palette=Image.ADAPTIVE, colors=colors).save(dst, "PNG", optimize=True)


def _pdf_pages(src):
    """Yield (picture, width in points, height in points) for every page.
    pypdfium2 (permissive licence) when it is installed, else PyMuPDF."""
    import pdf_backend
    if pdf_backend.have_pdfium():
        try:
            for item in pdf_backend.render_pages(src, PDF_DPI, MAX_PAGES, MAX_PIXELS):
                yield item
        except pdf_backend.PdfError as exc:
            raise OcrBlocked(str(exc))
        return
    import pymupdf
    try:
        doc = pymupdf.open(src)
    except Exception:
        raise OcrBlocked("unreadable or corrupt PDF")
    try:
        if doc.needs_pass or doc.is_encrypted:
            raise OcrBlocked("encrypted PDF not supported")
        if doc.page_count == 0:
            raise OcrBlocked("empty PDF")
        if doc.page_count > MAX_PAGES:
            raise OcrBlocked("too many pages")
        for page in doc:
            pix = page.get_pixmap(dpi=PDF_DPI, alpha=False)
            if pix.width * pix.height > MAX_PIXELS:
                raise OcrBlocked("page too large")
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            yield img, page.rect.width, page.rect.height
    finally:
        doc.close()


def _encode_page(img, fmt, quality, scale, gray=False):
    if scale != 1.0:
        size = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
        img = img.resize(size, Image.LANCZOS)
    buf = io.BytesIO()
    if fmt == "JPEG":
        img.convert("L" if gray else "RGB").save(buf, "JPEG", quality=quality, optimize=True)
    else:
        img.save(buf, "PNG")
    return buf.getvalue()


def _build_pdf(pymupdf, pages, fmt, quality, scale, gray=False):
    out = pymupdf.open()
    try:
        for w_pt, h_pt, img in pages:
            page = out.new_page(width=w_pt, height=h_pt)
            page.insert_image(page.rect, stream=_encode_page(img, fmt, quality, scale, gray))
        out.set_metadata({})
        out.del_xml_metadata()
        buf = io.BytesIO()
        out.save(buf, garbage=4, deflate=True)
        return buf.getvalue()
    finally:
        out.close()


# The upload that carries a PDF declares the file size to the server before the
# bytes go up, and a masked PDF is a different length, so the upload is refused.
# The page images are re-encoded (and, if needed, downscaled) until the masked PDF
# fits the original length, then padded to exactly that length: the declared size
# stays true, and the masked pages are what the server receives.
_PDF_ATTEMPTS = (("PNG", None, 1.0, False), ("JPEG", 85, 1.0, True),
                 ("JPEG", 70, 1.0, True))


def _pad_to_length(data, target):
    """Grow a finished PDF to exactly `target` bytes without breaking it.

    The padding is a comment line placed just before the final %%EOF, which the
    format allows between sections and which leaves every offset in the file
    untouched. Only when a few bytes are missing does it fall back to trailing
    newlines."""
    pad = target - len(data)
    if pad <= 0:
        return data
    if pad < 3:
        return data + b"\n" * pad
    end = data.rfind(b"%%EOF")
    if end < 0:
        return data + b"\n" * pad
    return data[:end] + b"%" + b"x" * (pad - 2) + b"\n" + data[end:]


def _protect_pdf(src, dst, mode, vault, review=None):
    import pdf_backend
    if pdf_backend.have_pdfium():
        return _protect_pdf_pdfium(src, dst, mode, vault, review)
    import pymupdf
    stats = Counter()
    pages = []
    for n, (img, w_pt, h_pt) in enumerate(_pdf_pages(src), 1):
        page_review = [] if review is not None else None
        protected, types = protect_image_obj(img, mode, vault, page_review)
        if review is not None:
            review.extend(dict(r, page=n) for r in page_review)
        for t, c in types.items():
            stats[(f"p{n}", "image", t)] += c
        pages.append((w_pt, h_pt, protected))
    try:
        target = os.path.getsize(src)
    except OSError:
        target = 0
    best = None
    fitted = False
    for fmt, quality, scale, gray in _PDF_ATTEMPTS:
        data = _build_pdf(pymupdf, pages, fmt, quality, scale, gray)
        if best is None or len(data) < len(best):
            best = data
        if not target or len(data) <= target:
            fitted = True
            print("PDF fit: %s q=%s scale=%s -> %d bytes (original %d)"
                  % (fmt, quality, scale, len(data), target), flush=True)
            break
    if not fitted:
        print("PDF fit: smallest attempt is %d bytes and the original is %d"
              % (len(best), target), flush=True)
    if target and len(best) < target:
        best = _pad_to_length(best, target)
    with open(dst, "wb") as handle:
        handle.write(best)
    return stats


_PDFIUM_ATTEMPTS = ((95, 1.0, False), (85, 1.0, True), (70, 1.0, True), (60, 0.75, True), (50, 0.6, True))


def _protect_pdf_pdfium(src, dst, mode, vault, review=None):
    """Same result without PyMuPDF (AGPL): pages rendered by pypdfium2, written back by Pillow.
    Like the PyMuPDF path, the result is fitted to the original length and padded to it."""
    import pdf_backend
    stats, pages = Counter(), []
    for n, (img, _w_pt, _h_pt) in enumerate(_pdf_pages(src), 1):
        page_review = [] if review is not None else None
        protected, types = protect_image_obj(img, mode, vault, page_review)
        if review is not None:
            review.extend(dict(r, page=n) for r in page_review)
        for t, c in types.items():
            stats[(f"p{n}", "image", t)] += c
        pages.append(protected)
    try:
        target = os.path.getsize(src)
    except OSError:
        target = 0
    best = None
    for quality, scale, gray in _PDFIUM_ATTEMPTS:
        data = pdf_backend.images_to_pdf_bytes(pages, PDF_DPI, quality, scale, gray)
        if best is None or len(data) < len(best):
            best = data
        if not target or len(data) <= target:
            break
    if target and len(best) < target:
        best = _pad_to_length(best, target)
    with open(dst, "wb") as handle:
        handle.write(best)
    return stats


def protect_file(src, dst, mode="redact", vault=None, review=False):
    """Protect an image or scanned PDF. On any failure raises OcrBlocked and leaves no output.

    mode="redact": black boxes, irreversible.
    mode="token" : tokens on white boxes; the token -> value mapping is returned and also
                   stored in `vault` (pass one vault per session to keep numbering unique).
                   review=True also returns crops of the original pixels so a person can check
                   the values the OCR read (result["review"], memory only)."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    ext = os.path.splitext(src)[1].lower()
    if ext not in OCR_EXTS:
        raise OcrBlocked("unsupported file type")
    if os.path.abspath(src) == os.path.abspath(dst):
        raise ValueError("Output path must differ from input path")
    ok, reason = ocr_ready()
    if not ok:
        raise OcrBlocked(reason)

    work, rev = None, ([] if (review and mode == "token") else None)
    if mode == "token":
        if _font(MIN_TOKEN_FONT) is None:
            raise OcrBlocked("no usable font for tokens; use redact mode")
        work = (vault or ImageVault()).clone()   # a blocked file never leaves tokens behind
        work.fallbacks = 0

    fd, tmp = tempfile.mkstemp(suffix=os.path.splitext(dst)[1], dir=os.path.dirname(os.path.abspath(dst)))
    os.close(fd)
    try:
        if ext in PDF_EXTS:
            stats = _protect_pdf(src, tmp, mode, work, rev)
        else:
            protected, types = protect_image_obj(_load_image(src), mode, work, rev)
            stats = Counter({("p1", "image", t): c for t, c in types.items()})
            _save_image(protected, tmp, os.path.getsize(src))
        os.replace(tmp, dst)
    except OcrBlocked:
        raise
    except Exception:
        raise OcrBlocked("protection failed")
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    if mode == "token":
        if vault is not None:
            vault.adopt(work)
        return {"output": dst, "map_file": None, "key_file": None, "unique_tokens": len(work.mapping),
                "stats": stats, "reversible": True, "mapping": dict(work.mapping),
                "fallbacks": work.fallbacks, "review": rev or []}
    return {"output": dst, "map_file": None, "key_file": None, "unique_tokens": 0,
            "stats": stats, "reversible": False}
