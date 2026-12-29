"""
OCR protection for images and scanned PDFs.

Flow (per image / page):
  1. Normalise the image (EXIF rotation, size limits).
  2. OCR with Tesseract (ara+eng), two passes with different preprocessing, on a copy that is
     straightened and cleaned first (ocr_preprocess.py). Boxes are mapped back to the original.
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
import time
from collections import Counter
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont, ImageOps

_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)

from file_masker import _resolve, find_addresses  # noqa: E402
from detect import detect  # noqa: E402
try:
    from not_names import is_not_name, is_place  # noqa: E402
except ImportError:                       # pragma: no cover
    def is_not_name(_v):
        return False

    def is_place(_v):
        return False
import ocr_rules  # noqa: E402
import ocr_ink  # noqa: E402
import ocr_preprocess  # noqa: E402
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
# one picture may spend this long on verification/repair; past it the picture is refused (fail closed) instead of
# looping for minutes on a noisy photo whose read-back text changes every round
# a phone photo (12 MP) is far more than a page needs to be read: longer side is shrunk to this (0 = never)
MAX_SIDE = int(os.environ.get("GOVSHIELD_OCR_MAX_SIDE", "2400"))
IMAGE_DEADLINE = float(os.environ.get("GOVSHIELD_OCR_IMAGE_DEADLINE", "180"))
_clock = __import__("threading").local()


def _expired():
    d = getattr(_clock, "deadline", None)
    return d is not None and time.monotonic() > d
TOKEN_MIN_CONF = float(os.environ.get("GOVSHIELD_OCR_TOKEN_MIN_CONF", "60"))  # below: black box, no token
MIN_TOKEN_FONT = int(os.environ.get("GOVSHIELD_OCR_TOKEN_MIN_FONT", "13"))    # px, smaller is not legible
TOKEN_ALL = os.environ.get("GOVSHIELD_OCR_TOKEN_ALL", "1") != "0"             # token mode: a token for every sensitive item, whatever the OCR confidence
LABEL_MIN_FONT = int(os.environ.get("GOVSHIELD_OCR_LABEL_MIN_FONT", "9"))     # px, smallest label drawn on a cover
HIDDEN_LABEL = "[[HIDDEN]]"
# ink that no pass read is read again on its own (one line, enlarged); it stays uncovered only when every word is
# read with confidence AND is a known harmless word (a field label, a job, a city: not_names.txt)
REREAD_UNREAD = os.environ.get("GOVSHIELD_OCR_REREAD_UNREAD", "1") != "0"
REREAD_MAX_BOXES = int(os.environ.get("GOVSHIELD_OCR_REREAD_MAX_BOXES", "6"))      # more ink than this: no re-read
REREAD_BUDGET = float(os.environ.get("GOVSHIELD_OCR_REREAD_BUDGET", "20"))         # seconds for all re-reads
# Ink that no pass read is read once more as ONE line (psm 13: no page layout step, which some Tesseract
# builds get wrong on a plain line). Confident words go through detection like any other text.
RESCUE_READ = os.environ.get("GOVSHIELD_OCR_RESCUE", "1") != "0"
RESCUE_MIN_COVER = 0.6          # the words read must span this much of the box
SPARSE_MAX_SIDE = int(os.environ.get("GOVSHIELD_OCR_SPARSE_MAX_SIDE", "2400"))     # longest side of the sparse read
PASSES = ("gray_psm3", "binary_psm6")
# an extra, sparse-text read (names and fields scattered over a card or a form, on a busy background).
# It only adds findings (more tokens, more covers); the check after protection still uses PASSES.
SPARSE_PASS = ("otsu_psm11",) if os.environ.get("GOVSHIELD_OCR_SPARSE", "1") != "0" else ()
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
        im = im.convert("RGB")
        side = max(im.size)
        if MAX_SIDE and side > MAX_SIDE:
            k = MAX_SIDE / side
            im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
        return im
    except OcrBlocked:
        raise
    except Image.DecompressionBombError:
        raise OcrBlocked("image too large")
    except Exception:
        raise OcrBlocked("unreadable or corrupt image")


def _ocr_words(img, kind, prep=None):
    """Read one picture. Boxes are returned on the ORIGINAL picture even when the OCR read a
    straightened or enlarged copy. Pass `prep` (ocr_preprocess.prepare(img)) to reuse one copy
    for both passes."""
    pt = _configure()
    if kind.startswith("otsu"):
        return _ocr_words_sparse(pt, img, kind)
    prep = prep or ocr_preprocess.prepare(img)
    psm = 11 if kind.endswith("psm11") else 6 if kind.endswith("psm6") else 3
    try:
        data = pt.image_to_data(prep.for_pass(kind), lang=LANGS, config=f"--psm {psm}",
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
        l, t, bw, bh = prep.to_original(data["left"][i], data["top"][i], data["width"][i],
                                        data["height"][i], img.size)
        w = Word(txt, l, t, bw, bh, conf)
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        w.line = hash(key) & 0xFFFFFFF
        lines.setdefault(key, []).append(w)
        words.append(w)
    return list(lines.values())


def _ocr_words_sparse(pt, img, kind):
    """Sparse-text read of the ORIGINAL picture cut at Otsu's threshold (no flattening): a bold name
    on a patterned card is lost by the normal passes but readable this way. Boxes need no mapping."""
    g = ImageOps.grayscale(img)
    # a phone photo is far bigger than the text needs: read a copy of bounded size, map the boxes back
    shrink = 1.0
    if max(g.size) > SPARSE_MAX_SIDE:
        shrink = SPARSE_MAX_SIDE / float(max(g.size))
        g = g.resize((max(1, int(g.width * shrink)), max(1, int(g.height * shrink))), Image.LANCZOS)
    t = ocr_preprocess._otsu_threshold(g.histogram())
    bw = g.point(lambda p, t=t: 255 if p > t else 0)
    try:
        data = pt.image_to_data(bw, lang=LANGS, config="--psm 11",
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
        w = Word(txt, int(data["left"][i] / shrink), int(data["top"][i] / shrink),
                 int(data["width"][i] / shrink), int(data["height"][i] / shrink), conf)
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


# invisible direction marks the OCR puts around Arabic text; they must not reach a token's value
_BIDI_MARKS = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")


@dataclass
class Entity:
    type: str
    value: str
    words: list


def _lone_plain_word(value):
    """One known harmless word (a job title, a field label...) with no digits: not an address by itself.
    A real address has a street or a number, so it is more than one word or has digits.
    A governorate or a city is the exception: it is hidden, in a picture as in text."""
    v = _BIDI_MARKS.sub("", value).strip()
    return (bool(v) and len(v.split()) == 1 and not any(c.isdigit() for c in v)
            and is_not_name(v) and not is_place(v))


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
        if d.type == "PERSON" and is_not_name(d.value):      # a job title, a city or a field label is not a name
            continue
        if d.type == "ADDRESS" and _lone_plain_word(d.value):  # a model reads a bare job title as an address
            continue
        types[d.type] += 1
        idx = [i for i, w in enumerate(words) if w.start < d.end and w.end > d.start]
        if idx:
            flagged.update(idx)
            entities.append(Entity(d.type, _BIDI_MARKS.sub("", d.value), [words[i] for i in idx]))
    low = []
    for i, w in enumerate(words):
        if i not in flagged and w.conf < MIN_WORD_CONF:
            low.append(w)
            types["LOW_CONFIDENCE"] += 1
    mean_conf = sum(w.conf for w in words) / len(words)
    return entities, low, types, mean_conf, len(words)


BLACK = (0, 0, 0)   # redact mode only; token mode never paints black (see _render_token_page)


def _paint(img, boxes, fill=BLACK, line=None):
    """redact mode: black boxes."""
    out = img.copy()
    draw = ImageDraw.Draw(out)
    for w in boxes:
        pad = max(3, int(w.height * 0.2))
        draw.rectangle([w.left - pad, w.top - pad, w.left + w.width + pad, w.top + w.height + pad],
                       fill=fill, outline=line)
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


def _plan_token(ent, tok, size, others, placed, extra=(), min_font=None):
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
    mf = MIN_TOKEN_FONT if min_font is None else min_font
    start = max(mf, min(int(H * 0.7), 60))
    for fs in range(start, mf - 1, -1):          # 1) shrink the font to fit
        f = _font(fs)
        if f is None:
            return None
        if f.getlength(tok) + 2 * margin <= W:
            return (l, t, r, b), f
    f = _font(max(mf, min(int(H * 0.6), 40)))     # 2) widen into free space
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


def _cover_rect(w):
    pad = max(3, int(w.height * 0.2))
    return (w.left - pad, w.top - pad, w.left + w.width + pad, w.top + w.height + pad)


def _union_rect(words, size=None):
    rs = [_cover_rect(w) for w in words]
    r = (min(x[0] for x in rs), min(x[1] for x in rs), max(x[2] for x in rs), max(x[3] for x in rs))
    if size:
        r = (max(0, r[0]), max(0, r[1]), min(size[0], r[2]), min(size[1], r[3]))
    return r


def _merge_rects(rects):
    """Neighbouring boxes on one line become one box, so a cover is one label and not five slivers."""
    rects = sorted(rects, key=lambda r: (round((r[1] + r[3]) / 2 / 10), r[0]))
    out = []
    for r in rects:
        for i, o in enumerate(out):
            h = max(r[3] - r[1], o[3] - o[1])
            oy = min(r[3], o[3]) - max(r[1], o[1])
            gap = max(r[0], o[0]) - min(r[2], o[2])
            if oy >= 0.5 * min(r[3] - r[1], o[3] - o[1]) and gap <= 1.5 * h:
                out[i] = (min(r[0], o[0]), min(r[1], o[1]), max(r[2], o[2]), max(r[3], o[3]))
                break
        else:
            out.append(tuple(r))
    return out


def _label_font(rect, label):
    """Largest font at which `label` fits the box, or None (then the box stays empty)."""
    l, t, r, b = [int(x) for x in rect]
    H, W = b - t, r - l
    for fs in range(max(LABEL_MIN_FONT, min(int(H * 0.7), 40)), LABEL_MIN_FONT - 1, -1):
        f = _font(fs)
        if f is None:
            return None
        if f.getlength(label) + 8 <= W:
            return f
    return None


def _draw_label_box(draw, rect, label, texts=None):
    """White box with a thin outline and `label` inside (shrunk to fit; omitted if nothing fits).
    With `texts` (a list) the label is only queued: boxes that overlap are all drawn first and the
    labels after them, so a later box never clips an earlier box's label."""
    l, t, r, b = [int(x) for x in rect]
    draw.rectangle([l, t, r, b], fill=(255, 255, 255), outline=(0, 0, 0), width=2)
    f = _label_font(rect, label)
    if f is None:
        return
    item = (((l + r) / 2, (t + b) / 2), label, f)
    if texts is None:
        draw.text(item[0], label, font=f, fill=(0, 0, 0), anchor="mm")
    else:
        texts.append(((r - l) * (b - t), item))


