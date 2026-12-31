import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (os.path.join(BASE, "privacy-engine", "files"), os.path.join(BASE, "privacy-engine", "detection"),
          os.path.join(BASE, "privacy-engine")):
    if p not in sys.path:
        sys.path.insert(0, p)

from file_masker import classify_header  # noqa: E402


def test_city_like_columns_are_addresses():
    for h in ("city", "City", "المدينة", "مدينة", "المحافظة", "governorate", "district", "Town"):
        assert classify_header(h) == "ADDRESS", h


def test_other_columns_are_unchanged():
    assert classify_header("salary") == "SALARY"
    assert classify_header("name") == "PERSON"
    assert classify_header("address") == "ADDRESS"
