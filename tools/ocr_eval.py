"""Measure the OCR protection on synthetic pages with automatic ground truth (fake data only).

    python tools/ocr_eval.py                 # all pages x all variants
    python tools/ocr_eval.py --quick         # 2 pages x (clean, photo)
    python tools/ocr_eval.py --save out_dir  # also write the original/protected images to look at

For every sensitive value the exact box is known (it is drawn by this script). The page goes through
ocr_engine.protect_image_obj (token mode, the same call the service uses), then per value:
  leaked         values still readable when the PROTECTED picture is OCR'd again (a value counts when its text,
                 or any word of it with 4+ letters that is not also plain page text, comes back)  <- what matters
  over_redaction share of the changed pixels that are NOT near a sensitive value (labels, plain words)
  blocked        the engine refused the page (fails closed: nothing is sent, not a leak)
  time           seconds per page
Variants: clean, skew (3 degrees), noisy, lowres, photo (shadow + blur + noise + JPEG + slight tilt).
Run it before and after a change and compare the numbers.
"""
import argparse
import io
import json
import os
import random
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "privacy-engine" / "files"))
sys.path.insert(0, str(BASE / "privacy-engine" / "detection"))
sys.stdout.reconfigure(encoding="utf-8")

FONTS = [os.environ.get("GOVSHIELD_TEST_FONT", ""), "C:/Windows/Fonts/tahoma.ttf", "C:/Windows/Fonts/arial.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
FONT = next((p for p in FONTS if p and os.path.exists(p)), None)
RAQM = features.check("raqm") and os.environ.get("GOVSHIELD_EVAL_NO_RAQM") != "1"


def shape(text, rtl):
    """With raqm Pillow shapes and reorders Arabic itself; without it the text is prepared here (as tests/test_ocr.py does)."""
    if RAQM or not rtl and not any("\u0600" <= c <= "\u06ff" for c in text):
        return text
    import arabic_reshaper
    from bidi.algorithm import get_display
    return get_display(arabic_reshaper.reshape(text))

# (label, value, kind, rtl). kind None = plain text (not sensitive)
PAGES = {
    "en_form": [("Employee Information Form", None, None, False), ("Full name:", "Omar Khaled Mansour", "PERSON", False),
                ("Phone:", "01012345678", "PHONE", False), ("Email:", "omar.mansour@example.com", "EMAIL", False),
                ("National ID:", "29001011234567", "NID", False), ("Address:", "15 Tahrir Street, Cairo", "ADDRESS", False),
                ("Department:", "Accounting", None, False), ("The request will be reviewed within five working days.", None, None, False)],
    "ar_form": [("استمارة بيانات موظف", None, None, True), ("الاسم:", "سارة محمود عبد الله", "PERSON", True),
                ("رقم الهاتف:", "01123456789", "PHONE", True), ("الرقم القومي:", "29503120100015", "NID", True),
                ("العنوان:", "24 شارع الجمهورية، المنصورة", "ADDRESS", True), ("الوظيفة:", "محاسب", None, True),
                ("سيتم مراجعة الطلب خلال خمسة أيام عمل.", None, None, True)],
    "mixed": [("طلب فتح حساب - Account Request", None, None, False), ("Name:", "Mona Adel Hassan", "PERSON", False),
              ("الاسم:", "يوسف إبراهيم سعيد", "PERSON", True), ("Email:", "mona.adel@example.org", "EMAIL", False),
              ("الهاتف:", "01234567890", "PHONE", True), ("City:", "Alexandria", None, False)],
}
QUICK_PAGES, QUICK_VARIANTS = ("en_form", "ar_form"), ("clean", "photo")


def draw_page(rows, width=1400, size=40):
    font = ImageFont.truetype(FONT, size, layout_engine=ImageFont.Layout.RAQM if RAQM else ImageFont.Layout.BASIC)
    img = Image.new("RGB", (width, 120 + len(rows) * int(size * 2.4)), "white")
    d = ImageDraw.Draw(img)
    boxes, y = [], 70
    for label, value, kind, rtl in rows:
        kw = {"direction": "rtl" if rtl else "ltr"} if RAQM else {}
        shown_label = shape(label, rtl)
        shown_value = shape(value, rtl) if value else value
        if rtl:
            lb = d.textbbox((width - 90, y), shown_label, font=font, anchor="ra", **kw)
            d.text((width - 90, y), shown_label, font=font, fill="black", anchor="ra", **kw)
            if value:
                x = lb[0] - 24
                vb = d.textbbox((x, y), shown_value, font=font, anchor="ra", **kw)
                d.text((x, y), shown_value, font=font, fill="black", anchor="ra", **kw)
        else:
            lb = d.textbbox((90, y), shown_label, font=font, anchor="la", **kw)
            d.text((90, y), shown_label, font=font, fill="black", anchor="la", **kw)
            if value:
                x = lb[2] + 24
                vb = d.textbbox((x, y), shown_value, font=font, anchor="la", **kw)
                d.text((x, y), shown_value, font=font, fill="black", anchor="la", **kw)
        if value and kind:
            boxes.append({"kind": kind, "text": value, "box": (vb[0] - 3, vb[1] - 3, vb[2] + 3, vb[3] + 3)})
        y += int(size * 2.4)
    return img, boxes


def _rotate(img, angle, fill):
    return img.rotate(angle, expand=True, resample=Image.BICUBIC, fillcolor=fill)


def _scale(img, k, resample):
    return img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), resample)


