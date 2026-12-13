"""Straighten a picture before it is read: rotation (90/180/270), small skew, binarisation.

Why: a picture lying on its side, or tilted, is read badly. The engine then cannot tell what
a value is, so it paints everything black (safe but useless) or refuses the file. Reading the
SAME picture upright turns most of those into normal tokens. The straightened picture is
also what is returned, so what the AI receives is the upright, clean version.

Nothing here reads or keeps text. The only OCR call is Tesseract's orientation detector
(`--psm 0`), whose output (an angle and a confidence) is never stored.

Switches (environment):
    GOVSHIELD_OCR_PREPROCESS = auto (default) | off
Everything degrades quietly: no numpy, no `osd` language data, a picture too small to judge ->
the picture is returned as it was (never an error, never a reason to block).
"""
import os

from PIL import Image, ImageFilter

MODE = os.environ.get("GOVSHIELD_OCR_PREPROCESS", "auto").lower()
OSD_MIN_CONF = float(os.environ.get("GOVSHIELD_OCR_OSD_CONF", "2.0"))   # Tesseract's own scale
MAX_SKEW = 15.0          # degrees searched either way
MIN_SKEW = 0.7           # smaller than this is left alone (rotating blurs the text)
_SMALL = 800             # side used for the angle search


# ---------------------------------------------------------------- thresholds
def otsu_threshold(gray):
    """Otsu's threshold of an "L" image (maximises the variance between ink and paper)."""
    hist = gray.histogram()
    total = sum(hist)
    if total == 0:
        return 128
    sum_all = sum(i * c for i, c in enumerate(hist))
    w0 = s0 = 0
    best_t, best_var = 128, -1.0
    for t in range(256):
        w0 += hist[t]
        if w0 == 0:
            continue
        w1 = total - w0
        if w1 == 0:
            break
        s0 += t * hist[t]
        m0, m1 = s0 / w0, (sum_all - s0) / w1
        var = w0 * w1 * (m0 - m1) ** 2
        if var > best_var:
            best_var, best_t = var, t
    return best_t


