"""
Unread ink: places on an image that look like text but that the OCR did not read.

Why: if Tesseract cannot see a piece of text (very low contrast, a strange font, handwriting,
a stamp), it returns no word for it, so nothing is detected and nothing is covered. This module
looks at the pixels themselves, ignores everything the OCR did read, and reports what is left.
The caller covers those places with black boxes (fail-closed).

How:
  1. Local contrast = max - min of the 3x3 neighbourhood (edges of strokes). Text strokes stand out
     even when the difference to the background is only a few grey levels.
  2. Page-long straight lines (table borders, frames) are dropped; every word box the OCR
     returned (both passes) is erased from the picture.
  3. What remains is grouped into text-line bands (rows) and then into segments (columns).
     Tiny or sparse bits (dots, noise, bullets, checkboxes) are ignored.
  4. If the unread part is a large share of the page it is not guessed at: the file is blocked.

Settings: GOVSHIELD_OCR_UNREAD = cover (default) | block | off
          GOVSHIELD_OCR_UNREAD_CONTRAST (6)   grey levels of local contrast that count as ink
          GOVSHIELD_OCR_UNREAD_MAX_AREA (0.25) share of the page; above it the file is blocked
"""
import os

from PIL import ImageFilter

MODE = os.environ.get("GOVSHIELD_OCR_UNREAD", "cover")
CONTRAST = int(os.environ.get("GOVSHIELD_OCR_UNREAD_CONTRAST", "6"))
MAX_AREA = float(os.environ.get("GOVSHIELD_OCR_UNREAD_MAX_AREA", "0.25"))
SPLIT_BANDS = os.environ.get("GOVSHIELD_OCR_SPLIT_BANDS", "1") != "0"


def _runs(mask, gap):
    import numpy as np
    idx = np.flatnonzero(mask)
    if idx.size == 0:
        return []
    out, start, prev = [], int(idx[0]), int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i - prev > gap:
            out.append((start, prev))
            start = i
        prev = i
    out.append((start, prev))
    return out


def _split_band(prof, r0, r1, limit):
    """Cut a tall band of ink rows into line-sized bands at the rows with the least ink.

    Packed lines (a crowded photo) touch each other, so the row grouping returns one band many
    lines high and the page gets one giant cover. The cut row belongs to both halves: whatever ink
    is on it stays covered."""
    if r1 - r0 + 1 <= limit:
        return [(r0, r1)]
    lo = r0 + int(0.5 * limit)
    hi = min(r1 - int(0.3 * limit), r0 + int(1.5 * limit))
    if lo >= hi:
        return [(r0, r1)]
    cut = lo + int(prof[lo:hi + 1].argmin())
    return _split_band(prof, r0, cut, limit) + _split_band(prof, cut, r1, limit)


DECOR_STRONG = int(os.environ.get("GOVSHIELD_OCR_DECOR_STRONG", "60"))
DECOR_SPAN = float(os.environ.get("GOVSHIELD_OCR_DECOR_SPAN", "0.12"))
DECOR_FILL = float(os.environ.get("GOVSHIELD_OCR_DECOR_FILL", "0.3"))


def _drop_decor(ink, contrast):
    """Remove background patterns (guilloche, waves, security lines) from the ink map.

    Pattern lines are faint, thin and long. Text that matters is either strong (clear contrast)
    or, if faint, made of small glyph-sized pieces. So: take the FAINT-ONLY ink (weak ink that is
    not next to strong ink), cut it into connected pieces, and drop the pieces that are long and
    thin. Strong ink is never dropped. Without scipy nothing is dropped, so the caller stays on
    the strict (blocking) side."""
    try:
        from scipy import ndimage
    except Exception:
        return ink
    import numpy as np
    strong = contrast >= DECOR_STRONG
    near = ndimage.binary_dilation(strong, structure=np.ones((3, 3)), iterations=3)
    faint = ink & ~near
    lab, n = ndimage.label(faint, structure=np.ones((3, 3)))
    if n == 0:
        return ink
    H, W = ink.shape
    limit = DECOR_SPAN * max(H, W)
    counts = np.bincount(lab.ravel(), minlength=n + 1)
    out = ink.copy()
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        if sl is None:
            continue
        h = sl[0].stop - sl[0].start
        w = sl[1].stop - sl[1].start
        if max(w, h) >= limit and counts[i] < DECOR_FILL * w * h:
            out[sl][lab[sl] == i] = False
    return out


PHOTO_MIN = float(os.environ.get("GOVSHIELD_OCR_PHOTO_MIN_AREA", "0.015"))


