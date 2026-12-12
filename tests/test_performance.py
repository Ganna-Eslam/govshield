import time
import tracemalloc
from io import BytesIO

import openpyxl
import pymupdf

from guards.file_validator import validate_file_before_read
from processors.pdf_processor import protect_pdf_bytes
from processors.txt_processor import protect_txt_bytes
from processors.xlsx_processor import protect_xlsx_bytes


def build_synthetic_txt(lines: int = 25_000) -> bytes:
    row = "Citizen National ID 29905150101234 | Mobile 01012345678 | Email citizen@gov.eg\n"
    return (row * lines).encode("utf-8")


def build_synthetic_xlsx(rows: int = 5_000) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "CitizensData"
    ws.append(["RecordID", "NationalID", "Mobile", "Email"])
    for i in range(rows):
        ws.append([f"REC_{i}", "29905150101234", "01012345678", f"user{i}@gov.eg"])
    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def build_synthetic_pdf(pages: int = 25) -> bytes:
    doc = pymupdf.open()
    for p in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"Page {p + 1} | NID: 29905150101234 | Phone: 01012345678")
    raw = doc.tobytes()
    doc.close()
    return raw


def _measure(label: str, filename: str, payload: bytes, protect_fn) -> None:
    tracemalloc.start()
    t0 = time.perf_counter()
    validate_file_before_read(filename, payload)
    result = protect_fn(payload)
    elapsed = time.perf_counter() - t0
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    out_size_kb = len(result.protected_bytes) / 1024
    in_size_kb = len(payload) / 1024
    peak_mb = peak_bytes / (1024 * 1024)
    print(
        f"{label:<5} | Input: {in_size_kb:8.1f} KB | Output: {out_size_kb:8.1f} KB | "
        f"Time: {elapsed:6.3f}s | Peak Memory: {peak_mb:6.2f} MB"
    )


def run_benchmarks() -> None:
    print("Running GovShield synthetic large-file performance benchmarks...")
    _measure("TXT", "synthetic.txt", build_synthetic_txt(), protect_txt_bytes)
    _measure("XLSX", "synthetic.xlsx", build_synthetic_xlsx(), protect_xlsx_bytes)
    _measure("PDF", "synthetic.pdf", build_synthetic_pdf(), protect_pdf_bytes)


if __name__ == "__main__":
    run_benchmarks()