"""
Preprocessing for the picture the OCR reads (images and rendered PDF pages).

The page that gets painted on is never changed. This module builds a second copy that only
the OCR reads, and keeps the matrix that maps its word boxes back onto the original pixels,
so a box found on the straightened copy still lands on the right place of the original.

Steps, each one applied only when the page needs it:
  autocontrast  always (as before)
  resize        a small picture is enlarged, a huge one is reduced (as before)
  deskew        a tilt of 0.4 degrees or more is straightened
  flatten       uneven light (a shadow, a bright corner) is evened out
  denoise       when the noise measured on the original is high
  CLAHE         when the contrast measured on the original is low

GOVSHIELD_OCR_PREPROCESS = adaptive (default) | basic
  basic is autocontrast and resize only. It is also used when OpenCV is not installed.
"""
import os
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageOps

try:
    import cv2
except ImportError:  # opencv-python-headless is optional: the basic path still works
    cv2 = None

MODE = os.environ.get("GOVSHIELD_OCR_PREPROCESS", "adaptive").strip().lower()

SMALL_SIDE = 1200        # below this the picture is enlarged (3x at most)
LARGE_SIDE = 5000        # above this it is reduced
MIN_SKEW = 0.4           # degrees; a smaller tilt is left alone
MAX_SKEW = 15.0          # search range; a result at the edge of it is not trusted
MIN_SKEW_GAIN = 1.15     # the rows must get this much sharper than at 0 degrees
NOISE_LIMIT = 3.0        # mean difference from a 3x3 median
LOW_CONTRAST = 120       # grey levels between the 0.5% and 99.5% points
UNEVEN_LIGHT = 40        # grey levels the paper colour varies by across the page


def adaptive_available():
    return MODE != "basic" and cv2 is not None


def _otsu_threshold(hist):
    """Otsu's threshold from a 256-bin histogram: the cut that best separates dark text from background."""
    hist = hist[:256]
    total = sum(hist)
    if not total:
        return 128
    sum_all = sum(i * c for i, c in enumerate(hist))
    w0 = sum0 = 0
    best, thr = -1.0, 128
    for t in range(256):
        w0 += hist[t]
        if not w0:
            continue
        w1 = total - w0
        if not w1:
            break
        sum0 += t * hist[t]
        m0, m1 = sum0 / w0, (sum_all - sum0) / w1
        between = w0 * w1 * (m0 - m1) ** 2
        if between > best:
            best, thr = between, t
    return thr


@dataclass
class Prepared:
    """The OCR copy of one picture. `matrix` maps original pixels to OCR pixels."""
    gray: Image.Image
    matrix: np.ndarray
    scale: float
    report: dict = field(default_factory=dict)
    _binary: Image.Image = None

    @property
    def rotated(self):
        return bool(self.report.get("deskew_deg"))

    def for_pass(self, kind):
        if not kind.startswith("binary"):
            return self.gray
        if self._binary is None:
            g = self.gray
            mean = sum(i * c for i, c in enumerate(g.histogram())) / max(1, g.width * g.height)
            self._binary = g.point(lambda p, t=mean * 0.9: 255 if p > t else 0)
        return self._binary

    def to_original(self, left, top, width, height, size):
        """A box on the OCR copy -> (left, top, width, height) on the original picture.
        With a rotation the box becomes the bounds of its four mapped corners, so it only
        ever grows (a word is never left partly uncovered)."""
        if not self.rotated:
            s = self.scale
            return int(left / s), int(top / s), max(1, int(width / s)), max(1, int(height / s))
        inv = np.linalg.inv(self.matrix)
        pts = np.array([[left, top, 1], [left + width, top, 1],
                        [left, top + height, 1], [left + width, top + height, 1]], float).T
        x, y = (inv @ pts)[:2]
        W, H = size
        x0 = int(max(0, np.floor(x.min())))
        y0 = int(max(0, np.floor(y.min())))
        x1 = int(min(W, np.ceil(x.max())))
        y1 = int(min(H, np.ceil(y.max())))
        return x0, y0, max(1, x1 - x0), max(1, y1 - y0)


# ---------------------------------------------------------------- measuring
def quality(gray):
    """Noise and contrast of the picture as it came in (gray is a uint8 array)."""
    residual = cv2.absdiff(gray, cv2.medianBlur(gray, 3))
    return {"noise": float(residual.mean()),
            "contrast": float(np.percentile(gray, 99.5) - np.percentile(gray, 0.5))}


