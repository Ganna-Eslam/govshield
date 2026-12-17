from datetime import date
from decimal import Decimal

import pytest

from govshield_data.values import is_null, normalize_text, parse_date, parse_number


@pytest.mark.parametrize("raw,expected", [
    ("1250", "1250"), ("1250.50", "1250.50"), ("  42  ", "42"), ("-7.5", "-7.5"), ("+3", "3"),
    ("١٢٣٤", "1234"), ("١٬٢٥٠٫٥٠", "1250.50"), ("۱۲۳", "123"),
    ("1,234", "1234"), ("1,234,567", "1234567"), ("12,5", "12.5"), ("1.234", "1.234"),
    ("1.234,56", "1234.56"), ("1,234.56", "1234.56"), ("1.234.567", "1234567"),
    ("15%", "15"), ("١٥٪", "15"), ("(50)", "-50"), ("−50", "-50"),
    ("EGP 1,500", "1500"), ("1500 جنيه", "1500"), ("$99.99", "99.99"), ("1٬500 ج.م", "1500"),
    ("1\u00a0500", "1500"),
])
def test_parse_number_ok(raw, expected):
    assert parse_number(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", [
    "abc", "12abc", "1e5", "1,2,3", "1.2.3", "--5", "", "-", "N/A", "غير متوفر", "٬", ".", "1,234,5",
    "9" * 80, None, float("nan"), float("inf"), True, [], {},
])
def test_parse_number_rejects(raw):
    assert parse_number(raw) is None


def test_parse_number_native_types():
    assert parse_number(5) == Decimal(5)
    assert parse_number(0.1) == Decimal("0.1")          # not 0.1000000000000000055...
    assert parse_number(Decimal("2.50")) == Decimal("2.50")


@pytest.mark.parametrize("raw,expected", [
    ("2025-04-03", date(2025, 4, 3)), ("03/04/2025", date(2025, 4, 3)),     # day first
    ("٠٣/٠٤/٢٠٢٥", date(2025, 4, 3)), ("2025/04/03", date(2025, 4, 3)),
    ("2025-04-03T10:20:00", date(2025, 4, 3)), ("03-04-2025", date(2025, 4, 3)),
])
def test_parse_date_ok(raw, expected):
    assert parse_date(raw) == expected


@pytest.mark.parametrize("raw", ["31/02/2025", "yesterday", "", "13/13/2025", 20250403, None])
def test_parse_date_rejects(raw):
    assert parse_date(raw) is None


def test_is_null():
    for v in (None, float("nan"), "", "  ", "-", "N/A", "null", "لا يوجد", "غير متوفر"):
        assert is_null(v)
    for v in (0, "0", "abc", "-5", False):
        assert not is_null(v)


def test_normalize_text_merges_spellings_but_not_words():
    assert normalize_text("أحمد") == normalize_text("احمد") == normalize_text("إحمد")
    assert normalize_text("مُحَمَّد") == normalize_text("محمد")
    assert normalize_text("علي") == normalize_text("على")
    assert normalize_text("  Cairo  ") == normalize_text("cairo")
    assert normalize_text("القاهرة") != normalize_text("القاهره")      # ة and ه stay different
