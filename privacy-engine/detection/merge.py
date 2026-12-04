from dataclasses import replace

# كل ما الرقم أعلى، النوع أخطر ويكسب في التداخل. عدّليه براحتك.
SEVERITY = {
    "SECRET": 100,
    "CARD": 90, "IBAN": 90, "NID": 90, "PASSPORT": 90,
    "TAX_ID": 85,
    "COMMERCIAL_REG": 80,
    "PHONE": 70, "LANDLINE": 70, "IP": 70, "CAR_PLATE": 70,
    "EMAIL": 60,
    "URL": 55,
    "PERSON": 50,
}
DEFAULT_SEVERITY = 50


def severity(d) -> int:
    return SEVERITY.get(d.type, DEFAULT_SEVERITY)


def _overlap(a, b) -> bool:
    return a.start < b.end and b.start < a.end


def merge_same_type(dets, text):
    """نفس النوع المتداخل (أو أسماء ملتصقة) يتدمج في كشف واحد بالاتحاد."""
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


def resolve_overlaps(dets):
    """Tier1: الأعلى خطورة ثم الأطول ثم الأعلى ثقة. الخاسر بيتشال."""
    ranked = sorted(dets, key=lambda d: (-severity(d), -(d.end - d.start),
                                         -d.confidence, d.start))
    kept = []
    for d in ranked:
        if not any(_overlap(d, k) for k in kept):
            kept.append(d)
    return sorted(kept, key=lambda d: d.start)


def merge_detections(dets, text):
    return resolve_overlaps(merge_same_type(dets, text))