def geom(variant, img, is_mask):
    """The geometric part of a variant; applied to the page and to each value mask alike."""
    fill = 0 if is_mask else (255, 255, 255)
    res = Image.NEAREST if is_mask else Image.BICUBIC
    if variant == "skew":
        return _rotate(img, 3.0, fill)
    if variant == "lowres":
        return _scale(img, 0.45, res)
    if variant == "photo":
        return _scale(_rotate(img, 2.0, fill), 0.6, res)
    return img


def photometric(variant, img, rng):
    if variant not in ("noisy", "photo"):
        return img
    a = np.asarray(img).astype(np.float32)
    if variant == "photo":
        h, w = a.shape[:2]
        shade = np.linspace(0.78, 1.0, w)[None, :, None] * np.linspace(0.9, 1.0, h)[:, None, None]
        a = a * shade
    a += np.random.default_rng(rng.randint(0, 10**6)).normal(0, 18 if variant == "noisy" else 9, a.shape)
    out = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    out = out.filter(ImageFilter.GaussianBlur(1.2 if variant == "photo" else 0.8))
    if variant == "photo":
        buf = io.BytesIO(); out.save(buf, "JPEG", quality=55); out = Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
    return out


def build_case(page, variant, seed=3):
    rng = random.Random(seed)
    base, boxes = draw_page(PAGES[page])
    masks = []
    for b in boxes:
        m = Image.new("L", base.size, 0)
        ImageDraw.Draw(m).rectangle(b["box"], fill=255)
        masks.append(np.asarray(geom(variant, m, True)) > 127)
    img = photometric(variant, geom(variant, base, False), rng)
    return img, boxes, masks


def _norm(t):
    return "".join(ch for ch in str(t).lower() if ch.isalnum())


def plain_words_of(page):
    """Words of the page that are not sensitive (labels, departments...): they may stay and do not count as a leak."""
    out = set()
    for label, value, kind, _rtl in PAGES[page]:
        for part in [label] + ([value] if value and not kind else []):
            out |= {_norm(w) for w in part.split() if _norm(w)}
    return out


def readback_leaks(out, boxes, plain_words):
    """Values that can still be read from the protected picture (OCR read-back, same engine passes as the product)."""
    import ocr_engine, ocr_preprocess
    prep = ocr_preprocess.prepare(out)
    text = ""
    for kind in ocr_engine.PASSES:
        text += " " + ocr_engine._build_text(ocr_engine._ocr_words(out, kind, prep))
    flat = _norm(text)
    words = {_norm(w) for w in text.split()}
    leaked = []
    for b in boxes:
        v = _norm(b["text"])
        hit = v in flat or any(len(w) >= 4 and w not in plain_words and w in words
                               for w in (_norm(x) for x in b["text"].replace("،", " ").split()))
        if hit:
            leaked.append(b["text"])
    return leaked


