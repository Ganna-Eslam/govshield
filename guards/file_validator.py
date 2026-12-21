from io import BytesIO
import os
import zipfile

from core.config import POLICY, SIZE_LIMITS_BY_EXT
from core.exceptions import (
    BombDetectedError,
    FileSizeLimitError,
    FileValidationError,
    PasswordProtectedFileError,
)

# Magic Bytes signatures
_PDF_MAGIC = b"%PDF-"
_ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
_OLE2_ENCRYPTED_MAGIC = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1"


def validate_file_before_read(filename: str, raw_bytes: bytes) -> str:
    """
    Security validation gate before reading file content:
    - Check file extension and size
    - Check file signature (Magic Bytes) against extension
    - Reject password-protected files (PDF / XLSX)
    - Protect against ZIP bombs and XLSX bombs
    Returns the normalized lowercase extension such as '.pdf'
    """
    if not filename:
        raise FileValidationError("Filename is missing.")

    ext = os.path.splitext(filename.strip().lower())[1]
    if ext not in POLICY.supported_extensions:
        raise FileValidationError(
            f"Format '{ext}' is not supported. Supported formats: CSV, XLSX, PDF, TXT, DOCX."
        )

    size = len(raw_bytes)
    if size == 0:
        raise FileValidationError("The file is empty (0 bytes).")

    max_allowed = SIZE_LIMITS_BY_EXT.get(ext, POLICY.max_file_size_bytes)
    if size > max_allowed:
        raise FileSizeLimitError(
            f"File size ({size / (1024 * 1024):.2f} MB) exceeds the allowed limit ({max_allowed / (1024 * 1024):.0f} MB)."
        )

    if ext == ".pdf":
        _validate_pdf_signature_and_security(raw_bytes)
    elif ext == ".xlsx":
        _validate_xlsx_signature_and_bombs(raw_bytes)
    elif ext == ".docx":
        _validate_ooxml_signature_and_bombs(raw_bytes, "DOCX", "word/")
    elif ext in (".txt", ".csv"):
        _validate_text_signature(raw_bytes, ext)

    return ext


def _validate_pdf_signature_and_security(raw_bytes: bytes) -> None:
    # A PDF file must start with the %PDF- signature within the first 1024 bytes
    if _PDF_MAGIC not in raw_bytes[:1024]:
        raise FileValidationError("File signature (Magic Bytes) does not match the PDF extension.")

    # pypdfium2 (BSD/Apache) instead of PyMuPDF (AGPL), same as privacy-engine/files/pdf_backend.py
    import pypdfium2 as pdfium

    try:
        doc = pdfium.PdfDocument(raw_bytes)
    except Exception as exc:
        if "password" in str(exc).lower():
            raise PasswordProtectedFileError(
                "The PDF file was rejected because it is encrypted or password-protected.") from None
        raise FileValidationError("The PDF file is corrupted or unreadable.") from None

    try:
        pages = len(doc)
        if pages == 0:
            raise FileValidationError("The PDF file contains no pages.")
        if pages > POLICY.max_pdf_pages:
            raise FileValidationError(
                f"PDF page count ({pages}) exceeds the maximum limit ({POLICY.max_pdf_pages} pages)."
            )
    finally:
        doc.close()


def _validate_xlsx_signature_and_bombs(raw_bytes: bytes) -> None:
    _validate_ooxml_signature_and_bombs(raw_bytes, "XLSX", "xl/")


def _validate_ooxml_signature_and_bombs(raw_bytes: bytes, kind: str, part_prefix: str) -> None:
    # Password-protected Office files (and old .xls/.doc) are saved in OLE2 Compound Document format
    if raw_bytes.startswith(_OLE2_ENCRYPTED_MAGIC):
        raise PasswordProtectedFileError(
            f"The {kind} file was rejected because it is password-protected or in the old binary format (OLE2).")

    if not raw_bytes.startswith(_ZIP_MAGICS):
        raise FileValidationError(f"File signature does not match the {kind} (ZIP/OOXML) format.")

    try:
        zf = zipfile.ZipFile(BytesIO(raw_bytes), mode="r")
    except zipfile.BadZipFile as exc:
        raise FileValidationError(f"The {kind} file is corrupted or has an invalid ZIP structure.") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > POLICY.max_archive_entries:
            raise BombDetectedError(
                f"{kind}/ZIP bomb detected: number of internal entries ({len(infos)}) exceeds the allowed limit."
            )

        names = set()
        total_uncompressed = 0

        for info in infos:
            names.add(info.filename)

            # Check encryption at the ZIP entry flag level
            if info.flag_bits & 0x1:
                raise PasswordProtectedFileError("The archive was rejected because it contains password-protected entries.")

            # Prevent nested archives
            lower_inner = info.filename.lower()
            if any(lower_inner.endswith(bad_ext) for bad_ext in POLICY.blocked_nested_extensions):
                raise BombDetectedError(
                    f"Disallowed nested compressed file detected inside the archive: {info.filename}"
                )

            total_uncompressed += info.file_size
            if total_uncompressed > POLICY.max_uncompressed_bytes:
                raise BombDetectedError(
                    f"{kind}/ZIP bomb detected: total uncompressed size exceeds 100 MB."
                )

            if info.compress_size > 0:
                ratio = info.file_size / info.compress_size
                if ratio > POLICY.max_compression_ratio and info.file_size > 1024 * 1024:
                    raise BombDetectedError(
                        f"Suspicious compression ratio ({ratio:.1f}x) detected, indicating a compression bomb."
                    )

        # Verify that the archive is really this Office format and not a renamed standard ZIP file
        if "[Content_Types].xml" not in names or not any(n.startswith(part_prefix) for n in names):
            raise FileValidationError(f"The file is in ZIP format, but does not match the standard {kind} structure.")


def _validate_text_signature(raw_bytes: bytes, ext: str) -> None:
    # Reject binary files (PDF, ZIP, or EXE) whose extension was renamed to .txt or .csv
    if raw_bytes.startswith(_PDF_MAGIC) or raw_bytes.startswith(_ZIP_MAGICS) or raw_bytes.startswith(b"MZ"):
        raise FileValidationError(f"Binary file signature does not match the {ext} extension.")

    # Presence of null bytes indicates a binary file rather than a text file
    if b"\x00" in raw_bytes[:8192]:
        raise FileValidationError(f"Binary null bytes detected inside the {ext} file.")