"""Clean up a picture of an ID card so the OCR can read it.

ID cards carry guilloche / wave patterns, noise and a portrait. They confuse the OCR (words are
missed, pattern lines look like unread text) and the page is then refused. This module makes a
clean copy: only the strong dark ink (the printed text) is kept, black on white; the portrait is
replaced by one grey box; faint patterns and noise are dropped.

The cleaned picture is what the rest of the pipeline works on and what is sent on, so the
background and the portrait never leave the computer, and masking/restoring runs on a picture the
OCR can read. Nothing is guessed: ink that is not strong is dropped, never kept.

Needs numpy and Pillow only. Switch: GOVSHIELD_ID_CLEAN = auto (default: only when the plain page
is refused) | always | off
"""
import os

from PIL import Image, ImageFilter

MODE = os.environ.get("GOVSHIELD_ID_CLEAN", "auto")
PHOTO_MIN = 0.012          # share of the page a portrait must cover
PHOTO_SIDE = 0.07          # its shorter side, as a share of the page's shorter side
PHOTO_DENSITY = 0.55       # share of "inked" pixels inside it
MAX_UNREAD = float(os.environ.get("GOVSHIELD_ID_MAX_UNREAD", "0.6"))   # on a cleaned card the unread rest is covered black, so more is tolerated
TARGET_WIDTH = 1800        # small cards are enlarged to about this width for the OCR
GREY = (150, 150, 150)
MIN_PHOTO_PX = 70          # a portrait is at least this wide and tall in the picture's own pixels
MAX_PHOTO_AREA = 0.25      # bigger blobs are whole cards or pages, not a portrait
MIN_PHOTO_AREA = 9000      # ... and covers at least this many pixels (a text block never does both)


def _box_mean(a, k):
    """Mean of a over k x k windows (integral image, no scipy)."""
    import numpy as np
    k |= 1
    p = k // 2
    ap = np.pad(a.astype(np.float32), p, mode="edge")
    c = ap.cumsum(0).cumsum(1)
    c = np.pad(c, ((1, 0), (1, 0)))
    H, W = a.shape
    s = c[k:k + H, k:k + W] - c[:H, k:k + W] - c[k:k + H, :W] + c[:H, :W]
    return s / float(k * k)


def _sep_max(a, k):
    """Sliding max over k x k windows, separable (numpy only)."""
    import numpy as np
    r = k // 2
    out = a.copy()
    for ax in (0, 1):
        src = out
        out = src.copy()
        for d in range(1, r + 1):
            if ax == 0:
                out[d:, :] = np.maximum(out[d:, :], src[:-d, :])
                out[:-d, :] = np.maximum(out[:-d, :], src[d:, :])
            else:
                out[:, d:] = np.maximum(out[:, d:], src[:, :-d])
                out[:, :-d] = np.maximum(out[:, :-d], src[:, d:])
    return out


def _sep_min(a, k):
    return -_sep_max(-a, k)


def _shift_max(m, r):
    import numpy as np
    out = m.copy()
    for d in range(1, r + 1):
        out[d:, :] |= m[:-d, :]; out[:-d, :] |= m[d:, :]
    m2 = out.copy()
    for d in range(1, r + 1):
        m2[:, d:] |= out[:, :-d]; m2[:, :-d] |= out[:, d:]
    return m2


def _dilate(m, r):
    return _shift_max(m, r)


def _erode(m, r):
    return ~_shift_max(~m, r)


def _close(m, r):
    return _erode(_dilate(m, r), r)


def _open(m, r):
    return _dilate(_erode(m, r), r)


def _components(mask):
    """Bounding boxes of 4-connected True regions (iterative flood fill on a small grid)."""
    import numpy as np
    H, W = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    boxes = []
    for y0, x0 in zip(*np.nonzero(mask)):
        if seen[y0, x0]:
            continue
        stack = [(y0, x0)]
        seen[y0, x0] = True
        ys, xs = [y0], [x0]
        while stack:
            y, x = stack.pop()
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = y + dy, x + dx
                if 0 <= ny < H and 0 <= nx < W and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
                    ys.append(ny)
                    xs.append(nx)
        boxes.append((min(xs), min(ys), max(xs) + 1, max(ys) + 1))
    return boxes


