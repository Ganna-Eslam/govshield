from __future__ import annotations
import unicodedata
from dataclasses import dataclass

ZERO_WIDTH = {
    "\u200b", "\u200c", "\u200d", "\u2060", "\ufeff",
    "\u200e", "\u200f", "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",
}
TATWEEL = "\u0640"
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "0123456789" * 2)


@dataclass(frozen=True)
class NormalizedText:
    original: str
    text: str
    offsets: tuple[int, ...]  # offsets[i] = index في الأصل للحرف i في النص المطبّع

    def to_original_span(self, start: int, end: int) -> tuple[int, int]:
        """يحوّل (start, end) في النص المطبّع إلى (start, end) في الأصل."""
        if not (0 <= start < end <= len(self.text)):
            raise ValueError(f"bad span {start}:{end}")
        o_start = self.offsets[start]
        o_end = self.offsets[end - 1] + 1
        while o_end < len(self.original) and self.original[o_end] in ZERO_WIDTH:
            o_end += 1
        return o_start, o_end


def normalize(original: str) -> NormalizedText:
    out: list[str] = []
    offsets: list[int] = []
    for i, ch in enumerate(original):
        if ch in ZERO_WIDTH or ch == TATWEEL:
            continue
        for c in unicodedata.normalize("NFKC", ch).translate(_DIGITS):
            out.append(c)
            offsets.append(i)
    return NormalizedText(original, "".join(out), tuple(offsets))