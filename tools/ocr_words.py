"""What does the OCR read in one image, and why does a box end up [[HIDDEN]]?
Usage: python tools/ocr_words.py path\\to\\image.png"""
import os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "privacy-engine" / "files"))
sys.path.insert(0, str(ROOT / "privacy-engine"))
from PIL import Image
import ocr_engine, ocr_ink, ocr_preprocess

img = ocr_engine._load_image(sys.argv[1]) if hasattr(ocr_engine, "_load_image") else Image.open(sys.argv[1])
prep = ocr_preprocess.prepare(img)
read = []
for kind in ocr_engine.PASSES + ocr_engine.SPARSE_PASS:
    lines = ocr_engine._ocr_words(img, kind, prep)
    print(f"--- pass {kind}")
    for ln in lines:
        print("  ", " | ".join(f"{w.text}({int(w.conf)})" for w in ln), f" y={ln[0].top}")
        read += [w for w in ln if kind in ocr_engine.PASSES or w.conf >= ocr_engine.MIN_WORD_CONF]
found = ocr_ink.find_unread(img, read, None)
print("--- unread ink boxes (left, top, w, h):", found)
pt = ocr_engine._configure()
for b in found or []:
    print("   harmless re-read:", b, ocr_engine._harmless_box(pt, img, *b))

from PIL import ImageOps
print("--- psm 13 read of each unread box (2x, white border):")
for l, t, w, h in found or []:
    pad = max(6, h // 3)
    crop = ImageOps.grayscale(img.crop((max(0, l - pad), max(0, t - pad), min(img.width, l + w + pad), min(img.height, t + h + pad))))
    crop = ImageOps.expand(crop.resize((crop.width * 2, crop.height * 2)), border=30, fill=255)
    d = pt.image_to_data(crop, lang=ocr_engine.LANGS, config="--psm 13", output_type=pt.Output.DICT)
    words = [(d["text"][i], int(float(d["conf"][i]))) for i in range(len(d["text"])) if (d["text"][i] or "").strip()]
    print("  ", (l, t, w, h), words)