def binarize(gray):
    """Black text on white. Otsu for an evenly lit picture; a local (adaptive) threshold when
    the lighting varies across the page (a photo, a shadow, a gradient).
    A light median filter first removes salt-and-pepper noise without eating thin strokes."""
    g = gray.filter(ImageFilter.MedianFilter(3))
    if _uneven_light(g):
        r = max(15, min(g.size) // 20)
        local = g.filter(ImageFilter.BoxBlur(r))
        # pixel is paper when it is not clearly darker than its neighbourhood
        return Image.eval(_diff(g, local), lambda d: 0 if d > 12 else 255)
    # Otsu alone treats a light background pattern (waves, guilloche) as ink when it is the
    # middle level of three, so the cut is never above the old "mean x 0.9" line either:
    # text is the darkest thing on the page and sits below both.
    mean = sum(i * c for i, c in enumerate(g.histogram())) / max(1, g.width * g.height)
    t = min(otsu_threshold(g), mean * 0.9)
    return g.point(lambda p, t=t: 255 if p > t else 0)


def _diff(g, local):
    """local - g, clipped at 0 (how much darker than its surroundings a pixel is)."""
    from PIL import ImageChops
    return ImageChops.subtract(local, g)


SHAPE_JUMP = 30          # grey levels between neighbouring block levels


def _uneven_light(gray):
    """True when the background brightness differs a lot between regions of the page."""
    try:
        import numpy as np
    except ImportError:
        return False
    # a page of text has dark ink in every block, so compare the BRIGHT end of each block
    big = np.asarray(gray.resize((64, 64), Image.BOX), dtype="float32")
    tiles = big.reshape(8, 8, 8, 8).max(axis=(1, 3))
    # A shadow or a gradient changes step by step; a solid shape (logo, header bar, photo) is a
    # jump from paper to dark. Only the levels joined to the brightest one are paper: without
    # this a logo counted as a shadow and the local threshold hollowed it into an outline.
    levels = np.sort(tiles.ravel())[::-1]
    jumps = np.flatnonzero(levels[:-1] - levels[1:] > SHAPE_JUMP)
    paper = levels[:jumps[0] + 1] if jumps.size else levels
    return float(paper[0] - paper[-1]) > 60


# ---------------------------------------------------------------- orientation
def _osd_rotation(img):
    """Degrees (0, 90, 180, 270) to turn the picture clockwise to make it upright, or 0."""
    try:
        import pytesseract
        data = pytesseract.image_to_osd(
            img, config="--psm 0 -c min_characters_to_try=20",
            output_type=pytesseract.Output.DICT, timeout=30)
        rot = int(float(data.get("rotate", 0))) % 360
        conf = float(data.get("orientation_conf", 0))
    except Exception:
        return None                      # no osd data / too little text: caller decides
    return rot if conf >= OSD_MIN_CONF and rot in (0, 90, 180, 270) else 0


def _read_score(img):
    """How much confidently-read text a quick OCR finds (used only when OSD is unavailable)."""
    try:
        import pytesseract
        small = img.copy()
        small.thumbnail((1000, 1000))
        d = pytesseract.image_to_data(small.convert("L"), lang="eng+ara" if _has_ara() else "eng",
                                      config="--psm 6", output_type=pytesseract.Output.DICT,
                                      timeout=30)
        return sum(len(t) for t, c in zip(d["text"], d["conf"])
                   if t and t.strip() and float(c) >= 60)
    except Exception:
        return 0


def _has_ara():
    try:
        import pytesseract
        return "ara" in pytesseract.get_languages(config="")
    except Exception:
        return False


def fix_orientation(img):
    """Turn a sideways or upside-down picture upright. Returns the (maybe new) image."""
    if min(img.size) < 120:
        return img
    rot = _osd_rotation(img)
    if rot is None:                                   # no OSD data: try the four turns by reading
        base = _read_score(img)
        if base >= 40:
            return img                                # already reads fine
        scores = {a: _read_score(img.rotate(-a, expand=True)) for a in (90, 180, 270)}
        a, s = max(scores.items(), key=lambda kv: kv[1])
        rot = a if s > max(40, base * 1.5) else 0
    return img.rotate(-rot, expand=True, fillcolor=_paper(img)) if rot else img


# ---------------------------------------------------------------- skew
def _paper(img):
    """The page colour (median of the border), for the corners a rotation uncovers."""
    try:
        w, h = img.size
        edge = [img.getpixel((x, y)) for x in range(0, w, max(1, w // 8))
                for y in (0, h - 1)] + [img.getpixel((x, y)) for y in range(0, h, max(1, h // 8))
                                        for x in (0, w - 1)]
        return tuple(sorted(c[i] for c in edge)[len(edge) // 2] for i in range(3))
    except Exception:
        return (255, 255, 255)


def _skew_angle(img):
    """Tilt of the text lines in degrees (positive = counter-clockwise), or 0.0."""
    try:
        import numpy as np
    except ImportError:
        return 0.0
    g = img.convert("L")
    g.thumbnail((_SMALL, _SMALL))
    ink = g.point(lambda p, t=otsu_threshold(g): 255 if p <= t else 0)     # ink = 255
    if min(ink.size) < 60:
        return 0.0

    def score(angle):
        a = np.asarray(ink.rotate(angle, resample=Image.BILINEAR, expand=False, fillcolor=0),
                       dtype="float32")
        return float(np.var(a.sum(axis=1)))        # sharp text lines = large variance of row sums

    coarse = [(score(a), a) for a in range(-int(MAX_SKEW), int(MAX_SKEW) + 1, 2)]
    best = max(coarse)[1]
    fine = [(score(a / 10.0), a / 10.0) for a in range(int(best * 10) - 20, int(best * 10) + 21, 2)]
    angle = max(fine)[1]
    return angle if MIN_SKEW <= abs(angle) <= MAX_SKEW else 0.0


def deskew(img):
    angle = _skew_angle(img)
    if not angle:
        return img
    return img.rotate(angle, resample=Image.BICUBIC, expand=True, fillcolor=_paper(img))


# ---------------------------------------------------------------- entry point
def normalize(img):
    """Upright and untilted, or the picture itself when nothing needed fixing or a step failed."""
    if MODE == "off":
        return img
    out = img
    for step in (fix_orientation, deskew):
        try:
            out = step(out)
        except Exception:
            pass                                    # a failed fix is never a reason to block
    return out
