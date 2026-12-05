import hashlib
import logging
import re
from typing import Any

SENSITIVE_LOG_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"), "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"\b[23]\d{13}\b"), "[REDACTED_EG_NID]"),
    (re.compile(r"(?:\+20|0020|0)?1[0125]\d{8}\b"), "[REDACTED_EG_PHONE]"),
    (re.compile(r"(?:\+20|0020|0)(?:2\d{8}|[345689]\d{7})\b"), "[REDACTED_EG_PHONE]"),
    (re.compile(r"\bEG\d{27}\b", re.IGNORECASE), "[REDACTED_EG_IBAN]"),
    (re.compile(r"\b\d{3}-\d{3}-\d{3}\b"), "[REDACTED_EG_TAX_ID]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"]?[A-Za-z0-9_\-\.]{8,}['\"]?"), "[REDACTED_SECRET]"),
]


def sanitize_log(text: str) -> str:
    cleaned = text
    for pattern, replacement in SENSITIVE_LOG_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


sanitize_log_message = sanitize_log


def _sanitize_arg(value: Any) -> Any:
    if isinstance(value, str):
        return sanitize_log(value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return sanitize_log(str(value))


class PIISanitizingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = sanitize_log(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_sanitize_arg(arg) for arg in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: _sanitize_arg(v) for k, v in record.args.items()}
        return True


SafeRedactionFilter = PIISanitizingFilter


def get_safe_logger(name: str = "govshield") -> logging.Logger:
    logger = logging.getLogger(name)
    if not any(isinstance(f, PIISanitizingFilter) for f in logger.filters):
        logger.addFilter(PIISanitizingFilter())
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
        handler.setFormatter(formatter)
        handler.addFilter(PIISanitizingFilter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


def compute_file_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


file_fingerprint = compute_file_hash