def evaluate(img, boxes, masks, engine, plain_words):
    from ocr_engine import ImageVault, OcrBlocked
    t = time.time()
    try:
        out, _types = engine.protect_image_obj(img, mode="token", vault=ImageVault())
    except OcrBlocked as e:
        return {"blocked": str(e), "time": time.time() - t}, None
    dt = time.time() - t
    a, b = np.asarray(img.convert("RGB")).astype(np.int16), np.asarray(out.convert("RGB").resize(img.size)).astype(np.int16)
    changed = np.abs(a - b).max(axis=2) > 40
    leaked = readback_leaks(out, boxes, plain_words)
    union = np.zeros_like(changed)
    for m in masks:
        union |= m
    near = np.asarray(Image.fromarray(union.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(25))) > 0
    over = float((changed & ~near).sum() / max(1, changed.sum()))
    return {"leaked": leaked, "over": over, "time": dt}, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--save", help="folder for the original/protected images")
    ap.add_argument("--json", help="write the numbers to this file")
    ap.add_argument("--debug", action="store_true", help="print which words became [[HIDDEN]] and which items got tokens")
    a = ap.parse_args()
    if not FONT:
        sys.exit("needs an Arabic font: set GOVSHIELD_TEST_FONT to a .ttf that has Arabic (tahoma.ttf, arial.ttf)")
    if not RAQM:
        try:
            import arabic_reshaper, bidi.algorithm  # noqa: F401
        except ImportError:
            sys.exit("Pillow has no raqm here: install  python -m pip install arabic-reshaper python-bidi")
    import ocr_engine
    ok, why = ocr_engine.ocr_ready()
    if not ok:
        sys.exit(f"OCR not ready: {why}")
    if a.debug:
        _real = ocr_engine._render_token_page

        def _spy(img, entities, black_words, all_words, vault, trusted=None):
            print("   tokens:", [(e.type, e.value) for e in entities])
            print("   hidden :", [(w.text, int(w.conf), w.width, w.height) for w in black_words])
            return _real(img, entities, black_words, all_words, vault, trusted)
        ocr_engine._render_token_page = _spy
        _cover = ocr_engine._cover_words

        def _cover_spy(img, words, *a, **k):
            print("   REPAIR covers:", [(w.text, int(w.conf)) for w in words])
            return _cover(img, words, *a, **k)
        ocr_engine._cover_words = _cover_spy
        _an = ocr_engine._analyze

        def _an_spy(lines):
            res = _an(lines)
            seen = [(e.type, e.value) for e in res[0] if any(("\u0600" <= c <= "\u06ff") for c in e.value)]
            if seen:
                print("   analyze finds:", seen)
            return res
        ocr_engine._analyze = _an_spy
    pages = QUICK_PAGES if a.quick else tuple(PAGES)
    variants = QUICK_VARIANTS if a.quick else ("clean", "skew", "noisy", "lowres", "photo")
    if a.save:
        Path(a.save).mkdir(parents=True, exist_ok=True)
    rows = []
    print(f"{'page':9} {'variant':7} {'values':>6} {'leaked':>7} {'over':>6} {'time':>6}  note")
    for p in pages:
        plain = plain_words_of(p)
        for v in variants:
            img, boxes, masks = build_case(p, v)
            res, out = evaluate(img, boxes, masks, ocr_engine, plain)
            if "blocked" in res:
                print(f"{p:9} {v:7} {len(boxes):6} {'-':>7} {'-':>6} {res['time']:5.1f}s  BLOCKED (safe): {res['blocked']}")
                rows.append({"page": p, "variant": v, "blocked": res["blocked"]})
                continue
            lk = res["leaked"]
            print(f"{p:9} {v:7} {len(boxes):6} {len(lk):>4}/{len(boxes):<2} {res['over']:6.2f} {res['time']:5.1f}s  "
                  + (f"STILL READABLE: {lk}" if lk else ""))
            rows.append({"page": p, "variant": v, "values": len(boxes), "leaked": lk, "over": res["over"], "time": res["time"]})
            if a.save:
                img.save(Path(a.save) / f"{p}_{v}_original.png"); out.save(Path(a.save) / f"{p}_{v}_protected.png")
    done = [r for r in rows if "blocked" not in r]
    if done:
        tot, lk = sum(r["values"] for r in done), sum(len(r["leaked"]) for r in done)
        print(f"\nTOTAL: {lk}/{tot} values still readable ({100 * lk / max(1, tot):.1f}%);  pages with a leak: "
              f"{sum(1 for r in done if r['leaked'])}/{len(done)};  over-redaction {np.mean([r['over'] for r in done]):.2f};  "
              f"time {np.mean([r['time'] for r in done]):.1f}s/page;  blocked pages: {len(rows) - len(done)}/{len(rows)}")
    if a.json:
        Path(a.json).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
