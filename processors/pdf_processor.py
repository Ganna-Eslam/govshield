from dataclasses import dataclass
import html
import re
from typing import Callable, Dict, List, Optional, Tuple
import fitz  # PyMuPDF

from core.config import POLICY
from core.exceptions import ScannedPDFDetectedError
from core.logging_utils import get_safe_logger
from text_pipeline.sanitizer import sanitize_text, verify_no_leaks

logger = get_safe_logger(__name__)

_ARABIC_CHARS_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_ENGLISH_CHARS_RE = re.compile(r"[A-Za-z]")


@dataclass
class PdfInspectionReport:
    pdf_kind: str            # "text_pdf" | "scanned_pdf" | "hybrid_pdf"
    language_profile: str    # "arabic_only" | "english_only" | "hybrid_ar_en" | "unknown"
    total_pages: int
    scanned_pages: List[int]
    extracted_pages_text: List[str]


@dataclass
class PdfProtectionOutput:
    protected_bytes: bytes
    pdf_kind: str
    language_profile: str
    total_pages: int
    masked_counts: Dict[str, int]


def detect_language_profile(text: str) -> str:
    ar_count = len(_ARABIC_CHARS_RE.findall(text))
    en_count = len(_ENGLISH_CHARS_RE.findall(text))

    if ar_count > 0 and en_count == 0:
        return "arabic_only"
    if en_count > 0 and ar_count == 0:
        return "english_only"
    if ar_count > 0 and en_count > 0:
        return "hybrid_ar_en"
    return "unknown"


def inspect_pdf_document(raw_bytes: bytes) -> PdfInspectionReport:
    """
    Inspect a PDF file to determine:
    - Whether it is a text-based, scanned, or hybrid PDF
    - Whether the language is Arabic-only, English-only, or mixed (arabic_only / english_only / hybrid_ar_en)
    """
    doc = fitz.open(stream=raw_bytes, filetype="pdf")
    try:
        total_pages = doc.page_count
        scanned_pages: List[int] = []
        pages_text: List[str] = []

        for idx in range(total_pages):
            page = doc[idx]
            page_text = page.get_text("text") or ""
            pages_text.append(page_text)

            meaningful_chars = len(re.sub(r"\s+", "", page_text))
            page_rect = page.rect
            page_area = max(page_rect.width * page_rect.height, 1.0)

            # Calculate the area of embedded images on the page
            image_area = 0.0
            for img_info in page.get_images(full=True):
                xref = img_info[0]
                for bbox in page.get_image_rects(xref):
                    image_area += bbox.width * bbox.height

            image_coverage = image_area / page_area

            if meaningful_chars < POLICY.min_chars_for_text_page:
                scanned_pages.append(idx + 1)
            elif image_coverage >= POLICY.high_image_coverage_ratio:
                # Page contains both text and a large scanned image (Hybrid)
                scanned_pages.append(idx + 1)

        combined_text = "\n".join(pages_text)
        lang_profile = detect_language_profile(combined_text)

        if len(scanned_pages) == 0:
            pdf_kind = "text_pdf"
        elif len(scanned_pages) == total_pages and len(re.sub(r"\s+", "", combined_text)) < POLICY.min_chars_for_text_page:
            pdf_kind = "scanned_pdf"
        else:
            pdf_kind = "hybrid_pdf"

        return PdfInspectionReport(
            pdf_kind=pdf_kind,
            language_profile=lang_profile,
            total_pages=total_pages,
            scanned_pages=scanned_pages,
            extracted_pages_text=pages_text,
        )
    finally:
        doc.close()


