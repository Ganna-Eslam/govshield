"""خصائص لازم تفضل صح لأي نص: ناتج detect() مفيهوش تداخل (فحساب التغطية في evaluate.py سليم)."""
import pathlib
import random
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent / "privacy-engine"
sys.path.insert(0, str(ROOT / "detection"))
sys.path.insert(0, str(HERE))

import generate_dataset as gd                    # noqa: E402
from detect import detect                        # noqa: E402


def test_detect_output_is_non_overlapping_and_inside_text():
    gd.rng = random.Random(7)
    for template in gd.TEMPLATES * 12:
        text, _ = gd.render(template)
        dets = sorted(detect(text), key=lambda d: d.start)
        for d in dets:
            assert 0 <= d.start < d.end <= len(text) and d.value == text[d.start:d.end]
        for a, b in zip(dets, dets[1:]):
            assert a.end <= b.start, f"overlap: {a.type} {a.start}-{a.end} / {b.type} {b.start}-{b.end}"
