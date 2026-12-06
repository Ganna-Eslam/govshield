from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response

from core.exceptions import GovShieldError
from core.logging_utils import get_safe_logger
from guards.file_validator import validate_file_before_read
from processors.pdf_processor import protect_pdf_bytes
from processors.txt_processor import protect_txt_bytes
from processors.xlsx_processor import protect_xlsx_bytes

router = APIRouter(prefix="/protect", tags=["Protection"])
logger = get_safe_logger(__name__)


@router.post("/txt")
async def protect_txt_endpoint(file: UploadFile = File(...)) -> Response:
    raw_bytes = await file.read()
    try:
        ext = validate_file_before_read(file.filename or "upload.txt", raw_bytes)
        if ext != ".txt":
            raise HTTPException(status_code=400, detail="This endpoint is for TXT files only.")
        result = protect_txt_bytes(raw_bytes)
        return Response(
            content=result.protected_bytes,
            media_type="text/plain; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="protected_output.txt"',
                "X-Detected-Encoding": result.detected_encoding,
                "X-Output-Encoding": result.output_encoding,
                "X-Masked-Count": str(sum(result.masked_counts.values())),
            },
        )
    except GovShieldError as exc:
        logger.warning("TXT request blocked | code=%s", exc.code)
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message, "details": exc.details})


@router.post("/pdf")
async def protect_pdf_endpoint(file: UploadFile = File(...)) -> Response:
    raw_bytes = await file.read()
    try:
        ext = validate_file_before_read(file.filename or "upload.pdf", raw_bytes)
        if ext != ".pdf":
            raise HTTPException(status_code=400, detail="This endpoint is for PDF files only.")
        result = protect_pdf_bytes(raw_bytes)
        return Response(
            content=result.protected_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": 'attachment; filename="protected_output.pdf"',
                "X-PDF-Kind": result.pdf_kind,
                "X-Language-Profile": result.language_profile,
                "X-Total-Pages": str(result.total_pages),
                "X-Masked-Count": str(sum(result.masked_counts.values())),
            },
        )
    except GovShieldError as exc:
        logger.warning("PDF request blocked | code=%s", exc.code)
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message, "details": exc.details})


@router.post("/xlsx")
async def protect_xlsx_endpoint(file: UploadFile = File(...)) -> Response:
    raw_bytes = await file.read()
    try:
        ext = validate_file_before_read(file.filename or "upload.xlsx", raw_bytes)
        if ext != ".xlsx":
            raise HTTPException(status_code=400, detail="This endpoint is for XLSX files only.")
        result = protect_xlsx_bytes(raw_bytes)
        return Response(
            content=result.protected_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": 'attachment; filename="protected_output.xlsx"',
                "X-Sheets-Count": str(len(result.sheet_mapping)),
                "X-Masked-Count": str(sum(result.masked_counts.values())),
            },
        )
    except GovShieldError as exc:
        logger.warning("XLSX request blocked | code=%s", exc.code)
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message, "details": exc.details})