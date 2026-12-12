from dataclasses import dataclass
from io import BytesIO
from typing import Dict, List
import openpyxl
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from core.config import POLICY
from core.exceptions import FileValidationError
from core.logging_utils import get_safe_logger
from text_pipeline.sanitizer import sanitize_text, verify_no_leaks

logger = get_safe_logger(__name__)


@dataclass
class XlsxProtectionOutput:
    protected_bytes: bytes
    sheet_mapping: Dict[str, str]
    masked_counts: Dict[str, int]
    removed_images_count: int


def _mask_string(value: str, counts: Dict[str, int]) -> str:
    if not value:
        return value
    res = sanitize_text(value)
    for k, v in res.masked_counts.items():
        counts[k] = counts.get(k, 0) + v
    return res.sanitized_text


def _sanitize_data_validations(ws: Worksheet, counts: Dict[str, int]) -> None:
    """Sanitize text, lists, and formulas in Data Validation."""
    if not ws.data_validations:
        return
    for dv in ws.data_validations.dataValidation:
        if isinstance(dv.formula1, str):
            dv.formula1 = _mask_string(dv.formula1, counts)
        if isinstance(dv.formula2, str):
            dv.formula2 = _mask_string(dv.formula2, counts)
        if isinstance(dv.prompt, str):
            dv.prompt = _mask_string(dv.prompt, counts)
        if isinstance(dv.promptTitle, str):
            dv.promptTitle = _mask_string(dv.promptTitle, counts)
        if isinstance(dv.error, str):
            dv.error = _mask_string(dv.error, counts)
        if isinstance(dv.errorTitle, str):
            dv.errorTitle = _mask_string(dv.errorTitle, counts)


def _sanitize_conditional_formatting(ws: Worksheet, counts: Dict[str, int]) -> None:
    """Sanitize Conditional Formatting rules (formulas and text)."""
    for cf in list(ws.conditional_formatting):
        for rule in cf.rules:
            if getattr(rule, "formula", None):
                rule.formula = [
                    _mask_string(f, counts) if isinstance(f, str) else f
                    for f in rule.formula
                ]
            if isinstance(getattr(rule, "text", None), str):
                rule.text = _mask_string(rule.text, counts)


def _sanitize_charts(ws: Worksheet, counts: Dict[str, int]) -> None:
    """Sanitize chart titles and axis titles."""
    for chart in getattr(ws, "_charts", []):
        if getattr(chart, "title", None) is not None:
            # Convert title to string and sanitize it if textual
            try:
                raw_title = str(chart.title)
                if raw_title and not raw_title.startswith("<openpyxl"):
                    chart.title = _mask_string(raw_title, counts)
            except Exception:
                chart.title = None

        for axis_attr in ("x_axis", "y_axis", "z_axis"):
            axis = getattr(chart, axis_attr, None)
            if axis is not None and getattr(axis, "title", None) is not None:
                try:
                    raw_ax = str(axis.title)
                    if raw_ax and not raw_ax.startswith("<openpyxl"):
                        axis.title = _mask_string(raw_ax, counts)
                except Exception:
                    axis.title = None


def _strip_embedded_images(ws: Worksheet) -> int:
    """Remove embedded images inside the worksheet to prevent leakage of visual data or EXIF metadata."""
    images = getattr(ws, "_images", None)
    if not images:
        return 0
    count = len(images)
    images.clear()
    return count


def _clean_workbook_metadata(wb: Workbook) -> None:
    props = wb.properties
    props.creator = ""
    props.lastModifiedBy = ""
    props.title = ""
    props.subject = ""
    props.description = ""
    props.keywords = ""
    props.category = ""
    props.company = ""
    props.manager = ""


def protect_xlsx_bytes(raw_bytes: bytes) -> XlsxProtectionOutput:
    """
    Protect an XLSX file:
    - Validate worksheet and row count limits.
    - Standardize worksheet names to Sheet_1 .. Sheet_N to prevent sensitive name leakage in tab titles.
    - Mask cell values + Data Validation + Conditional Formatting + Charts + remove embedded images.
    - Clean workbook metadata and verify the final output.
    """
    wb = openpyxl.load_workbook(BytesIO(raw_bytes), data_only=False)
    try:
        if len(wb.worksheets) > POLICY.max_xlsx_sheets:
            raise FileValidationError(
                f"Worksheet count ({len(wb.worksheets)}) exceeds the maximum limit ({POLICY.max_xlsx_sheets})."
            )

        counts: Dict[str, int] = {}
        sheet_mapping: Dict[str, str] = {}
        removed_images_total = 0

        # Phase 1: Rename sheets to temporary names then Sheet_1..Sheet_N to avoid name collisions
        for idx, ws in enumerate(wb.worksheets, start=1):
            if ws.max_row and ws.max_row > POLICY.max_xlsx_rows_per_sheet:
                raise FileValidationError(
                    f"Row count in sheet '{ws.title}' exceeds the allowed limit ({POLICY.max_xlsx_rows_per_sheet})."
                )
            original_title = ws.title
            ws.title = f"__tmp_sheet_{idx}"
            sheet_mapping[original_title] = f"Sheet_{idx}"

        for idx, ws in enumerate(wb.worksheets, start=1):
            ws.title = f"Sheet_{idx}"

            # Sanitize cells
            for row in ws.iter_rows():
                for cell in row:
                    if isinstance(cell.value, str):
                        cell.value = _mask_string(cell.value, counts)
                    if cell.comment and isinstance(cell.comment.text, str):
                        cell.comment.text = _mask_string(cell.comment.text, counts)

            # Sanitize secondary elements: Data Validation + Conditional Formatting + Charts + Images
            _sanitize_data_validations(ws, counts)
            _sanitize_conditional_formatting(ws, counts)
            _sanitize_charts(ws, counts)
            removed_images_total += _strip_embedded_images(ws)

        _clean_workbook_metadata(wb)

        out_stream = BytesIO()
        wb.save(out_stream)
        protected_bytes = out_stream.getvalue()

        # Verify final output
        verify_wb = openpyxl.load_workbook(BytesIO(protected_bytes), data_only=False)
        try:
            collected_texts: List[str] = []
            for vws in verify_wb.worksheets:
                collected_texts.append(vws.title)
                for row in vws.iter_rows(values_only=True):
                    for val in row:
                        if isinstance(val, str):
                            collected_texts.append(val)
                if vws.data_validations:
                    for dv in vws.data_validations.dataValidation:
                        for attr in ("formula1", "formula2", "prompt", "error"):
                            val = getattr(dv, attr, None)
                            if isinstance(val, str):
                                collected_texts.append(val)
            verify_no_leaks("\n".join(collected_texts))
        finally:
            verify_wb.close()

        logger.info(
            "XLSX protected successfully | sheets=%d | masked_entities=%d | removed_images=%d",
            len(sheet_mapping),
            sum(counts.values()),
            removed_images_total,
        )

        return XlsxProtectionOutput(
            protected_bytes=protected_bytes,
            sheet_mapping=sheet_mapping,
            masked_counts=counts,
            removed_images_count=removed_images_total,
        )
    finally:
        wb.close()