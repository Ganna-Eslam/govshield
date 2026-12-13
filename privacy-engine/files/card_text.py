"""ID card (picture or PDF) -> a plain text file with the important data, read locally.

The card is cleaned first (id_card.clean_card: patterns, noise and the portrait removed), read with
the OCR, and the values GovShield cares about (name, address, national ID, phone, ...) are listed
at the top of a .txt, followed by the text as read. That text then goes through the normal text
masking, and the AI's reply is restored from the token map. The picture itself is never sent, so
the face cannot leave.

Nothing here writes to disk or logs: callers decide what to save.
"""
import os
import sys

_here = os.path.dirname(os.path.abspath(__file__))
for _p in (_here, os.path.join(_here, "..", "detection")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import id_card  # noqa: E402
import ocr_engine  # noqa: E402
from detect import detect  # noqa: E402
from file_masker import _resolve, find_addresses  # noqa: E402
from ocr_rules import TOKENIZABLE, extra_detections, ocr_fix, value_ok  # noqa: E402

HEADER = "GovShield ID card data (read locally from the card; the picture is not sent)"


def _pages(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in ocr_engine.PDF_EXTS:
        for img, _w, _h in ocr_engine._pdf_pages(path):
            yield img
    elif ext in ocr_engine.IMAGE_EXTS:
        yield ocr_engine._load_image(path)
    else:
        raise ocr_engine.OcrBlocked("unsupported file type")


def _read_lines(img):
    """The OCR pass that read the most, as a list of text lines."""
    best, best_score = [], -1.0
    for kind in ocr_engine.PASSES:
        lines = ocr_engine._ocr_words(img, kind)
        words = [w for ln in lines for w in ln]
        if not words:
            continue
        score = len(words) * (sum(w.conf for w in words) / len(words))
        if score > best_score:
            best, best_score = lines, score
    return [" ".join(w.text for w in ln) for ln in best if ln]


BLACKED = "[[UNREADABLE_NUMBER]]"


def safe_text(text):
    """The OCR text, prepared for the normal text masker (same OCR rules as the picture path).

    The text masker is written for clean text, so a phone read as "O1O 1234 5678", a card with
    one wrong digit or a long number no pattern knows would pass straight through it. So here:
      R1  digit look-alikes inside a mostly-numeric run are turned into digits (the masker then
          finds the phone/ID as usual and gives it a token);
      R2/R3  long numbers and IBAN-shaped text that no detector covers are replaced by a fixed
          marker (no mapping, never restored), the same as the black boxes on a picture."""
    fixed = ocr_fix(text)
    dets = _resolve(detect(fixed) + find_addresses(fixed), fixed)
    extras = extra_detections(fixed, fixed, dets)
    out = fixed
    for d in sorted(extras, key=lambda d: d.start, reverse=True):
        out = out[:d.start] + BLACKED + out[d.end:]
    return out


def _fields(text):
    """The "important data" list. Only values that may get a token and pass their structure
    check are listed with their value; nothing else is repeated here."""
    dets = _resolve(detect(text) + find_addresses(text), text)
    for d in dets:
        d.value = text[d.start:d.end]
    seen, out = set(), []
    for d in sorted(dets, key=lambda d: d.start):
        if d.type not in TOKENIZABLE or not value_ok(d):
            continue
        key = (d.type, " ".join(d.value.split()))
        if key in seen:
            continue
        seen.add(key)
        out.append("%s: %s" % (d.type, " ".join(d.value.split())))
    return out


def card_to_text(path):
    """-> text of the whole file (every page). Raises OcrBlocked when nothing can be read."""
    parts = [HEADER, ""]
    n = 0
    for n, img in enumerate(_pages(path), 1):
        clean = id_card.clean_card(img)
        lines = _read_lines(clean)
        if not lines:
            raise ocr_engine.OcrBlocked("no readable text found on page %d" % n)
        text = safe_text("\n".join(lines))
        parts.append("=== page %d: important data ===" % n)
        parts.extend(_fields(text) or ["(nothing recognised)"])
        parts += ["", "=== page %d: text as read ===" % n, text, ""]
    if not n:
        raise ocr_engine.OcrBlocked("no pages")
    return "\n".join(parts)


def restore(text, mapping):
    """Put the real values back in an AI reply (longest token first)."""
    for token in sorted(mapping, key=len, reverse=True):
        text = text.replace(token, mapping[token])
    return text


def verify_masked(masked):
    """Last check on the text that is about to be sent: nothing sensitive may still be readable
    in it (same rules as the picture path). Raises OcrBlocked, so nothing is written."""
    if ocr_engine._leftover(masked):
        raise ocr_engine.OcrBlocked("sensitive pattern still readable in the masked card text")
