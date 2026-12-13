"""Arabic text is text. The byte-count test used to call a mostly-Arabic UTF-8 file "not text", so a
CSV went to the plain-text path (slow, and not read column by column)."""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVICE_DIR = os.path.join(BASE, "local-service")
if SERVICE_DIR not in sys.path:
    sys.path.insert(0, SERVICE_DIR)

import file_protect  # noqa: E402

ARABIC_CSV = ("اسم,تليفون,القسم\nأحمد حسن,01012345678,الهندسة\n" * 500).encode("utf-8-sig")


def test_arabic_csv_is_a_table():
    assert file_protect.kind_of("text/csv", ARABIC_CSV) == file_protect.KIND_CSV


def test_arabic_text_without_a_mime_type_is_text():
    raw = ("مرحبا، اسمي أحمد حسن وأعمل في الهندسة.\n" * 400).encode("utf-8")
    assert file_protect.kind_of("application/octet-stream", raw) == file_protect.KIND_TEXT


def test_binary_without_null_bytes_is_still_binary():
    raw = bytes(range(1, 256)) * 40
    assert file_protect.kind_of("application/octet-stream", raw) == "binary"
