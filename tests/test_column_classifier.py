"""Phase 2 / أسبوع 1: تصنيف الأعمدة. اختبار لكل نوع (عربي وإنجليزي) + الثقة الواطية."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine-data"))
import _paths  # noqa: F401,E402
from column_classifier import (CODE, CURRENCY, DATE, IDENTIFIER, MEASURE, PERCENT, TEXT,  # noqa: E402
                               apply_user_choice, classify_column, classify_table)

NIDS = ["29801011234567", "29905151234561", "30001011234569", "29512121234563"]


def k(name, vals):
    return classify_column(name, vals)


def test_measure_en_and_ar():
    assert k("quantity", [3, 10, 7, 12]).kind == MEASURE
    assert k("الكمية", ["١٢", "٧", "٣", "٩"]).kind == MEASURE
    assert k("x", ["1,200", "340", "15", "8"]).kind == MEASURE


def test_currency_by_symbol_and_by_name():
    assert k("المبلغ", ["1,500 ج.م", "200 جنيه", "$30", "EGP 90"]).kind == CURRENCY
    c = k("الراتب", [5000, 7200, 6100, 8000])
    assert c.kind == CURRENCY and not c.needs_confirmation


def test_percent():
    assert k("rate", ["12%", "5.5 %", "٣٠٪", "8%"]).kind == PERCENT
    assert k("نسبة النجاح", [0.8, 0.9, 0.75, 0.6]).kind == PERCENT


def test_date_formats_and_year_column():
    assert k("تاريخ الطلب", ["2024-01-15", "2024-02-01", "2023-12-31", "2024-03-09"]).kind == DATE
    assert k("d", ["15/01/2024", "01/02/2024", "٣١/١٢/٢٠٢٣", "09/03/2024"]).kind == DATE
    assert k("السنة", [2019, 2020, 2021, 2022]).kind == DATE
    assert k("d", ["2024-13-45", "2024-99-99", "x", "y"]).kind != DATE


def test_code_by_pattern_and_numeric_with_id_name():
    assert k("ref", ["INV-0012", "INV-0034", "INV-0099", "INV-0101"]).kind == CODE
    c = k("order_id", [1001, 1002, 1003, 1004])
    assert c.kind == CODE and c.needs_confirmation          # أرقام باسم معرّف: محتاج تأكيد


def test_identifier_from_values_and_from_name():
    c = k("col7", NIDS)
    assert c.kind == IDENTIFIER and "NID" in c.sensitive_types and not c.needs_confirmation
    assert k("phone", ["01012345678", "01198765432", "01234567890", "01555555555"]).kind == IDENTIFIER
    assert k("الاسم", ["أحمد", "منى", "يوسف", "سلمى"]).kind == IDENTIFIER
    assert k("email", ["a@x.com", "b@y.org", "c@z.net", "d@w.io"]).kind == IDENTIFIER


def test_text_and_categorical():
    c = k("القسم", ["مبيعات", "مشتريات", "مبيعات", "حسابات", "مبيعات", "حسابات"])
    assert c.kind == TEXT and c.categorical
    long = k("notes", [f"free text number {i} with some words in it" for i in range(80)])
    assert long.kind == TEXT and not long.categorical


def test_low_confidence_asks_for_confirmation():
    mixed = k("misc", ["2024-01-01", "hello", "42", "x", "2024-02-02", "world"])
    assert mixed.needs_confirmation
    assert k("empty", [None, "", None]).needs_confirmation
    conflict = k("تاريخ", ["alpha", "beta", "gamma", "delta"])
    assert conflict.needs_confirmation                       # الاسم بيقول تاريخ والقيم نص


def test_user_choice_overrides():
    c = k("order_id", [1001, 1002, 1003])
    apply_user_choice(c, MEASURE)
    assert c.kind == MEASURE and not c.needs_confirmation


def test_reasons_never_contain_values():
    secret_like = ["29801011234567", "29905151234561", "30001011234569", "29512121234563"]
    c = k("x", secret_like)
    assert not any(v in " ".join(c.reasons) for v in secret_like)


def test_classify_table_with_dataframe():
    import pandas as pd
    df = pd.DataFrame({"الاسم": ["أحمد", "منى", "علي"], "الراتب": [5000, 6000, 7000],
                       "تاريخ التعيين": ["2020-01-01", "2021-02-03", "2022-03-04"]})
    r = classify_table(df)
    assert r["الراتب"].kind == CURRENCY and r["تاريخ التعيين"].kind == DATE
    assert r["الاسم"].kind == IDENTIFIER
