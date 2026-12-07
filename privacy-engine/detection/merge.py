from dataclasses import replace

SEVERITY = {
    "SECRET": 100,
    "CARD": 90, "IBAN": 90, "NID": 90, "PASSPORT": 90,
    "TAX_ID": 85, "SOCIAL_INS": 85,
    "COMMERCIAL_REG": 80, "MRN": 80, "HEALTH_INS": 80, "LICENSE_NO": 75,
    "PHONE": 70, "LANDLINE": 70, "IP": 70, "CAR_PLATE": 70, "EMPLOYEE_ID": 70,
    "CASE_NO": 65, "SALARY": 60,
    "EMAIL": 60,
    "URL": 55,
    "PERSON": 50,
}
DEFAULT_SEVERITY = 50

def severity(d): return SEVERITY.get(d.type, DEFAULT_SEVERITY)
def _overlap(a, b): return a.start < b.end and b.start < a.end

def merge_same_type(dets, text):
    out = []
    for d in sorted(dets, key=lambda x: (x.type, x.start, -x.end)):
        last = out[-1] if out else None
        if (last and last.type == d.type
                and (d.start < last.end or (d.type == "PERSON" and d.start == last.end))):
            if d.end > last.end:
                out[-1] = replace(last, end=d.end, value=text[last.start:d.end],
                                  confidence=max(last.confidence, d.confidence))
            else:
                out[-1] = replace(last, confidence=max(last.confidence, d.confidence))
            continue
        out.append(d)
    return out

def _free_segments(start, end, kept):
    """الأجزاء من [start, end) اللي مش متغطية بأي كشف في kept (قايمة (s, e))."""
    segs = [(start, end)]
    for ks, ke in kept:
        nxt = []
        for s, e in segs:
            if ke <= s or ks >= e:
                nxt.append((s, e))
                continue
            if s < ks:
                nxt.append((s, ks))
            if ke < e:
                nxt.append((ke, e))
        segs = nxt
    return segs


def resolve_overlaps(dets, text):
    """Tier1: الأعلى خطورة ثم الأطول ثم الأعلى ثقة.

    الكشف الأقل خطورة مبيتشالش لو اتداخل جزئياً: بيفضل بالجزء اللي مش متغطي (Fail-Closed).
    مثال: "محمد علي@gmail.com" -> EMAIL "علي@gmail.com" + PERSON "محمد" (مش بس EMAIL).
    القطع اللي مفيهاش حرف أو رقم (مسافات / علامات) بتتشال.
    """
    # كسر التعادل: نفس الخطورة والطول والثقة (رقم قومي 14 رقم بيعدّي Luhn بالصدفة ~10%)
    # الرقم القومي يكسب على الكارت، لأن الكارت بيتعمله REDACT ومبيرجعش.
    ranked = sorted(dets, key=lambda d: (-severity(d), -(d.end - d.start), -d.confidence,
                                         0 if d.type == "NID" else 1, d.start))
    kept, spans = [], []
    for d in ranked:
        segs = _free_segments(d.start, d.end, spans)
        if segs == [(d.start, d.end)]:
            kept.append(d)
            spans.append((d.start, d.end))
            continue
        for s, e in segs:                      # d اتداخل مع كشف أخطر: نحتفظ بالأجزاء الحرة
            while s < e and text[s].isspace():
                s += 1
            while e > s and text[e - 1].isspace():
                e -= 1
            if s >= e or not any(c.isalnum() for c in text[s:e]):
                continue
            kept.append(replace(d, start=s, end=e, value=text[s:e], source=f"{d.source}+rest"))
            spans.append((s, e))
    return sorted(kept, key=lambda d: d.start)


def merge_detections(dets, text):
    return resolve_overlaps(merge_same_type(dets, text), text)
