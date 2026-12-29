"""Money columns are masked by what their header says (salary, budget), and a bare number is never guessed as an ADDRESS."""
import os
import sys
import tempfile

os.environ.setdefault("GOVSHIELD_NER_MODEL", "none")
os.environ.setdefault("GOVSHIELD_NER_MODEL_EN", "none")
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "privacy-engine", "files"))

import file_masker as fm  # noqa: E402
import detect as detect_mod  # noqa: E402
from base import Detection  # noqa: E402


def _model_that_guesses_address(real):
    """Stands in for GLiNER: calls everything an address, except inside rules_only()."""
    def fake(text, ml=True):
        out = list(real(text, ml=False))
        if not getattr(detect_mod._LOCAL, "rules_only", False):
            out.append(Detection("ADDRESS", 0, len(text), text, 0.7, "gliner"))
        return out
    return fake


def _mask(tmp, body):
    src, dst = os.path.join(tmp, "t.csv"), os.path.join(tmp, "t.masked.csv")
    with open(src, "w", encoding="utf-8-sig") as f:
        f.write(body)
    fm.mask_file(src, dst, map_file=os.path.join(tmp, "m.json"), key_file=os.path.join(tmp, "k.key"))
    return open(dst, encoding="utf-8-sig").read()


def test_headers_decide_salary_and_budget_and_numbers_are_not_addresses(monkeypatch):
    monkeypatch.setattr(fm, "detect", _model_that_guesses_address(detect_mod.detect))
    fm._free_text_dets.cache_clear()
    with tempfile.TemporaryDirectory() as tmp:
        out = _mask(tmp, "المحافظة,الراتب,الميزانية,النسبة\nالقاهرة,7013,987654,15%\nالجيزة,8100,876543,8%\n")
    assert "[[SALARY_" in out and "[[BUDGET_" in out and "[[ADDRESS_" in out        # the word column is still an address
    assert "7013" not in out and "987654" not in out and "ADDRESS_" not in out.split("\n")[1].split(",", 1)[1]
    assert "15%" in out and "8%" in out                                              # a plain percentage column stays
    fm._free_text_dets.cache_clear()


def test_english_headers_and_employee_salary_header():
    assert fm.classify_header("Monthly Salary") == "SALARY"
    assert fm.classify_header("راتب الموظف") == "SALARY"
    assert fm.classify_header("Total Budget") == "BUDGET"
    assert fm.classify_header("الميزانية") == "BUDGET" and fm.classify_header("إجمالي المصروفات") == "BUDGET"
    assert fm.classify_header("اسم الموظف") == "PERSON"                               # unchanged


def test_a_phone_number_cell_is_still_masked():
    fm._free_text_dets.cache_clear()
    dets = fm._free_text_dets("01012345678")
    assert any(d.type == "PHONE" for d in dets)
    fm._free_text_dets.cache_clear()
