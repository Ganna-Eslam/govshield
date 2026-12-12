from dataclasses import dataclass, field
import re
from typing import Dict, List, Tuple

from core.exceptions import LeakDetectedError, SecretDetectedError
from detectors.egyptian_detectors import EntityMatch, detect_egyptian_entities

# High-risk secret patterns that immediately block the entire file
_BLOCKING_SECRET_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("PRIVATE_KEY", re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----")),
    ("AWS_ACCESS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GITHUB_TOKEN", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b")),
    ("OPENAI_OR_API_SK", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{20,}\b")),
    ("GOOGLE_API_KEY", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("JWT_BEARER_SECRET", re.compile(r"\beyJ[A-Za-z0-9_\-]{15,}\.[A-Za-z0-9_\-]{15,}\.[A-Za-z0-9_\-]{15,}\b")),
]

# General PII patterns (Arabic and English) to be masked
_GENERAL_PII_PATTERNS: List[Tuple[str, re.Pattern[str], str]] = [
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[EMAIL]"),
    ("IPV4", re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"), "[IP_ADDRESS]"),
    ("CREDIT_CARD", re.compile(r"(?<!\d)(?:4\d{3}|5[1-5]\d{2}|2[2-7]\d{2})[ -]?\d{4}[ -]?\d{4}[ -]?\d{4}(?!\d)"), "[CARD_NUMBER]"),
    ("ARABIC_FULL_NAME", re.compile(
        r"(?:الاسم(?:\s*بالكامل|\s*الرباعي|\s*الثلاثي)?|المواطن|الموظف|العميل|السيد(?:/ة)?)\s*[:\-]\s*"
        r"([\u0621-\u064A]{2,}(?:\s+[\u0621-\u064A]{2,}){1,3})"
    ), "[PERSON_NAME]"),
    ("ENGLISH_FULL_NAME", re.compile(
        r"(?:Full\s*Name|Employee\s*Name|Customer\s*Name|Name)\s*[:\-]\s*([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})"
    ), "[PERSON_NAME]"),
]


@dataclass
class SanitizationResult:
    sanitized_text: str
    masked_counts: Dict[str, int] = field(default_factory=dict)

    @property
    def total_masked(self) -> int:
        return sum(self.masked_counts.values())


def check_blocking_secrets(text: str) -> None:
    """Raises SecretDetectedError if the text contains a private key or secret token."""
    for secret_name, pattern in _BLOCKING_SECRET_PATTERNS:
        if pattern.search(text):
            raise SecretDetectedError(secret_name)


def sanitize_text(text: str) -> SanitizationResult:
    """
    Unified pipeline:
    1) Block the entire file if a private key or secret is found.
    2) Detect Egyptian entities + general entities and mask them accurately without overlap.
    """
    if not text:
        return SanitizationResult(sanitized_text="", masked_counts={})

    check_blocking_secrets(text)

    spans: List[EntityMatch] = []
    spans.extend(detect_egyptian_entities(text))

    for entity_type, pattern, placeholder in _GENERAL_PII_PATTERNS:
        for m in pattern.finditer(text):
            group_idx = 1 if m.lastindex and m.lastindex >= 1 else 0
            spans.append(EntityMatch(entity_type, m.start(group_idx), m.end(group_idx), placeholder))

    if not spans:
        return SanitizationResult(sanitized_text=text, masked_counts={})

    # Sort spans and resolve overlaps (longest first when sharing the same start position)
    spans.sort(key=lambda s: (s.start, -(s.end - s.start)))
    non_overlapping: List[EntityMatch] = []
    last_end = -1
    for sp in spans:
        if sp.start >= last_end:
            non_overlapping.append(sp)
            last_end = sp.end

    out_parts: List[str] = []
    counts: Dict[str, int] = {}
    cursor = 0
    for sp in non_overlapping:
        out_parts.append(text[cursor:sp.start])
        out_parts.append(sp.replacement)
        counts[sp.entity_type] = counts.get(sp.entity_type, 0) + 1
        cursor = sp.end
    out_parts.append(text[cursor:])

    return SanitizationResult(sanitized_text="".join(out_parts), masked_counts=counts)


def verify_no_leaks(text: str) -> None:
    """
    Verify the final output after reconstruction to ensure no secrets or sensitive values remain.
    """
    try:
        check_blocking_secrets(text)
    except SecretDetectedError:
        raise LeakDetectedError(findings_count=1)

    residual = detect_egyptian_entities(text)
    for _, pattern, _ in _GENERAL_PII_PATTERNS:
        for m in pattern.finditer(text):
            residual.append(EntityMatch("RESIDUAL_PII", m.start(), m.end(), ""))

    if residual:
        raise LeakDetectedError(findings_count=len(residual))