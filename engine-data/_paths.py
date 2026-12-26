"""بيضيف مجلدات privacy-engine على sys.path (نفس طريقة pipeline.py) من غير ما نلمس pipeline.py."""
import os
import sys

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BASE not in sys.path:
    sys.path.insert(0, _BASE)          # عشان govshield_data (Heba) يتلاقى
for _sub in ("detection", "policy", "vault"):
    _p = os.path.join(_BASE, "privacy-engine", _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)
_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)