def _photo_blobs(ink):
    """Big dense compact blobs of ink (a portrait, a stamp, a hologram): one box each.

    Row/column grouping would stretch such a blob into a band across the whole page. Returns
    [(x0, y0, x1, y1)] and clears those places from `ink`. Without scipy: nothing, the old path."""
    try:
        from scipy import ndimage
    except Exception:
        return []
    import numpy as np
    H, W = ink.shape
    k = max(7, int(0.012 * max(H, W)))
    dense = ndimage.uniform_filter(ink.astype(np.float32), size=k) >= 0.5
    dense = ndimage.binary_opening(dense, structure=np.ones((3, 3)), iterations=2)
    lab, n = ndimage.label(dense)
    out = []
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        if sl is None:
            continue
        h = sl[0].stop - sl[0].start
        w = sl[1].stop - sl[1].start
        if w * h < PHOTO_MIN * W * H or min(w, h) < 0.08 * min(W, H):
            continue
        out.append((sl[1].start, sl[0].start, sl[1].stop, sl[0].stop))
    for x0, y0, x1, y1 in out:
        ink[y0:y1, x0:x1] = False
    return out


def find_unread(img, boxes, max_area=None):
    """-> list of (left, top, width, height) in the image's own pixels.
    `boxes` are Word-like objects (left, top, width, height) the OCR did read."""
    if MODE == "off":
        return []
    import numpy as np
    g = img.convert("L")
    scale = min(1.0, 2000.0 / max(g.size))
    if scale < 1.0:
        g = g.resize((max(1, int(g.width * scale)), max(1, int(g.height * scale))))
    sm = g.filter(ImageFilter.MedianFilter(3))
    # morphological gradient (max - min of the 3x3 neighbourhood): marks stroke edges only, with no
    # halo around thin lines, so rules and underlines stay thin and are not mistaken for text
    mx = np.asarray(sm.filter(ImageFilter.MaxFilter(3)), dtype=np.int16)
    mn = np.asarray(sm.filter(ImageFilter.MinFilter(3)), dtype=np.int16)
    grad = mx - mn
    ink = grad >= CONTRAST
    # strength of the strokes measured on the UNFILTERED picture: the median filter above thins
    # dark pen strokes, so it must not decide what counts as 'strong'
    raw = (np.asarray(g.filter(ImageFilter.MaxFilter(3)), dtype=np.int16)
           - np.asarray(g.filter(ImageFilter.MinFilter(3)), dtype=np.int16))
    H, W = ink.shape

    ink[:, ink.mean(axis=0) > 0.5] = False        # page-long vertical lines
    ink[ink.mean(axis=1) > 0.5, :] = False        # page-long horizontal lines

    for w in boxes:                               # what the OCR read is explained
        pad = max(4, int(0.35 * w.height * scale))
        x0 = max(0, int(w.left * scale) - pad)
        y0 = max(0, int(w.top * scale) - pad)
        x1 = min(W, int((w.left + w.width) * scale) + pad)
        y1 = min(H, int((w.top + w.height) * scale) + pad)
        ink[y0:y1, x0:x1] = False

    photos = _photo_blobs(ink)                    # portraits, stamps: one box each, before the pattern filter
    ink = _drop_decor(ink, raw)                        # guilloche / wave patterns, long thin curves

    regions, area = [], 0
    for x0, y0, x1, y1 in photos:
        regions.append((int(x0 / scale), int(y0 / scale), int((x1 - x0) / scale) + 1, int((y1 - y0) / scale) + 1))
        area += (x1 - x0) * (y1 - y0)
    prof = ink.sum(axis=1)
    rows = prof >= max(3, int(0.003 * W))
    heights = sorted(w.height * scale for w in boxes if getattr(w, "height", 0) > 0)
    med_h = heights[len(heights) // 2] if heights else 0.012 * max(H, W)
    limit = max(30, int(2.5 * med_h))
    bands = []
    for r0, r1 in _runs(rows, 3):
        bands += _split_band(prof, r0, r1, limit) if SPLIT_BANDS else [(r0, r1)]
    for r0, r1 in bands:
        h = r1 - r0 + 1
        if h < 6:
            continue                              # rules, underlines, dots
        sub = ink[r0:r1 + 1]
        cols = sub.sum(axis=0) >= 1
        for c0, c1 in _runs(cols, max(10, int(1.5 * h))):
            w_ = c1 - c0 + 1
            if w_ < max(2 * h, 12):
                continue                          # too narrow to be a word: bullets, checkboxes
            if sub[:, c0:c1 + 1].sum() < 0.02 * h * w_:
                continue                          # too sparse: noise
            regions.append((int(c0 / scale), int(r0 / scale), int(w_ / scale) + 1, int(h / scale) + 1))
            area += w_ * h
    if regions and MODE == "block":
        return regions
    if area > (MAX_AREA if max_area is None else max_area) * W * H:
        return None                               # too much to guess at: caller blocks
    return regions