def _rebuild_clean_pdf(sanitized_pages: List[str]) -> bytes:
    """
    Rebuild a completely clean PDF file from the protected text with RTL support for Arabic and English,
    and wipe all metadata fields and XMP data to prevent any residual confidential traces.
    """
    out_doc = fitz.open()
    try:
        margin = 42.0
        for page_text in sanitized_pages:
            page = out_doc.new_page(width=595.0, height=842.0)  # A4
            rect = fitz.Rect(margin, margin, 595.0 - margin, 842.0 - margin)

            lines = page_text.splitlines() or [""]
            html_paragraphs = []
            for line in lines:
                escaped = html.escape(line) if line.strip() else "&nbsp;"
                html_paragraphs.append(
                    f'<p dir="auto" style="margin:0 0 4pt 0; font-family:sans-serif; font-size:10.5pt; line-height:1.45;">{escaped}</p>'
                )
            html_body = "".join(html_paragraphs)
            page.insert_htmlbox(rect, html_body)

        # Completely strip PDF metadata (Info Dictionary + XMP XML)
        out_doc.set_metadata({})
        try:
            out_doc.del_xml_metadata()
        except Exception:
            pass

        return out_doc.tobytes(garbage=4, deflate=True, clean=True)
    finally:
        out_doc.close()


def _verify_rebuilt_pdf_clean(pdf_bytes: bytes) -> None:
    """Verify the output file to ensure both text and metadata are free from any leaks."""
    verify_doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        meta = verify_doc.metadata or {}
        for k, v in meta.items():
            if v:
                verify_no_leaks(str(v))

        full_text = "\n".join(page.get_text("text") or "" for page in verify_doc)
        verify_no_leaks(full_text)
    finally:
        verify_doc.close()


def protect_pdf_bytes(
    raw_bytes: bytes,
    ocr_fallback_fn: Optional[Callable[[bytes, List[int], str], List[str]]] = None,
) -> PdfProtectionOutput:
    """
    Process a PDF file:
    1) Detect whether it is text-based, scanned, or hybrid + identify the language.
    2) If scanned or hybrid and no OCR engine is passed, raise ScannedPDFDetectedError with page and language details.
    3) Extract text and pass it through the unified pipeline (block secrets + mask PII).
    4) Rebuild a clean PDF file, strip metadata, and verify the final output.
    """
    inspection = inspect_pdf_document(raw_bytes)

    if inspection.pdf_kind in ("scanned_pdf", "hybrid_pdf"):
        if ocr_fallback_fn is None:
            logger.warning(
                "PDF requires OCR | kind=%s | lang=%s | scanned_pages=%s",
                inspection.pdf_kind,
                inspection.language_profile,
                inspection.scanned_pages,
            )
            raise ScannedPDFDetectedError(
                pdf_kind=inspection.pdf_kind,
                language_profile=inspection.language_profile,
                total_pages=inspection.total_pages,
                scanned_pages=inspection.scanned_pages,
            )
        pages_to_sanitize = ocr_fallback_fn(
            raw_bytes, inspection.scanned_pages, inspection.language_profile
        )
    else:
        pages_to_sanitize = inspection.extracted_pages_text

    sanitized_pages: List[str] = []
    aggregated_counts: Dict[str, int] = {}

    for page_text in pages_to_sanitize:
        res = sanitize_text(page_text)
        sanitized_pages.append(res.sanitized_text)
        for k, v in res.masked_counts.items():
            aggregated_counts[k] = aggregated_counts.get(k, 0) + v

    rebuilt_bytes = _rebuild_clean_pdf(sanitized_pages)
    _verify_rebuilt_pdf_clean(rebuilt_bytes)

    logger.info(
        "PDF protected successfully | kind=%s | lang=%s | pages=%d | masked_entities=%d",
        inspection.pdf_kind,
        inspection.language_profile,
        inspection.total_pages,
        sum(aggregated_counts.values()),
    )

    return PdfProtectionOutput(
        protected_bytes=rebuilt_bytes,
        pdf_kind=inspection.pdf_kind,
        language_profile=inspection.language_profile,
        total_pages=inspection.total_pages,
        masked_counts=aggregated_counts,
    )