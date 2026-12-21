from dataclasses import dataclass
from typing import Dict, Set, Tuple


@dataclass(frozen=True)
class FilePolicyConfig:
    # Size limits in bytes
    max_file_size_bytes: int = 25 * 1024 * 1024          # 25 MB maximum uploaded file size
    max_txt_size_bytes: int = 10 * 1024 * 1024           # 10 MB for text files
    max_pdf_size_bytes: int = 25 * 1024 * 1024           # 25 MB for PDF files
    max_uncompressed_bytes: int = 100 * 1024 * 1024      # 100 MB maximum uncompressed size for ZIP/XLSX

    # Row, page, and internal structure limits
    max_csv_rows: int = 100_000
    max_xlsx_rows_per_sheet: int = 100_000
    max_xlsx_sheets: int = 50
    max_pdf_pages: int = 150

    # Protection against ZIP bombs and XLSX bombs
    max_compression_ratio: float = 100.0
    max_archive_entries: int = 1_000
    blocked_nested_extensions: Tuple[str, ...] = (
        ".zip", ".xlsx", ".xlsm", ".xlsb", ".docx", ".pptx", ".7z", ".rar", ".gz", ".tar"
    )

    # Supported file formats
    supported_extensions: Set[str] = None  # type: ignore

    # Scanned page detection in PDF
    min_chars_for_text_page: int = 25
    high_image_coverage_ratio: float = 0.45

    def __post_init__(self) -> None:
        if self.supported_extensions is None:
            object.__setattr__(self, "supported_extensions", {".csv", ".xlsx", ".pdf", ".txt", ".docx"})


POLICY = FilePolicyConfig()

SIZE_LIMITS_BY_EXT: Dict[str, int] = {
    ".txt": POLICY.max_txt_size_bytes,
    ".csv": POLICY.max_file_size_bytes,
    ".xlsx": POLICY.max_file_size_bytes,
    ".pdf": POLICY.max_pdf_size_bytes,
    ".docx": POLICY.max_file_size_bytes,
}