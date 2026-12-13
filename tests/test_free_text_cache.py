"""A value that repeats in a table is analysed once, and the result does not change."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for sub in ("privacy-engine/files", "privacy-engine/detection", "privacy-engine/masking", "privacy-engine/policy"):
    p = os.path.abspath(os.path.join(HERE, "..", *sub.split("/")))
    if p not in sys.path:
        sys.path.insert(0, p)

import file_masker  # noqa: E402


def test_repeated_text_is_detected_once(monkeypatch):
    file_masker._free_text_dets.cache_clear()
    calls = []
    real = file_masker.detect

    def counting(text, *a, **k):
        calls.append(text)
        return real(text, *a, **k)

    monkeypatch.setattr(file_masker, "detect", counting)
    for _ in range(5):
        file_masker._free_text_dets("Engineering")
    assert calls.count("Engineering") == 1


def test_cached_result_equals_fresh_result():
    file_masker._free_text_dets.cache_clear()
    text = "call 01012345678 or write a@example.com"
    first = file_masker._free_text_dets(text)
    file_masker._free_text_dets.cache_clear()
    again = file_masker._free_text_dets(text)
    assert [(d.type, d.start, d.end) for d in first] == [(d.type, d.start, d.end) for d in again]
    assert first, "the phone number and the email must still be found"
