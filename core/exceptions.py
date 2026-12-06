from typing import Any, Dict, Optional


class GovShieldError(Exception):
    """Base exception for protection and processing errors."""

    def __init__(
        self,
        message: str,
        code: str = "GOVSHIELD_ERROR",
        status_code: int = 400,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}


class FileValidationError(GovShieldError):
    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, code="FILE_VALIDATION_FAILED", status_code=400, details=details)


class FileSizeLimitError(GovShieldError):
    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, code="FILE_SIZE_EXCEEDED", status_code=413, details=details)


class PasswordProtectedFileError(GovShieldError):
    def __init__(self, message: str = "The file was rejected because it is password-protected.") -> None:
        super().__init__(message, code="PASSWORD_PROTECTED_FILE", status_code=422)


class BombDetectedError(GovShieldError):
    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, code="ARCHIVE_BOMB_DETECTED", status_code=422, details=details)


class EncodingError(GovShieldError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="UNSUPPORTED_OR_CORRUPT_ENCODING", status_code=422)


class SecretDetectedError(GovShieldError):
    def __init__(self, secret_type: str) -> None:
        super().__init__(
            message=f"The entire file was blocked because it contains a secret key or credentials ({secret_type}).",
            code="SECRET_DETECTED_BLOCKED",
            status_code=422,
            details={"secret_type": secret_type},
        )


class ScannedPDFDetectedError(GovShieldError):
    def __init__(
        self,
        pdf_kind: str,
        language_profile: str,
        total_pages: int,
        scanned_pages: list[int],
    ) -> None:
        super().__init__(
            message="The PDF file is scanned or hybrid and requires an OCR pipeline before protection.",
            code="SCANNED_OR_HYBRID_PDF",
            status_code=422,
            details={
                "pdf_kind": pdf_kind,
                "language_profile": language_profile,
                "total_pages": total_pages,
                "scanned_pages": scanned_pages,
            },
        )


class LeakDetectedError(GovShieldError):
    def __init__(self, findings_count: int) -> None:
        super().__init__(
            message="Final check failed: residual sensitive data was detected in the output and blocked.",
            code="POST_SANITIZATION_LEAK_DETECTED",
            status_code=500,
            details={"findings_count": findings_count},
        )  