def _flush_labels(draw, texts):
    """Labels after all boxes; the small ones last so they stay on top of a big box."""
    for _area, (xy, label, f) in sorted(texts, key=lambda x: -x[0]):
        draw.text(xy, label, font=f, fill=(0, 0, 0), anchor="mm")


def _cover_words(img, words, label=HIDDEN_LABEL):
    """Token mode: cover words with labelled white boxes (never black)."""
    out = img.copy()
    draw = ImageDraw.Draw(out)
    for r in _merge_rects([_cover_rect(w) for w in words]):
        _draw_label_box(draw, r, label)
    return out


def _line_groups(words):
    g = {}
    for w in words:
        g.setdefault(w.line, []).append(w)
    return sorted(g.values(), key=lambda ws: (min(w.top for w in ws), min(w.left for w in ws)))


def _overlap(a, b, frac=0.3):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return small > 0 and ix * iy >= frac * small


def _render_token_page(img, entities, black_words, all_words, vault, trusted=None):
    """Every sensitive item becomes a token on a white box (one per line it spans). What cannot be a
    reversible token (card numbers, secrets, anything with no room) gets a `[[TYPE]]` label, and
    unclear or unread words a `[[HIDDEN]]` label. Nothing is painted black. Returns (image, placements);
    placements with "cover": True are only for the re-read check."""
    ordered = sorted(entities, key=lambda e: (min(w.top for w in e.words), min(w.left for w in e.words)))
    units, cover_items = [], []                # units: (ent, words, first_line_of_ent)
    for ent in ordered:
        groups = _line_groups(ent.words)
        eligible = ent.type in TOKENIZABLE and ent.type not in NEVER_TOKEN
        if eligible and ent.type in SELF_CHECKING:
            # a value that checks itself (ID, phone, IBAN...) must pass its check and sit on ONE line:
            # a misread or split number would put a wrong value in the token (and could swallow its neighbours)
            eligible = len(groups) == 1 and _value_ok(ent)
            if eligible and not TOKEN_ALL:
                eligible = (trusted is None or id(ent) in trusted) and _conf_ok(ent)
        elif eligible and not TOKEN_ALL:
            eligible = ((trusted is None or id(ent) in trusted)
                        and len(groups) == 1 and _conf_ok(ent))
        for i, ws in enumerate(groups):
            if eligible:
                units.append((ent, ws, i == 0))
            else:
                cover_items.append((_union_rect(ws, img.size), f"[[{ent.type}]]", ws))
                vault.fallbacks += 1
    absorbed, placed, plans = set(), [], []
    for ent, ws, first in units:
        u = (min(w.left for w in ws), min(w.top for w in ws),
             max(w.left + w.width for w in ws), max(w.top + w.height for w in ws))
        extra = []
        for w in black_words:                  # a box from the other OCR pass on the same item is merged
            r = _word_rect(w)
            ix = max(0, min(u[2], r[2]) - max(u[0], r[0]))
            iy = max(0, min(u[3], r[3]) - max(u[1], r[1]))
            if ix * iy >= 0.3 * (w.width * w.height):
                extra.append(w)
        sub = Entity(ent.type, ent.value, ws)
        tok = vault.peek(ent.type, ent.value)
        plan = _plan_token(sub, tok, img.size, all_words, placed, extra)
        if plan is None:                       # no room at a legible size: allow a smaller font
            plan = _plan_token(sub, tok, img.size, all_words, placed, extra, min_font=LABEL_MIN_FONT)
        if plan is None:
            cover_items.append((_union_rect(ws + extra, img.size), f"[[{ent.type}]]", ws))
            vault.fallbacks += 1
            for w in extra:
                absorbed.add(id(w))
            continue
        plans.append((ent, plan, first))
        placed.append(plan[0])
        for w in extra:
            absorbed.add(id(w))
    rest = [w for w in black_words if id(w) not in absorbed]
    out = img.copy()
    draw = ImageDraw.Draw(out)
    placements = []
    texts = []
    for r in _merge_rects([_cover_rect(w) for w in rest]):
        _draw_label_box(draw, r, HIDDEN_LABEL, texts)
        placements.append({"rect": tuple(int(x) for x in r), "cover": True})
    for rect, label, _ws in cover_items:
        _draw_label_box(draw, rect, label, texts)
        placements.append({"rect": tuple(int(x) for x in rect), "cover": True})
    for ent, (rect, f), first in plans:
        tok = vault.token_for(ent.type, ent.value)
        draw.rectangle(rect, fill=(255, 255, 255), outline=(0, 0, 0), width=2)
        texts.append(((rect[2] - rect[0]) * (rect[3] - rect[1]),
                      (((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2), tok, f)))
        if not first:
            placements.append({"rect": tuple(int(x) for x in rect), "cover": True})
            continue
        u = _ent_rect(ent)
        pad = 6
        placements.append({"token": tok, "type": ent.type, "value": ent.value, "rect": rect,
                           "box": (max(0, u[0] - pad), max(0, u[1] - pad),
                                   min(img.width, u[2] + pad), min(img.height, u[3] + pad))})
    _flush_labels(draw, texts)
    return out, placements


# in the read-back of the protected picture a name/address GUESSED by a model counts as a leftover only when
# its words were read at least this well (a real leftover is as clear as the original was)
VERIFY_MIN_CONF = float(os.environ.get("GOVSHIELD_OCR_VERIFY_MIN_CONF", "75"))


def _shaky_guess(ent, originals):
    """A name/address the model guessed out of badly read words (a noisy photo). In the read-back of
    the protected picture such garbage is not a leftover: it changes on every read, so covering it only
    loops. A real leftover is read as well as the original was, or is one of the original values."""
    if ent.type not in AGREE_ON_TYPE:
        return False
    confs = [w.conf for w in ent.words]
    if sum(confs) / len(confs) >= VERIFY_MIN_CONF:
        return False
    v = _norm(ent.value)
    return not any(o in v or (len(v) >= 5 and v in o) for o in originals)


SHORT_ORIGINAL = 7        # up to this many letters an original must be a whole word, not a piece of a longer one


def _original_leak(text, originals):
    """Is any original value still readable in the read-back text? A long value is found as a piece of the
    text; a short one only as a whole word (optionally with a one-letter prefix such as و/ب/ل/ف/ك), because a
    short guess like 'بشرية' is also inside the ordinary word 'البشرية' and that is not a leak."""
    flat = _norm(text)
    words = [_norm(w) for w in text.split()]
    for v in originals:
        if v not in flat:
            continue
        if len(v) > SHORT_ORIGINAL:
            return True
        if any(w == v or (len(w) == len(v) + 1 and w.endswith(v) and w[0] in "وبلفك") for w in words):
            return True
    return False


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


def _harmless_box(pt, img, l, t, w, h):
    """True when the ink in this box, read alone, is only harmless known words read with confidence.
    Two crops are tried at a few sizes (Tesseract is unstable by size and a tiny crop alone often reads
    nothing): the box itself, and the whole row band, where only the words that sit inside the box count.
    One clean read is enough; a confident word that is not a known harmless one keeps the box covered."""
    pad = max(6, h // 3)
    x0, y0 = max(0, l - pad), max(0, t - pad)
    y1 = min(img.height, t + h + pad)
    crops = (("box", (x0, y0, min(img.width, l + w + pad), y1)), ("row", (0, y0, img.width, y1)))
    inside = (l - 4, t - 4, l + w + 4, t + h + 4)
    clean = False
    for _name, cb in crops:
        if (cb[2] - cb[0]) * (40.0 / max(h, 1)) > 6000:      # a row of a big photo: too slow, the box read must do
            continue
        base = ImageOps.grayscale(img.crop(cb))
        for target in (40, 32, 48):
            scale = target / max(h, 1)
            crop = base.resize((max(1, int(base.width * scale)), max(1, int(base.height * scale))), Image.LANCZOS)
            crop = ImageOps.expand(crop, border=20, fill=255)
            try:
                data = pt.image_to_data(crop, lang=LANGS, config="--psm 7", output_type=pt.Output.DICT,
                                        timeout=TIMEOUT)
            except Exception:
                return False
            read, ok = 0, True
            for i, txt in enumerate(data["text"]):
                txt = (txt or "").strip()
                if not txt:
                    continue
                try:
                    c = float(data["conf"][i])
                except (TypeError, ValueError):
                    return False
                if c < 0:
                    continue
                cx = cb[0] + (data["left"][i] + data["width"][i] / 2.0 - 20) / scale
                cy = cb[1] + (data["top"][i] + data["height"][i] / 2.0 - 20) / scale
                if not (inside[0] <= cx <= inside[2] and inside[1] <= cy <= inside[3]):
                    continue                        # a word of another part of the row
                if c < MIN_WORD_CONF:               # a shaky read proves nothing, either way
                    ok = False
                    continue
                read += 1
                if not is_not_name(_BIDI_MARKS.sub("", txt)):
                    return False                    # a confident word that is not a known harmless one
            clean = clean or (read > 0 and ok)
    return clean


def _reread_unread(img, found):
    """The unread-ink boxes that must still be covered (harmless, confidently re-read words are let go)."""
    if not REREAD_UNREAD or not found:
        return found
    if len(found) > REREAD_MAX_BOXES:           # a busy picture: cover it all, do not spend minutes
        return found
    pt = _configure()
    deadline = time.monotonic() + REREAD_BUDGET
    keep = []
    for b in found:
        if time.monotonic() > deadline or _harmless_box(pt, img, *b) is not True:
            keep.append(b)
    return keep


def _rescue_read(img, found):
    """-> (lines of words read from unread-ink boxes, boxes still unread).
    A box counts as read only when the line read covers most of it and at least one word is confident;
    low-confidence words of such a line are still covered one by one by the normal low-confidence rule."""
    if not RESCUE_READ or not found or len(found) > REREAD_MAX_BOXES:
        return [], found
    pt = _configure()
    deadline = time.monotonic() + REREAD_BUDGET
    lines, keep = [], []
    for box in found:
        l, t, w, h = box
        if time.monotonic() > deadline:
            keep.append(box)
            continue
        pad = max(6, h // 3)
        cb = (max(0, l - pad), max(0, t - pad), min(img.width, l + w + pad), min(img.height, t + h + pad))
        base = ImageOps.grayscale(img.crop(cb))
        scale = 2.0 if base.height <= 100 else 1.0
        crop = base.resize((max(1, int(base.width * scale)), max(1, int(base.height * scale))), Image.LANCZOS)
        crop = ImageOps.expand(crop, border=30, fill=255)
        try:
            data = pt.image_to_data(crop, lang=LANGS, config="--psm 13", output_type=pt.Output.DICT,
                                    timeout=TIMEOUT)
        except Exception:
            keep.append(box)
            continue
        words = []
        for i, txt in enumerate(data["text"]):
            txt = (txt or "").strip()
            try:
                conf = float(data["conf"][i])
            except (TypeError, ValueError):
                continue
            if not txt or conf < 0:
                continue
            wl = cb[0] + (data["left"][i] - 30) / scale
            wt = cb[1] + (data["top"][i] - 30) / scale
            ww, wh = data["width"][i] / scale, data["height"][i] / scale
            cx, cy = wl + ww / 2.0, wt + wh / 2.0
            if not (l - 4 <= cx <= l + w + 4 and t - 4 <= cy <= t + h + 4):
                continue                              # padding picked up a neighbour: not this box
            x0_ = max(l, int(wl))                       # a one-line read gives the height of the whole crop: the ink box says
            x1_ = min(l + w, int(wl + ww))             # where the line really is, so only the left/right extent is taken
            words.append(Word(txt, x0_, t, max(1, x1_ - x0_), h, conf))
        covered = sum(x.width for x in words)
        sure = [x for x in words if x.conf >= MIN_WORD_CONF]
        # same rule as the harmless re-read: what stays visible must be known harmless words, read with
        # confidence (numbers, emails, unknown words keep the box covered); shaky words are covered one by one
        if (words and covered >= RESCUE_MIN_COVER * w and sure
                and all(is_not_name(_BIDI_MARKS.sub("", x.text).strip(".,:;!?؟،:")) for x in sure)):
            line_id = hash(("rescue", l, t)) & 0xFFFFFFF
            for x in words:
                x.line = line_id
            lines.append(words)
        else:
            keep.append(box)
    return lines, keep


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
    passes, types = [], Counter()
    total_words, best_conf = 0, 0.0
    prep = ocr_preprocess.prepare(img)          # one OCR copy for both passes
    for kind in PASSES + SPARSE_PASS:
        lines = _ocr_words(img, kind, prep)
        ents, low, t, mean_conf, n = _analyze(lines)
        passes.append((lines, ents, low))
        total_words = max(total_words, n)
        if kind in PASSES:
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
    nmain = len(PASSES)
    read_words = [w for k, (lines, _e, _l) in enumerate(passes) for ln in lines for w in ln
                  if k < nmain or w.conf >= MIN_WORD_CONF]       # the sparse read is noisy: only its sure words count
    found = ocr_ink.find_unread(img, read_words, max_unread)
    if found is None:
        raise OcrBlocked("too much unreadable content (cannot verify)")
    found = _reread_unread(img, found)
    rescued, found = _rescue_read(img, found)
    if rescued:                                  # read as a line: detected and tokenised like the rest of the page
        ents_r, low_r, t_r, _c, _n = _analyze(rescued)
        l0, e0, lo0 = passes[0]
        passes[0] = (l0 + rescued, e0 + ents_r, lo0 + low_r)
        for k_, v_ in t_r.items():
            types[k_] += v_
        types["RESCUED_READ"] += len(rescued)
    if found and ocr_ink.MODE == "block":
        raise OcrBlocked("text-like content the OCR could not read")
    unread = [Word("", l, t, w, h, 0.0) for l, t, w, h in found]
    if unread:
        types["UNREAD_TEXT"] += len(unread)

    originals = set()
    low_eff = _confirmed_low(passes)
    low_eff = [low if k < nmain else [] for k, low in enumerate(low_eff)]   # the sparse read adds findings, not guesses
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
        # an item that only the other pass recognised (it read that line better) gets a token too,
        # placed on that pass's words; items both passes saw are not doubled
        extra_ents = []
        for lines_k, ents_k, _low_k in passes[1:]:
            for e in ents_k:
                if e.type not in TOKENIZABLE or e.type in NEVER_TOKEN:
                    continue
                if any(_overlap(_ent_rect(e), _ent_rect(o)) for o in list(ents0) + extra_ents):
                    continue
                extra_ents.append(e)
                all_words += [w for ln in lines_k for w in ln if not any(w is x for x in all_words)]
        rendered, placements = _render_token_page(img, list(ents0) + extra_ents, black, all_words, vault, trusted)
        if review is not None:
            import io as _io
            for pl in placements:
                if pl.get("cover"):
                    continue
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
        vprep = ocr_preprocess.prepare(verify_img)
        for kind in PASSES:
            lines = _ocr_words(verify_img, kind, vprep)
            text = _build_text(lines)
            ents, _low, _t, _c, _n = _analyze(lines)
            ents = [e for e in ents if not _shaky_guess(e, originals)]
            if ents:
                reason = reason or "sensitive pattern still readable after protection"
                repair += [w for e in ents for w in e.words]
            elif originals and _original_leak(text, originals):
                reason = reason or "an original value is still readable after protection"
                if os.environ.get("GOVSHIELD_OCR_DEBUG"):
                    print("   STILL READABLE originals:", sorted(v for v in originals if v in _norm(text)), flush=True)
        if reason is None:
            break
        if _expired():
            raise OcrBlocked("image took too long to verify (noisy photo)")
        if attempt == REPAIR_ROUNDS or not repair:
            raise OcrBlocked(reason)
        if mode == "token":
            protected = _clean_copy(_cover_words(protected, repair))
            verify_img = _clean_copy(_cover_words(verify_img, repair))
        else:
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
    _clock.deadline = time.monotonic() + IMAGE_DEADLINE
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
