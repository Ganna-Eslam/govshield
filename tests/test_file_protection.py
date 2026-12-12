import logging
import zipfile
from io import BytesIO

import openpyxl
import pymupdf
import pytest
from openpyxl.formatting.rule import FormulaRule
from openpyxl.worksheet.datavalidation import DataValidation

from core.exceptions import GovShieldError
from core.logging_utils import PIISanitizingFilter
from guards.file_validator import validate_file_before_read
from processors.pdf_processor import protect_pdf_bytes
from processors.txt_processor import protect_txt_bytes
from processors.xlsx_processor import protect_xlsx_bytes


def test_txt_arabic_english_mixed_protection():
    sample = (
        "Name: Mohamed Ahmed Mahmoud\n"
        "National ID: 29905150101234\n"
        "Mobile: 01012345678\n"
        "Email: ahmed.ali@gov.eg\n"
        "IBAN: EG380019000500000000263180002\n"
    )
    raw = sample.encode("cp1256")
    validate_file_before_read("citizens.txt", raw)
    out = protect_txt_bytes(raw)
    decoded = out.protected_bytes.decode("utf-8")

    assert "29905150101234" not in decoded
    assert "01012345678" not in decoded
    assert "ahmed.ali@gov.eg" not in decoded
    assert "EG380019000500000000263180002" not in decoded
    assert "[EG_NATIONAL_ID]" in decoded
    assert "[EG_PHONE]" in decoded
    assert "[EG_IBAN]" in decoded


def test_txt_with_private_key_is_completely_blocked():
    secret_txt = (
        b"Header line\n"
        b"-----BEGIN RSA PRIVATE KEY-----\n"
        b"MIIEpAIBAAKCAQEA75+mockkeydata\n"
        b"-----END RSA PRIVATE KEY-----\n"
    )
    validate_file_before_read("keys.txt", secret_txt)
    with pytest.raises(GovShieldError):
        protect_txt_bytes(secret_txt)


def test_txt_weird_encoding_or_oversized_blocked():
    weird_bytes = b"\xff\xfe\xfd\x80\x81\x82"
    validate_file_before_read("weird.txt", weird_bytes)
    with pytest.raises(GovShieldError):
        protect_txt_bytes(weird_bytes)

    oversized_bytes = b"A" * (11 * 1024 * 1024)
    with pytest.raises(GovShieldError):
        validate_file_before_read("huge.txt", oversized_bytes)


def test_magic_bytes_mismatch_and_zip_bomb_blocked():
    disguised_pdf = b"Plain text disguised as a PDF file"
    with pytest.raises(GovShieldError):
        validate_file_before_read("fake.pdf", disguised_pdf)

    bomb_buf = BytesIO()
    with zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/workbook.xml", "<workbook/>")
        zf.writestr("xl/worksheets/sheet1.xml", b"0" * (120 * 1024 * 1024))

    with pytest.raises(GovShieldError):
        validate_file_before_read("bomb.xlsx", bomb_buf.getvalue())


def test_password_protected_pdf_blocked():
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Confidential content")
    locked_pdf = doc.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner123",
        user_pw="user123",
    )
    doc.close()

    with pytest.raises(GovShieldError):
        validate_file_before_read("locked.pdf", locked_pdf)


def test_text_pdf_sanitized_and_metadata_wiped():
    doc = pymupdf.open()
    doc.set_metadata({"author": "Ahmed 01012345678", "title": "Secret NID 29905150101234"})
    page = doc.new_page()
    page.insert_text((72, 72), "Citizen National ID: 29905150101234 | Phone: 01012345678")
    raw_pdf = doc.tobytes()
    doc.close()

    validate_file_before_read("report.pdf", raw_pdf)
    out = protect_pdf_bytes(raw_pdf)

    verify_doc = pymupdf.open(stream=out.protected_bytes, filetype="pdf")
    try:
        extracted = verify_doc.load_page(0).get_text("text")
        assert "29905150101234" not in extracted
        assert "01012345678" not in extracted
        user_meta = {
            k: v for k, v in verify_doc.metadata.items() if k not in {"format", "encryption"}
        }
        assert not any(user_meta.values())
    finally:
        verify_doc.close()


def test_scanned_pdf_detection():
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 200), False)
    pix.clear_with(255)
    img_bytes = pix.tobytes("png")

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(pymupdf.Rect(20, 20, 180, 180), stream=img_bytes)
    scanned_pdf = doc.tobytes()
    doc.close()

    validate_file_before_read("scanned.pdf", scanned_pdf)
    with pytest.raises(GovShieldError):
        protect_pdf_bytes(scanned_pdf)


def test_xlsx_sheet_n_and_should_elements():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data_29905150101234"
    ws["A1"] = "01012345678"

    dv = DataValidation(type="list", formula1='"01012345678,ahmed@gov.eg"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add("B1")

    rule = FormulaRule(formula=['A1="29905150101234"'], stopIfTrue=True)
    ws.conditional_formatting.add("A1:A10", rule)

    buf = BytesIO()
    wb.save(buf)
    wb.close()

    out = protect_xlsx_bytes(buf.getvalue())
    assert list(out.sheet_mapping.values()) == ["Sheet_1"]

    verify_wb = openpyxl.load_workbook(BytesIO(out.protected_bytes))
    try:
        vws = verify_wb["Sheet_1"]
        assert vws["A1"].value == "[EG_PHONE]"
        dv_item = list(vws.data_validations.dataValidation)[0]
        assert "01012345678" not in dv_item.formula1
        assert "ahmed@gov.eg" not in dv_item.formula1
    finally:
        verify_wb.close()


def test_logs_never_leak_sensitive_values():
    log_filter = PIISanitizingFilter()
    record = logging.LogRecord(
        name="govshield.test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="Failed processing user 29905150101234 phone 01012345678 email test@gov.eg",
        args=(),
        exc_info=None,
    )
    log_filter.filter(record)
    assert "29905150101234" not in record.msg
    assert "01012345678" not in record.msg
    assert "test@gov.eg" not in record.msg
    assert "[REDACTED_EG_NID]" in record.msg