def _row_sharpness(ink, angle):
    h, w = ink.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
    rows = cv2.warpAffine(ink, m, (w, h), flags=cv2.INTER_NEAREST).sum(1, dtype=np.float64)
    return float(np.square(np.diff(rows)).sum())


def estimate_skew(gray, limit=MAX_SKEW):
    """(angle, gain). The angle is the rotation that makes the text rows sharpest; gain is how
    much sharper they are than without rotating. Straight text gives an angle near 0."""
    s = min(1.0, 1000 / max(gray.shape))
    small = cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else gray
    ink = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    coarse = max(np.arange(-limit, limit + 0.1, 1.0), key=lambda a: _row_sharpness(ink, a))
    fine = max(np.arange(coarse - 1, coarse + 1.01, 0.2), key=lambda a: _row_sharpness(ink, a))
    flat = _row_sharpness(ink, 0.0)
    gain = _row_sharpness(ink, fine) / flat if flat > 0 else 1.0
    return float(fine), float(gain)


def paper_level(gray):
    """The paper colour at every pixel (a blurred copy of the page without its ink). Computed
    on a reduced copy, because it only has to follow slow changes in the light."""
    s = min(1.0, 400 / max(gray.shape))
    small = cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else gray
    # closing removes dark strokes thinner than the kernel and leaves the paper
    small = cv2.morphologyEx(small, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
    small = cv2.GaussianBlur(small, (0, 0), 6)
    return small, cv2.resize(small, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_LINEAR)


# ---------------------------------------------------------------- building the OCR copy
def _basic(img):
    g = ImageOps.autocontrast(img.convert("L"))
    longest = max(g.size)
    scale = 1.0
    # Enlarging helps a small picture and costs Tesseract time in proportion to the pixels it
    # adds (a 1240x780 card read the same either way and took twice as long enlarged), so only
    # a genuinely small picture gets it.
    if longest < SMALL_SIDE:
        scale = min(3.0, SMALL_SIDE / longest)
    elif longest > LARGE_SIDE:
        scale = LARGE_SIDE / longest
    if scale != 1.0:
        g = g.resize((max(1, int(g.width * scale)), max(1, int(g.height * scale))), Image.LANCZOS)
    return Prepared(g, np.diag([scale, scale, 1.0]), scale)


def prepare(img):
    """Build the OCR copy of a PIL image."""
    if not adaptive_available():
        return _basic(img)
    try:
        return _adaptive(img)
    except Exception:       # an odd picture must not stop the page: read it the basic way
        return _basic(img)


def _adaptive(img):
    raw = np.asarray(img.convert("L"))
    report = quality(raw)
    base = _basic(img)
    gray = np.asarray(base.gray)
    scale, matrix = base.scale, base.matrix
    if scale != 1.0:
        report["resize"] = round(scale, 2)

    angle, gain = estimate_skew(gray)
    if abs(angle) >= MIN_SKEW and abs(angle) < MAX_SKEW - 0.1 and gain >= MIN_SKEW_GAIN:
        h, w = gray.shape
        r = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
        c, s = abs(r[0, 0]), abs(r[0, 1])
        nw, nh = int(h * s + w * c), int(h * c + w * s)
        r[0, 2] += nw / 2 - w / 2
        r[1, 2] += nh / 2 - h / 2
        gray = cv2.warpAffine(gray, r, (nw, nh), flags=cv2.INTER_CUBIC, borderValue=255)
        matrix = np.vstack([r, [0, 0, 1]]) @ matrix
        report["deskew_deg"] = round(angle, 1)

    small, paper = paper_level(gray)
    spread = float(np.percentile(small, 98) - np.percentile(small, 2))
    if spread > UNEVEN_LIGHT:
        gray = cv2.divide(gray, np.maximum(paper, 1), scale=255)
        report["flattened"] = round(spread)

    if report["noise"] > NOISE_LIMIT:
        gray = cv2.fastNlMeansDenoising(gray, None, 10, 7, 21)
        report["denoised"] = True
    if report["contrast"] < LOW_CONTRAST:
        gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
        report["clahe"] = True
    return Prepared(Image.fromarray(gray), matrix, scale, report)
