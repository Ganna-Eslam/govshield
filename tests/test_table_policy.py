"""Tables (xlsx and csv) follow the same policy as text, column by column: a bare CVV, card
expiry or date of birth is caught by its header; a card, CVV, expiry and a plain secret are
removed for good (never stored, never restored); a date of birth and a phone get a token.

Run from the repo root:  py -m pytest tests/test_table_policy.py -q
"""
import csv
import datetime
import io
import os
import sys

import pytest

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVICE_DIR = os.path.join(BASE, "local-service")
if SERVICE_DIR not in sys.path:
    sys.path.insert(0, SERVICE_DIR)

import file_protect  # noqa: E402
from policy_engine import Policy  # noqa: E402

openpyxl = pytest.importorskip("openpyxl")

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CARD = "4111 1111 1111 1111"


@pytest.fixture(autouse=True)
def service_policy():
    previous = file_protect._POLICY          # the local service sets its own at import: put it back
    file_protect.set_policy(Policy.from_json({"types": {"SECRET": "REDACT"}, "hard_block": True}))
    yield
    file_protect.set_policy(previous)


def _xlsx(rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_xlsx_bare_card_cvv_expiry_secret_are_removed_and_dob_phone_are_tokens():
    raw = _xlsx([
        ["Name", "Phone", "Card", "Expiry", "CVV", "DOB", "Password"],
        ["Ahmed Hassan", "01012345678", CARD, "12/28", 123, datetime.date(1990, 5, 12), "Hunter2xyz"],
    ])
    res = file_protect.protect_file_bytes(raw, XLSX, "token", "people.xlsx")
    ws = openpyxl.load_workbook(io.BytesIO(res["bytes"])).active
    row = [c.value for c in ws[2]]
    assert row[2] == "[[REDACTED_CARD]]"
    assert row[3] == "[[REDACTED_CARD_EXPIRY]]"
    assert row[4] == "[[REDACTED_CARD_CVV]]"
    assert row[6] == "[[SECRET_REMOVED]]"
    assert str(row[1]).startswith("[[PHONE_") and str(row[5]).startswith("[[DOB_"), row
    stored = set(map(str, res["mapping"].values()))
    for never in (CARD, "12/28", "123", "Hunter2xyz"):
        assert never not in stored, "a removed value must never be stored"
    assert "01012345678" in res["mapping"].values()
    assert "12/05/1990" in res["mapping"].values()      # the date cell got a token that restores


def test_xlsx_private_key_in_a_cell_stops_the_file():
    raw = _xlsx([["name", "password"],
                 ["Ahmed", "-----BEGIN RSA PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcw\n"
                           "-----END RSA PRIVATE KEY-----"]])
    with pytest.raises(file_protect.Blocked):
        file_protect.protect_file_bytes(raw, XLSX, "token", "k.xlsx")


def test_csv_bare_card_cvv_expiry_secret_are_removed_and_dob_phone_are_tokens():
    raw = ("name,phone,card,expiry,cvv,dob,password\n"
           "Ahmed Hassan,01012345678,%s,12/28,123,12/05/1990,Hunter2xyz\n" % CARD).encode("utf-8")
    res = file_protect.protect_file_bytes(raw, "text/csv", "token", "people.csv")
    assert res["mime_type"] == "text/csv"
    text = res["bytes"].decode("utf-8")
    assert not text.startswith("﻿")
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == ["name", "phone", "card", "expiry", "cvv", "dob", "password"]
    row = rows[1]
    assert row[2] == "[[REDACTED_CARD]]" and row[3] == "[[REDACTED_CARD_EXPIRY]]"
    assert row[4] == "[[REDACTED_CARD_CVV]]" and row[6] == "[[SECRET_REMOVED]]"
    assert row[1].startswith("[[PHONE_") and row[5].startswith("[[DOB_"), row
    stored = set(res["mapping"].values())
    for never in (CARD, "12/28", "123", "Hunter2xyz"):
        assert never not in stored


def test_windows_labels_a_csv_as_excel_and_it_is_still_read_as_a_table():
    raw = "name,cvv\nAhmed,123\n".encode("utf-8")
    res = file_protect.protect_file_bytes(raw, "application/vnd.ms-excel", "token", "a.csv")
    assert list(csv.reader(io.StringIO(res["bytes"].decode("utf-8"))))[1][1] == "[[REDACTED_CARD_CVV]]"
