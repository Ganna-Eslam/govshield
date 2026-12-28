"""How many sensitive values stay visible after the OCR firewall, on made-up pages that look more like
real scans and phone photos. Run from the repo root:

    python eval/ocr_bakeoff/privacy_eval.py [--out FOLDER]

Every value is drawn at a known place and the same geometric damage is applied to a mask of it, so
"hidden" is measured, not read by eye: at least 75% of the value's box is black in the output.
"blocked" = the engine wrote no file (safe, but the user gets nothing).
Names are not measured (they need the NER models). All data is fake; needs Tesseract ara+eng and a
font with Arabic (DejaVu Sans or GOVSHIELD_EVAL_FONT) and Pillow with raqm.
"""
import argparse
import io
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _sub in ("privacy-engine", "privacy-engine/files", "privacy-engine/detection", "privacy-engine/masking",
             "privacy-engine/validation", "privacy-engine/vault", "privacy-engine/policy"):
    sys.path.insert(0, str(ROOT / _sub))
os.environ.setdefault("GOVSHIELD_NER_MODEL", "none")
os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")
os.environ.setdefault("GOVSHIELD_GLINER_MODEL", "none")

import numpy as np                                                    # noqa: E402
from PIL import Image, ImageDraw, ImageFilter, ImageFont, features    # noqa: E402

FONT = os.environ.get("GOVSHIELD_EVAL_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
W, H = 1240, 900
AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
NID, PHONE = "29001010112345", "01012345678"
EMAIL, CARD, IBAN = "test.user@example.com", "4111 1111 1111 1111", "EG380019000500000000263180002"

LAYOUTS = {   # (label, value or None, value kind)
    "english": [("Application form (test data)", None, None), ("National ID:", NID, "NATIONAL_ID"),
                ("Mobile:", PHONE, "PHONE"), ("Email:", EMAIL, "EMAIL"), ("Card number:", CARD, "CARD"),
                ("IBAN:", IBAN, "IBAN"), ("Thank you for your business", None, None)],
    "arabic": [("استمارة طلب تجريبية", None, None), ("الرقم القومي:", NID.translate(AR_DIGITS), "NATIONAL_ID"),
               ("رقم الموبايل:", PHONE.translate(AR_DIGITS), "PHONE"), ("البريد الإلكتروني:", EMAIL, "EMAIL"),
               ("شكرا لتعاملكم معنا", None, None)],
    "mixed": [("طلب فتح حساب - Account request", None, None), ("الرقم القومي:", NID, "NATIONAL_ID"),
              ("Mobile / الموبايل:", PHONE, "PHONE"), ("Email:", EMAIL, "EMAIL"), ("IBAN:", IBAN, "IBAN"),
              ("يرجى مراجعة البيانات قبل الإرسال", None, None)],
}


def page(layout):
    img, masks = Image.new("RGB", (W, H), "white"), []
    draw, font = ImageDraw.Draw(img), ImageFont.truetype(FONT, 34)
    rtl = layout == "arabic"
    for i, (label, value, kind) in enumerate(LAYOUTS[layout]):
        y = 70 + i * 110
        arabic = any("\u0600" <= c <= "\u06ff" for c in label)
        kw = {"direction": "rtl"} if arabic else {}
        lw = draw.textlength(label, font=font, **kw)
        lx = W - 80 - lw if rtl else 80
        draw.text((lx, y), label, font=font, fill="black", **kw)
        if value:
            vw = draw.textlength(value, font=font, direction="ltr")
            x = lx - 30 - vw if rtl else lx + lw + 30
            draw.text((x, y), value, font=font, fill="black", direction="ltr")
            mask = Image.new("L", (W, H), 0)
            ImageDraw.Draw(mask).rectangle(draw.textbbox((x, y), value, font=font, direction="ltr"), fill=255)
            masks.append((kind, mask))
    return img, masks


def _each(img, masks, fn_img, fn_mask=None):
    return fn_img(img), [(k, (fn_mask or fn_img)(m)) for k, m in masks]


def tilt(img, masks, deg=5):
    return _each(img, masks, lambda i: i.rotate(deg, Image.BICUBIC, fillcolor="white"),
                 lambda m: m.rotate(deg, Image.NEAREST))


def perspective(img, masks):
    quad = (0, 0, 40, H, W - 40, H - 20, W, 30)        # a page photographed slightly from below
    f = lambda i, fill: i.transform((W, H), Image.QUAD, quad, Image.BICUBIC, fillcolor=fill)
    return _each(img, masks, lambda i: f(i, "white"), lambda m: f(m, 0))


def shadow(img, masks):
    ramp = np.linspace(1.0, 0.45, W)[None, :, None]
    return Image.fromarray((np.array(img) * ramp).astype(np.uint8)), masks


def noise(img, masks):
    rng = np.random.default_rng(7)
    a = np.array(img).astype(float) + rng.normal(0, 18, (H, W))[:, :, None]
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)), masks


