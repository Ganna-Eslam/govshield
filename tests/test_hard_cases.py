"""حالات صعبة (tests/testset_hard.txt): كشف + حماية كاملة، على الـpipeline الحقيقي بدون موديلات NER."""
import json
import pathlib
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent / "privacy-engine"
sys.path.insert(0, str(ROOT))
for sub in ("detection", "policy"):
    sys.path.insert(0, str(ROOT / sub))
sys.path.insert(0, str(HERE))

import pipeline                                  # noqa: E402
from detect import detect                        # noqa: E402
from make_testset import parse_source            # noqa: E402

ROWS = parse_source(str(HERE / "testset_hard.txt"))
NO_ROUNDTRIP = {"CARD", "SECRET", "PASSPORT"}
KEPT = {"URL", "IP"}                             # Phase 2: العام بيفضل KEEP (والخاص بيتحوّل)


def ids(rows):
    return [r["text"][:30] for r in rows]


def test_set_is_big_enough():
    assert len(ROWS) >= 60 and sum(1 for r in ROWS if not r["entities"]) >= 8


@pytest.mark.parametrize("row", ROWS, ids=ids(ROWS))
def test_every_sensitive_value_is_covered_and_clean_text_stays_clean(row):
    dets = detect(row["text"], ml=False) if "ml" in detect.__code__.co_varnames else detect(row["text"])
    if not row["entities"]:
        assert dets == [], f"false positive: {[(d.type, d.value) for d in dets]}"
        return
    for e in row["entities"]:
        covered = sum(max(0, min(e["end"], d.end) - max(e["start"], d.start)) for d in dets)
        assert covered >= 0.8 * (e["end"] - e["start"]), f"leak: {e['type']} {row['text'][e['start']:e['end']]!r}"


@pytest.mark.parametrize("row", [r for r in ROWS if r["entities"]], ids=ids([r for r in ROWS if r["entities"]]))
def test_protect_hides_the_values(row):
    r = pipeline.protect(row["text"])
    types = {e["type"] for e in row["entities"]}
    try:
        if "SECRET" in types:
            assert r["status"] == "blocked"
            assert all(row["text"][e["start"]:e["end"]] not in json.dumps(r, ensure_ascii=False)
                       for e in row["entities"] if e["type"] == "SECRET")
            return
        assert r["status"] == "protected", r
        for e in row["entities"]:
            v = row["text"][e["start"]:e["end"]]
            if e["type"] == "IP" and v == "8.8.8.8" or e["type"] == "URL":
                continue
            assert v not in r["safe_text"]
        if not (types & (NO_ROUNDTRIP | KEPT)):
            assert pipeline.restore_text(r["safe_text"], r["session_id"]) == row["text"]
    finally:
        if r.get("session_id"):
            pipeline.close_session(r["session_id"])
