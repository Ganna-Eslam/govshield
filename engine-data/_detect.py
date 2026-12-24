"""غلاف على detect(): بيمرر ml=False لو النسخة بتقبله، وإلا بينادي detect(text) عادي.
(نسخ مختلفة من detect.py في الـ repo ممكن تختلف في الـ signature.)"""
import inspect

import _paths  # noqa: F401
import detect as _detect_module

_HAS_ML = "ml" in inspect.signature(_detect_module.detect).parameters


def safe_detect(text: str):
    return _detect_module.detect(text, ml=False) if _HAS_ML else _detect_module.detect(text)
