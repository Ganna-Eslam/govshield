"""LEGACY: النسخة القديمة من فكرة OCR→مناطق. المسار الحالي كله في ocr_engine.py ومبيستخدمش الملف ده؛
بيتحافظ عليه علشان test_ocr_regions.py بس. متضيفش عليه حاجة جديدة.

صور: تحويل الـDetection لمناطق (مستطيلات) على الصورة وتغطيتها.

الفكرة: أي محرك OCR بيرجّع كلمات + مواضعها. بنبني منهم نص، نشغّل عليه detect()، ونرجّع
مستطيل لكل جزء حساس. التغطية بتتم بـPillow (بتمسح الميتاداتا كمان لأن الصورة بتتعاد كتابتها PNG).

حدود لازم تتعرف: لو الـOCR فوّت كلمة أو قرأها غلط، الكاشف مش هيشوفها وتفضل ظاهرة في الصورة.
فالصور أضعف من النصوص والجداول، ومفيش طريقة نتأكد من الصورة الناتجة غير إعادة الـOCR عليها (mask_image بتعمل ده).
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass

_base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _sub in ("detection", "policy"):
    sys.path.insert(0, os.path.join(_base, _sub))

from policy_engine import Action, default_policy  # noqa: E402


class ImageBlocked(RuntimeError):
    """الـPolicy قالت BLOCK (سر في الصورة): الصورة بتترفض. الرسالة مفيهاش القيمة."""


class OcrUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Word:
    text: str
    left: int
    top: int
    width: int
    height: int
    line: int = 0          # رقم السطر (نفس الرقم = نفس السطر)


@dataclass(frozen=True)
class Region:
    type: str              # النوع بس. مفيش قيمة.
    left: int
    top: int
    width: int
    height: int


def build_text(words):
    """كلمات بترتيب القراءة -> (نص, [(start, end) لكل كلمة]). نفس السطر بمسافة، سطر جديد بـ\\n."""
    parts, spans, pos, prev_line = [], [], 0, None
    for w in words:
        if prev_line is not None:
            sep = " " if w.line == prev_line else "\n"
            parts.append(sep)
            pos += 1
        spans.append((pos, pos + len(w.text)))
        parts.append(w.text)
        pos += len(w.text)
        prev_line = w.line
    return "".join(parts), spans


def regions_from_words(words, detector=None, policy=None, pad=2):
    if detector is None:
        from detect import detect as detector      # noqa: PLC0415
    policy = policy or default_policy()
    text, spans = build_text(words)
    regions = []
    for d, act in policy.decide(detector(text)):
        if act is Action.BLOCK:
            raise ImageBlocked(f"{d.type} found in image: image rejected")
        if act is Action.KEEP:
            continue
        hit = [words[i] for i, (s, e) in enumerate(spans) if s < d.end and d.start < e]
        by_line = {}
        for w in hit:                              # مستطيل لكل سطر (الاسم ممكن يتقسم على سطرين)
            by_line.setdefault(w.line, []).append(w)
        for ws in by_line.values():
            l = min(w.left for w in ws) - pad
            t = min(w.top for w in ws) - pad
            r = max(w.left + w.width for w in ws) + pad
            b = max(w.top + w.height for w in ws) + pad
            regions.append(Region(d.type, max(l, 0), max(t, 0), r - max(l, 0), b - max(t, 0)))
    return regions


def redact_image(src, dst, regions, fill=(0, 0, 0)):
    from PIL import Image, ImageDraw               # noqa: PLC0415
    if not str(dst).lower().endswith(".png"):
        raise ValueError("output must be .png")
    with Image.open(src) as im:
        img = im.convert("RGB")                    # إعادة بناء الصورة = مفيش EXIF ولا ميتاداتا
    draw = ImageDraw.Draw(img)
    for r in regions:
        draw.rectangle([r.left, r.top, r.left + r.width - 1, r.top + r.height - 1], fill=fill)
    img.save(dst, format="PNG")
    return dst


def ocr_words(path, lang="ara+eng"):
    """اختياري: Tesseract. محتاج `pip install pytesseract` وبرنامج Tesseract + لغة ara."""
    try:
        import pytesseract                         # noqa: PLC0415
        from PIL import Image                      # noqa: PLC0415
    except ImportError:
        raise OcrUnavailable("pytesseract is not installed") from None
    with Image.open(path) as im:
        d = pytesseract.image_to_data(im, lang=lang, output_type=pytesseract.Output.DICT)
    words, line_ids = [], {}
    for i, t in enumerate(d["text"]):
        if not t.strip() or float(d["conf"][i]) < 0:
            continue
        key = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
        line_ids.setdefault(key, len(line_ids))
        words.append(Word(t, d["left"][i], d["top"][i], d["width"][i], d["height"][i], line_ids[key]))
    return words


def mask_image(src, dst, ocr=ocr_words, detector=None, policy=None, pad=2, verify=True):
    """OCR -> كشف -> تغطية -> (اختياري) OCR تاني على الناتج للتأكد إن مفيش حاجة ظاهرة."""
    words = ocr(src)
    regions = regions_from_words(words, detector, policy, pad)
    redact_image(src, dst, regions)
    result = {"output": dst, "ocr_words": len(words), "regions": len(regions),
              "types": sorted({r.type for r in regions}), "warning": None}
    if not words:
        result["warning"] = "no text recognised: the image could not be checked"
    if verify and words:
        again = regions_from_words(ocr(dst), detector, policy, pad)
        if again:
            os.remove(dst)
            raise ImageBlocked("sensitive text is still readable after masking: image rejected")
    return result