def clean_card(img, want_photos=False):
    """-> clean RGB picture (black text on white, portrait as a grey box).
    With want_photos=True returns (picture, [portrait boxes in the picture's own pixels])."""
    import numpy as np
    orig_size = img.size
    g = img.convert("L")
    # work size: small cards are enlarged for the OCR, huge pages are reduced (speed)
    scale = TARGET_WIDTH / float(g.width)
    if max(g.width, g.height) * scale > 2400:
        scale = 2400.0 / max(g.width, g.height)
    if abs(scale - 1.0) > 0.02:
        g = g.resize((max(1, int(g.width * scale)), max(1, int(g.height * scale))), Image.LANCZOS)
    W, H = g.size
    gf = np.asarray(g, dtype=np.int16)
    # background estimate = what is left when thin dark strokes are closed away (on a half-size copy)
    h2, w2 = H // 2, W // 2
    half = gf[:h2 * 2, :w2 * 2].reshape(h2, 2, w2, 2).max(axis=(1, 3))     # max-pool keeps the bright paper
    k = max(5, int(0.02 * max(W, H)) // 2) | 1
    bgh = _sep_min(_sep_max(half, k), k)
    bg = np.asarray(Image.fromarray(bgh.astype(np.uint8)).resize((W, H), Image.BILINEAR), dtype=np.int16)
    diff = np.clip(bg - gf, 0, 255)       # how much darker than around

    # portrait: a big compact blob where the picture is "busy" (works for noisy photos)
    busy = diff >= 18
    cell = max(4, int(0.006 * max(W, H)))
    gh, gw = H // cell, W // cell
    frac = busy[:gh * cell, :gw * cell].reshape(gh, cell, gw, cell).mean(axis=(1, 3))
    grid = _open(_close(frac >= 0.45, 2), 2)   # a textured picture is busy nearly everywhere
    photos = []
    for x0, y0, x1, y1 in _components(grid):
        w, h = (x1 - x0) * cell, (y1 - y0) * cell
        ow, oh = w / scale, h / scale                       # size in the picture's own pixels
        if (w * h >= PHOTO_MIN * W * H and min(w, h) >= PHOTO_SIDE * min(W, H)
                and min(ow, oh) >= MIN_PHOTO_PX and ow * oh >= MIN_PHOTO_AREA
                and 0.5 <= w / float(h) <= 1.2 and w * h <= MAX_PHOTO_AREA * W * H):
            photos.append((x0 * cell, y0 * cell, min(W, x1 * cell), min(H, y1 * cell)))

    # text: keep the dark strokes with their grey levels (the OCR does its own thresholding), drop
    # everything faint (patterns, noise, paper texture); a portrait becomes one grey box
    top = float(np.percentile(diff, 99.7)) or 1.0
    floor = min(max(0.22 * top, 14.0), 60.0)
    gain = 255.0 / max(40.0, 0.6 * top)
    shade = 255.0 - np.clip((diff.astype(np.float32) - floor) * gain, 0, 255)
    for x0, y0, x1, y1 in photos:
        shade[y0:y1, x0:x1] = GREY[0]
    v = shade.astype(np.uint8)
    out = np.stack([v, v, v], axis=-1)
    pic = Image.fromarray(out, "RGB")
    if pic.size != orig_size:                 # the picture keeps its size: callers rely on it
        pic = pic.resize(orig_size, Image.NEAREST if pic.width > orig_size[0] else Image.BICUBIC)
    boxes = [(int(x0 / scale), int(y0 / scale), int(x1 / scale), int(y1 / scale)) for x0, y0, x1, y1 in photos]
    return (pic, boxes) if want_photos else pic


def has_portrait(img):
    """True when the picture holds a portrait-sized textured block (an ID card, a badge, a passport)."""
    return bool(clean_card(img, want_photos=True)[1])
