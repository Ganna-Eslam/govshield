import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (os.path.join(BASE, "privacy-engine"),):
    if p not in sys.path:
        sys.path.insert(0, p)

import pytest  # noqa: E402
import pipeline  # noqa: E402


def salary_values(text):
    with pipeline.rules_only():
        return [d.value for d in pipeline.detect(text) if d.type == "SALARY"]


@pytest.mark.parametrize("text", [
    "\u0631\u0627\u062a\u0628\u064a 1000 \u0641\u064a \u0627\u0644\u0634\u0647\u0631",
    "\u0645\u0631\u062a\u0628\u064a 12000 \u062c\u0646\u064a\u0647",
    "\u0645\u0631\u062a\u0628\u0643 5000 \u0643\u0627\u0645 \u0641\u064a \u0627\u0644\u0633\u0646\u0629",
    "\u0631\u0627\u062a\u0628 8000 \u0634\u0647\u0631\u064a\u0627",
    "my salary is 7000 per month",
    "his wage is 4500",
])
def test_salary_forms_are_masked(text):
    vals = salary_values(text)
    assert len(vals) == 1 and vals[0].isdigit()


def test_plain_numbers_stay_visible():
    assert salary_values("\u0627\u0634\u062a\u0631\u064a\u062a 1000 \u0643\u064a\u0644\u0648 \u0623\u0631\u0632") == []
    assert salary_values("\u0631\u0627\u062a\u0628 \u0634\u0647\u0631 \u0648\u0627\u062d\u062f") == []


def amounts(text):
    with pipeline.rules_only():
        return sorted(d.value for d in pipeline.detect(text) if d.type == "SALARY")


@pytest.mark.parametrize("text,expected", [
    ("I earn 5000 a month", ["5000"]),
    ("income 3000$ per month", ["3000"]),
    ("\u0628\u0642\u0628\u0636 7000 \u062c\u0646\u064a\u0647 \u0634\u0647\u0631\u064a\u0627", ["7000"]),
    ("\u062f\u062e\u0644\u064a 12k", ["12k"]),
    ("bonus $2,500", ["2,500"]),
])
def test_pay_words_mask_the_amount(text, expected):
    assert amounts(text) == expected


@pytest.mark.parametrize("text", [
    "The total is 4,200 EGP for 3 items",
    "\u0627\u0644\u0633\u0639\u0631 1,500 \u062c\u0646\u064a\u0647 \u0634\u0627\u0645\u0644 \u0627\u0644\u0636\u0631\u064a\u0628\u0629",
    "paid 1000$ for the phone",
    "I have 1000 files",
])
def test_prices_without_pay_words_stay(text):
    assert amounts(text) == []