def blur(img, masks):
    return img.filter(ImageFilter.GaussianBlur(1.6)), masks


def jpeg(img, masks, q=18):
    b = io.BytesIO()
    img.save(b, "JPEG", quality=q)
    return Image.open(b).convert("RGB"), masks


def low_res(img, masks):
    return img.resize((W // 2, H // 2), Image.BILINEAR), [(k, m.resize((W // 2, H // 2), Image.NEAREST)) for k, m in masks]


def chain(*steps):
    def run(img, masks):
        for s in steps:
            img, masks = s(img, masks)
        return img, masks
    return run


VARIANTS = {"clean": chain(), "tilt": tilt, "perspective": perspective, "shadow": shadow, "noise": noise,
            "blur": blur, "jpeg": jpeg, "low_res": low_res,
            "phone_photo": chain(perspective, shadow, blur, noise, lambda i, m: jpeg(i, m, 35))}
PDF_VARIANTS = ("clean", "tilt", "phone_photo")


def output_pixels(path, size):
    if path.suffix == ".pdf":
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(path.read_bytes())
        img = doc[0].render(scale=150 / 72).to_pil()
        doc.close()
    else:
        img = Image.open(path)
    return np.array(img.convert("L").resize(size))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, help="keep the pages and results here (default: a temporary folder)")
    args = ap.parse_args()
    if not features.check("raqm"):
        print("Pillow has no raqm: Arabic pages would be drawn wrong.")
        return 1
    import ocr_engine
    ok, why = ocr_engine.ocr_ready()
    if not ok:
        print(why)
        return 1
    out = args.out or Path(tempfile.mkdtemp(prefix="gs-ocr-eval-"))
    out.mkdir(parents=True, exist_ok=True)

    rows = []
    for layout in LAYOUTS:
        for fmt, names in (("png", VARIANTS), ("pdf", PDF_VARIANTS)):
            for name in names:
                img, masks = VARIANTS[name](*page(layout))
                src = out / f"{layout}-{name}-in.{fmt}"
                dst = out / f"{layout}-{name}-out.{fmt}"
                img.save(src, resolution=150) if fmt == "pdf" else img.save(src)
                t = time.time()
                try:
                    ocr_engine.protect_file(str(src), str(dst), mode="redact")
                except ocr_engine.OcrBlocked as e:
                    rows.append((layout, name, fmt, "blocked", str(e), [], time.time() - t))
                    continue
                pix = output_pixels(dst, img.size)
                seen = [k for k, m in masks if (pix[np.array(m) > 127] < 30).mean() < 0.75]
                rows.append((layout, name, fmt, "written", "", [(k, k not in seen) for k, _ in masks], time.time() - t))

    print(f"{'page':28} {'result':8} {'hidden':>7} {'sec':>5}  visible / reason")
    total = hidden = blocked = 0
    for layout, name, fmt, state, why, values, sec in rows:
        visible = [k for k, h in values if not h]
        total += len(values)
        hidden += len(values) - len(visible)
        blocked += state == "blocked"
        score = f"{len(values) - len(visible)}/{len(values)}" if values else "-"
        print(f"{layout + ' ' + name + ' ' + fmt:28} {state:8} {score:>7} {sec:5.1f}  {why or ', '.join(visible)}")
    print(f"\npages: {len(rows)}, written: {len(rows) - blocked}, blocked: {blocked}")
    print(f"values on written pages: {total}, hidden: {hidden}, STILL VISIBLE: {total - hidden}")
    print("files:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
