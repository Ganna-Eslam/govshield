import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (os.path.join(BASE, "local-service"), os.path.join(BASE, "privacy-engine")):
    if p not in sys.path:
        sys.path.insert(0, p)

import local_calc  # noqa: E402
import pipeline  # noqa: E402


def labels(q, vals):
    return {k: v for k, v in local_calc.compute(q, vals)}


def test_half_double_english_and_arabic():
    assert labels("tell me the half of this salary", [12000])["half"] == 6000
    assert labels("what is double my salary", [12000])["double"] == 24000
    assert labels("\u0646\u0635 \u0627\u0644\u0645\u0631\u062a\u0628 \u0643\u0627\u0645", [12000])["half"] == 6000
    assert labels("\u0636\u0639\u0641 \u0627\u0644\u0645\u0631\u062a\u0628", [12000])["double"] == 24000


def test_monthly_to_yearly():
    assert labels("my salary is in month how i take in year", [1000])["per year (12 months)"] == 12000
    assert labels("\u0645\u0631\u062a\u0628\u064a \u0641\u064a \u0627\u0644\u0634\u0647\u0631 \u0643\u0627\u0645 \u0641\u064a \u0627\u0644\u0633\u0646\u0629", [1000])["per year (12 months)"] == 12000
    assert "per year (12 months)" not in labels("what is my yearly raise", [1000])


def test_text_word_with_article_is_not_half():
    assert local_calc.compute("\u0627\u0643\u062a\u0628 \u0627\u0644\u0646\u0635 \u062f\u0647", [12000]) == []


def test_percent_variants():
    r = labels("raise my salary by 20%", [10000])
    assert r["20% of the value"] == 2000
    assert r["the value after an increase of 20%"] == 12000
    assert "the value after a decrease of 20%" not in r
    d = labels("\u062e\u0635\u0645 10% \u0645\u0646 \u0627\u0644\u0631\u0627\u062a\u0628", [10000])
    assert d["the value after a decrease of 10%"] == 9000


def test_sum_and_average_need_two_values():
    r = labels("sum and average", [100, 300])
    assert r["sum"] == 400 and r["average"] == 200
    assert local_calc.compute("sum", [100]) == []


def test_no_operation_means_no_hint():
    assert local_calc.compute("hello there", [12000]) == []


def test_parse_arabic_digits_and_commas():
    assert local_calc.parse_amount("\u0661\u0662\u0660\u0660\u0660") == 12000
    assert local_calc.parse_amount("12,000 EGP") == 12000


def test_add_hint_with_real_vault_returns_token_not_value():
    sid = pipeline.new_session()
    try:
        tok = pipeline.tokenize(sid, "SALARY", "12000")
        safe = f"half of this salary {tok}"
        out, extra = local_calc.add_hint("half of this salary 12000", safe, sid, pipeline)
        assert out.startswith(safe) and "6000" not in out
        (ctok, cval), = extra.items()
        assert cval == "6000" and ctok in out
        assert pipeline.restore_text(out, sid).count("6000") >= 1
    finally:
        pipeline.close_session(sid)


def test_add_hint_never_raises():
    out, extra = local_calc.add_hint("half", "x [[SALARY_AAAA]]", "nope", pipeline)
    assert out == "x [[SALARY_AAAA]]" and extra == {}
