"""Advanced mode agent loop: planner -> coder -> (check, run) -> fixer, with a scripted model."""
import json

import pandas as pd
import pytest

from govshield_data import MockLLM, PlanDeclined, TableSchema
from govshield_data.code_agent import AdvancedFailed, prepare_frame, restore_in_code, run_advanced
from govshield_data.question_gate import GatedQuestion

SECRET_CITY = "Zagazig-77"


def _df():
    return pd.DataFrame({"dept": ["IT", "IT", "HR", "HR", "HR", "IT"], "pay": ["1,000", "2000", "3000", "4000", "5000", "6000"],
                         "city": [SECRET_CITY, "Cairo", "Cairo", "Giza", "Giza", "Cairo"]})


def _schema():
    return TableSchema.from_columns([("dept", "category"), ("pay", "number"), ("city", "category")])


def _gated(text="average pay per department", repl=None):
    return GatedQuestion(text, dict(repl or {}))


def _llm(coder, fixer=None, steps=("group by col_1", "average col_2")):
    fixes = list(fixer or [])

    def respond(system, user, schema):
        if system.startswith("You plan"):
            return {"steps": list(steps)}
        if system.startswith("You write"):
            return coder
        return fixes.pop(0) if fixes else {"code": "result = 1"}
    return MockLLM(respond)


GOOD = {"code": "result = df.groupby('col_1')['col_2'].mean().reset_index()"}


def test_happy_path_and_the_model_never_sees_a_value():
    llm = _llm(GOOD)
    res = run_advanced(_gated(), _schema(), _df(), llm)
    assert res.columns == ["col_1", "col_2"] and sorted(map(tuple, res.rows)) == [("HR", "4000.0"), ("IT", "3000.0")]
    assert res.attempts == 1 and res.steps == ["group by col_1", "average col_2"]
    sent = json.dumps(llm.calls, ensure_ascii=False)
    for secret in (SECRET_CITY, "4000", "Zagazig", "1,000"):
        assert secret not in sent


def test_prepare_frame_parses_numbers_and_renames():
    f = prepare_frame(_df(), _schema())
    assert list(f.columns) == ["col_1", "col_2", "col_3"] and f["col_2"].tolist()[:2] == [1000.0, 2000.0]


def test_refused_code_goes_to_the_fixer_with_codes_only():
    bad = {"code": "import os\nresult = os.listdir('.')"}
    llm = _llm(bad, fixer=[GOOD])
    res = run_advanced(_gated(), _schema(), _df(), llm)
    assert res.attempts == 2 and res.rows
    fixer_call = [c for c in llm.calls if c["system"].startswith("Your previous")][0]
    sent = json.loads(fixer_call["user"])
    assert sent["problems"][0]["code"] == "FORBIDDEN_IMPORT" and "message" not in sent["problems"][0]


def test_runtime_error_is_fixed_and_the_error_text_is_not_sent():
    llm = _llm({"code": "result = df['col_9'].sum()"}, fixer=[GOOD])
    res = run_advanced(_gated(), _schema(), _df(), llm)
    assert res.attempts == 2
    sent = [c["user"] for c in llm.calls if c["system"].startswith("Your previous")][0]
    assert json.loads(sent)["problems"] == [{"code": "RUNTIME_KEYERROR", "line": 1}]


def test_gives_up_after_the_allowed_attempts():
    llm = _llm({"code": "result = df['nope']"}, fixer=[{"code": "result = df['nope']"}] * 5)
    with pytest.raises(AdvancedFailed) as e:
        run_advanced(_gated(), _schema(), _df(), llm, max_attempts=3)
    assert e.value.code == "RUNTIME_KEYERROR"
    assert len([c for c in llm.calls if c["system"].startswith("Your previous")]) == 2


def test_placeholders_are_restored_only_locally():
    repl = {"[COL_3_VALUE_1]": SECRET_CITY}
    llm = _llm({"code": "result = df[df['col_3'] == '[COL_3_VALUE_1]'][['col_1', 'col_2']]"})
    res = run_advanced(_gated("pay of [COL_3_VALUE_1]", repl), _schema(), _df(), llm)
    assert res.rows == [["IT", "1000.0"]] and "[COL_3_VALUE_1]" in res.code and SECRET_CITY not in res.code
    assert SECRET_CITY not in json.dumps(llm.calls)


def test_restore_in_code_rejects_leftover_tokens_and_escapes_quotes():
    assert restore_in_code("x = '[NAME_1]'", {"[NAME_1]": "O'Neil"}) == "x = 'O\\'Neil'"
    assert restore_in_code("x = '[NAME_2]'", {"[NAME_1]": "A"}) is None


def test_cannot_answer_is_a_decline():
    with pytest.raises(PlanDeclined):
        run_advanced(_gated(), _schema(), _df(), _llm({"cannot_answer": True}))


def test_earlier_turns_are_sent_to_the_model_as_previous():
    llm = _llm(GOOD)
    hist = [{"question": "average pay per department", "code": "result = df.groupby('col_1').size()"}]
    run_advanced(_gated("make it a pie"), _schema(), _df(), llm, history=hist)
    coder = [json.loads(c["user"]) for c in llm.calls if c["system"].startswith("You write")][0]
    assert coder["previous"] == hist and coder["question"] == "make it a pie"
