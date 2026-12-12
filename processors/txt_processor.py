from dataclasses import dataclass
from typing import Dict, Tuple

from core.exceptions import EncodingError
from core.logging_utils import get_safe_logger
from text_pipeline.sanitizer import sanitize_text, verify_no_leaks

logger = get_safe_logger(__name__)


@dataclass
class TxtProtectionOutput:
    protected_bytes: bytes
    detected_encoding: str
    output_encoding: str
    masked_counts: Dict[str, int]


def _is_plausible_decoded_text(text: str, encoding_used: str) -> bool:
    if not text:
        return True

    total_chars = len(text)
    printable_chars = sum(1 for ch in text if ch.isprintable() or ch in ("\r", "\n", "\t"))
    if (printable_chars / total_chars) < 0.98:
        return False

    # When decoding with Windows-1256, ensure non-ASCII characters are valid Arabic characters rather than random symbols
    if encoding_used == "windows-1256":
        non_ascii = [ch for ch in text if ord(ch) > 127]
        if non_ascii:
            arabic_chars = sum(
                1 for ch in non_ascii
                if ("\u0600" <= ch <= "\u06FF") or ch in ("،", "؛", "؟", "«", "»", "ـ")
            )
            if (arabic_chars / len(non_ascii)) < 0.60:
                return False

    return True


def decode_txt_strict(raw_bytes: bytes) -> Tuple[str, str]:
    """
    Read TXT by detecting only supported encodings:
    - UTF-8 BOM (utf-8-sig)
    - UTF-8
    - Windows-1256 (cp1256)
    Rejects any unsupported or corrupted encoding.
    """
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        try:
            decoded = raw_bytes.decode("utf-8-sig")
            if _is_plausible_decoded_text(decoded, "utf-8-sig"):
                return decoded, "UTF-8-BOM"
        except UnicodeDecodeError as exc:
            raise EncodingError("Failed to decode UTF-8 BOM: the file is corrupted.") from exc

    # Reject UTF-16 / UTF-32 BOM or unsupported encodings
    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff", b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        raise EncodingError("Unsupported encoding (UTF-16/UTF-32). Please use UTF-8 or Windows-1256.")

    # Attempt strict UTF-8 decoding
    try:
        decoded_utf8 = raw_bytes.decode("utf-8")
        if _is_plausible_decoded_text(decoded_utf8, "utf-8"):
            return decoded_utf8, "UTF-8"
    except UnicodeDecodeError:
        pass

    # Attempt Windows-1256 (Arabic) decoding
    try:
        decoded_1256 = raw_bytes.decode("cp1256")
        if _is_plausible_decoded_text(decoded_1256, "windows-1256"):
            return decoded_1256, "Windows-1256"
    except UnicodeDecodeError:
        pass

    raise EncodingError("Unable to determine a valid encoding for the text file (allowed: UTF-8, UTF-8 BOM, or Windows-1256).")


def protect_txt_bytes(raw_bytes: bytes) -> TxtProtectionOutput:
    """
    Process a TXT file:
    1) Detect encoding (UTF-8 / UTF-8 BOM / Windows-1256) or reject it.
    2) Pass the text through the unified pipeline (block secrets + mask PII).
    3) Output a protected file in standardized UTF-8 encoding with leak verification.
    """
    text, detected_enc = decode_txt_strict(raw_bytes)
    result = sanitize_text(text)

    # Verify final output before returning
    verify_no_leaks(result.sanitized_text)

    protected_bytes = result.sanitized_text.encode("utf-8")
    logger.info(
        "TXT protected successfully | detected_encoding=%s | masked_entities=%d",
        detected_enc,
        result.total_masked,
    )

    return TxtProtectionOutput(
        protected_bytes=protected_bytes,
        detected_encoding=detected_enc,
        output_encoding="UTF-8",
        masked_counts=result.masked_counts,
    )