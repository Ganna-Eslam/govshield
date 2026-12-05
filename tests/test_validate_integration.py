"""validate.py بيعمل detect() على الناتج كله، فالتوكنز العشوائية (أرقام hex) ممكن تتقرا كبيانات حساسة.
الاختبارات دي بتشغّل الـdetect والـvalidate الحقيقيين مرات كتير عشان نتأكد إن مفيش حجب عشوائي."""
import csv
import pathlib
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent / "privacy-engine"
sys.path.insert(0, str(ROOT))
for sub in ("detection", "policy", "files", "validation"):
    sys.path.insert(0, str(ROOT / sub))

import pipeline                                  # noqa: E402
import file_masker as fm                         # noqa: E402
from policy_engine import Policy                 # noqa: E402

SENTENCES = [
    "رقمي 29801011234567 وموبايلي 01012345678",
    "البطاقة الضريبية 123-456-789 والسجل التجاري 45678",
    "الرقم الوظيفي 45821 والمرتب 12,500 جنيه",
    "رقم الملف الطبي 1234567 للمريض يوسف حسن",
    "جواز السفر A12345678 ساري",
    "قضية رقم 1234 لسنة 2023 متأجلة",
    "رقم التأمينات 123456789 ورخصة القيادة رقم 12345678",
]
N = 200


@pytest.mark.parametrize("text", SENTENCES)
def test_protect_never_blocks_randomly(text):
    blocked = []
    for _ in range(N):
        r = pipeline.protect_verbose(text)
        if r["status"] != "protected":
            blocked.append(r.get("reason"))
        else:
            pipeline.close_session(r["session_id"])
    assert not blocked, f"{len(blocked)}/{N} blocked, e.g. {blocked[0]}"


def test_files_free_text_never_degrades_to_redacted_cell(tmp_path):
    src, dst = tmp_path / "a.csv", tmp_path / "m.csv"
    rows = [["name", "notes"]] + [
        [f"احمد {i}", "الرقم الوظيفي 45821 والمرتب 12,500 جنيه والبطاقة الضريبية 123-456-789"]
        for i in range(60)]
    with open(src, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)
    for _ in range(5):
        fm.mask_file(str(src), str(dst))
        assert "[[REDACTED_CELL]]" not in dst.read_text(encoding="utf-8-sig")


def test_keep_and_redact_values_pass_validate():
    pol = Policy.from_json({"allow_values": {"LANDLINE": ["02 2795 1234"]}, "types": {"SECRET": "REDACT"}})
    for _ in range(50):
        r = pipeline.protect_verbose("اتصلوا 02 27951234 او كلمة السر: Xy7pq92m والرقم 29801011234567", policy=pol)
        assert r["status"] == "protected", (r.get("reason"), r["steps"])
        assert "Xy7pq92m" not in r["safe_text"] and "02 27951234" in r["safe_text"]
        pipeline.close_session(r["session_id"])


def test_partial_overlap_leaks_are_closed_end_to_end():
    """اسم ملزوق في إيميل، ورابط فيه إيميل: مفيش جزء منهم يفضل ظاهر، والاسترجاع بيرجّع النص الأصلي."""
    cases = [
        ("وصل محمد علي@gmail.com النهاردة", ["محمد", "gmail"]),
        ("شوف https://portal.gov.eg/?user=ahmed@gmail.com&x=1 دلوقتي", ["portal.gov.eg", "ahmed", "x=1"]),
    ]
    for text, hidden in cases:
        r = pipeline.protect_verbose(text)
        assert r["status"] == "protected", (r.get("reason"), r["steps"])
        for h in hidden:
            assert h not in r["safe_text"], f"{h!r} still visible in {r['safe_text']!r}"
        assert pipeline.restore_text(r["safe_text"], r["session_id"]) == text
        pipeline.close_session(r["session_id"])
