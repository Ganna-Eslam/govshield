"""A masked PNG or JPEG keeps the original byte length, so the size the page
declared before the upload stays true. Pixels are untouched; only metadata pads.

Run from the repo root:  py -m pytest tests/test_image_same_length.py -q
"""
import io
import os
import sys

import pytest

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVICE_DIR = os.path.join(BASE, "local-service")
if SERVICE_DIR not in sys.path:
    sys.path.insert(0, SERVICE_DIR)

import file_protect  # noqa: E402

Image = pytest.importorskip("PIL.Image")


def _img(fmt):
    buf = io.BytesIO()
    Image.new("RGB", (200, 120), "white").save(buf, fmt)
    return buf.getvalue()


@pytest.mark.parametrize("fmt,ext", [("PNG", ".png"), ("JPEG", ".jpg")])
@pytest.mark.parametrize("extra", [12, 13, 500, 70000])
def test_padded_to_exact_length_and_still_decodes(fmt, ext, extra):
    data = _img(fmt)
    out = file_protect._pad_same_length(data, ext, len(data) + extra)
    assert len(out) == len(data) + extra
    Image.open(io.BytesIO(out)).load()


def test_larger_copy_is_returned_unchanged():
    data = _img("PNG")
    assert file_protect._pad_same_length(data, ".png", len(data) - 5) == data


def test_tiny_png_gap_is_refused():
    data = _img("PNG")
    with pytest.raises(file_protect.Blocked):
        file_protect._pad_same_length(data, ".png", len(data) + 4)
