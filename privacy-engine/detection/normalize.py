from __future__ import annotations
import re
import unicodedata
from dataclasses import dataclass

ZERO_WIDTH = {
    "\u200b", "\u200c", "\u200d", "\u2060", "\ufeff",
    "\u200e", "\u200f", "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",
}
TATWEEL = "\u0640"
# تشكيل عربي (فتحة، ضمة، كسرة، شدة، سكون، تنوين، ألف خنجرية...): بيتشال من النص المطبّع
DIACRITICS = {chr(c) for c in range(0x064B, 0x0653)} | {"\u0670", "\u0653", "\u0654", "\u0655"}
SKIPPABLE = ZERO_WIDTH | DIACRITICS
# حروف/أرقام متباعدة بمسافة واحدة (0 1 0 1 2 ... / a h m e d @ g m a i l): 5 رموز فأكتر ورا بعض.
# المسافات بين الرموز دي بس هي اللي بتتشال من النص المطبّع، والـoffsets بترجّع الكشف للأصل.
_SPACED_RUN = re.compile(r"(?<!\S)\S(?: \S){4,}(?!\S)")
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
        while o_end < len(self.original) and self.original[o_end] in SKIPPABLE:
            o_end += 1
        return o_start, o_end


def normalize(original: str) -> NormalizedText:
    out: list[str] = []
    offsets: list[int] = []
    drop_space: set[int] = set()
    for m in _SPACED_RUN.finditer(original):
        drop_space.update(i for i in range(m.start(), m.end()) if original[i] == " ")
    for i, ch in enumerate(original):
        if ch in SKIPPABLE or ch == TATWEEL or i in drop_space:
            continue
        for c in unicodedata.normalize("NFKC", ch).translate(_DIGITS):
            out.append(c)
            offsets.append(i)
    return NormalizedText(original, "".join(out), tuple(offsets))