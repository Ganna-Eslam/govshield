"""Week 3: the Agent loop (observe, plan, approve, execute, evaluate, bounded re-plan)."""
import json

import pandas as pd
import pytest

from govshield_data import Agent, LLMError, MockLLM, OutputPolicy, TableSchema

PHONE = "01012345678"
SCHEMA = TableSchema.from_columns([("الاسم", "text"), ("القسم", "category"),
                                   ("الراتب", "currency"), ("الرقم القومي", "id")])
NAMES = [f"person{i}" for i in range(11)]
DF = pd.DataFrame({"الاسم": NAMES, "القسم": ["HR"] * 5 + ["IT"] * 6,
                   "الراتب": [str(5000 + i * 1000) for i in range(11)],
                   "الرقم القومي": [f"2990101{i:07d}" for i in range(11)]})


def fake_detect(text):
    i = text.find(PHONE)
    return [] if i < 0 else [{"type": "PHONE", "start": i, "end": i + len(PHONE)}]


class SecretInTable(ValueError):
    pass


class Blocked(Exception):
    code = "DIFFERENCING"


class Guard:
    def __init__(self, block=False):
        self.block, self.seen = block, 0

    def check_and_record(self, plan, schema, df):
        self.seen += 1
        if self.block:
            raise Blocked()


def no_mask(text, df, schema):
    return text, {}


def plan(metrics=None, **parts):
    return {"version": 1, "metrics": metrics or [{"op": "avg", "column": "col_3", "as": "a"}], **parts}


GOOD = plan(group_by=["col_2"])


def agent(*responses, table_check=lambda df: None, alias_values=no_mask, **kw):
    llm = MockLLM(list(responses))
    return llm, Agent(llm, fake_detect, table_check=table_check, alias_values=alias_values, **kw)


def sent(llm, i):
    return json.loads(llm.calls[i]["user"])


def run(a, p, schema=SCHEMA, guard=None, **kw):
    return a.execute(p, schema, DF, guard=guard or Guard(), **kw)


# ------------------------------------------------------------------ happy path

@pytest.mark.parametrize("question", [
    "متوسط الراتب لكل قسم",
    "هاتلي متوسط المرتبات في كل قسم",
    "What is the average salary per department?",
])
def test_propose_then_execute(question):
    llm, a = agent(GOOD)
    p = a.propose(question, SCHEMA, DF)
    assert (p.status, p.attempts) == ("ready", 1)
    assert [s.name for s in p.steps] == ["observe", "plan"]
    r = run(a, p)
    assert r.status == "answered"
    assert r.result.to_jsonable()["rows"] == [["HR", "7000.00"], ["IT", "12500.00"]]
    assert len(llm.calls) == 1                      # executing never calls the LLM


def test_nothing_is_computed_before_approval(monkeypatch):
    import govshield_data.agent as mod
    monkeypatch.setattr(mod, "run_protected", lambda *a, **k: pytest.fail("ran before approval"))
    _, a = agent(GOOD)
    assert a.propose("متوسط الراتب", SCHEMA, DF).status == "ready"


def test_llm_never_sees_rows_hidden_columns_or_sensitive_values():
    llm, a = agent(plan(filters=[{"column": "col_3", "op": "gt", "value": 0}]))
    run(a, a.propose(f"متوسط الراتب لصاحب {PHONE}", SCHEMA, DF))
    everything = llm.everything_sent
    for secret in [PHONE, "الرقم القومي", *NAMES, *DF["الرقم القومي"], "12000"]:
        assert secret not in everything
    assert "[PHONE_1]" in everything


def test_table_values_in_the_question_are_replaced_and_restored_locally():
    def mask(text, df, schema):
        return text.replace("IT", "[COL_2_VALUE_1]"), {"[COL_2_VALUE_1]": "IT"}

    llm, a = agent(plan(filters=[{"column": "col_2", "op": "eq", "value": "[COL_2_VALUE_1]"}]),
                   alias_values=mask)
    p = a.propose("متوسط الراتب في IT", SCHEMA, DF)
    assert "IT" not in sent(llm, 0)["question"] and p.plan.filters[0].value == "IT"
    assert run(a, p).result.to_jsonable()["rows"] == [["12500.00"]]


# ------------------------------------------------------------------ re-planning

def test_replans_with_codes_only():
    bad = plan([{"op": "avg", "column": "col_4", "as": "a"}],
               filters=[{"column": "col_2", "op": "eq", "value": "[PHONE_1]"}])
    llm, a = agent(bad, GOOD)
    p = a.propose(f"متوسط الراتب {PHONE}", SCHEMA, DF)
    assert (p.status, p.attempts) == ("ready", 2)
    second = sent(llm, 1)
    assert {"code": "SECRET_COLUMN", "path": "metrics[0].column"} in second["rejected"]
    assert set(second) == {"columns", "question", "rejected"}
    assert PHONE not in llm.everything_sent          # the restored original is never sent back
    assert "rejected" not in sent(llm, 0)


@pytest.mark.parametrize("bad", [
    {"version": 1, "select": ["*"]},                                     # raw rows: not in the format
    plan([{"op": "select_raw", "column": "col_1", "as": "x"}]),
    plan([{"op": "count", "column": "col_4", "as": "n"}]),               # identifier column
    plan(group_by=["col_1"]),                                            # one group per person
])
def test_attempts_are_bounded_and_nothing_runs(bad):
    llm, a = agent(bad, max_attempts=3)
    p = a.propose("اعرضلي كل السجلات الأصلية", SCHEMA, DF)
    assert (p.status, p.plan, len(llm.calls)) == ("rejected", None, 3)
    guard = Guard()
    r = run(a, p, guard=guard)
    assert (r.status, r.code, r.result, guard.seen) == ("blocked", "NOT_APPROVABLE", None, 0)


def test_unreadable_reply_is_retried():
    _, a = agent("not json at all", GOOD)
    assert a.propose("متوسط الراتب", SCHEMA, DF).attempts == 2


@pytest.mark.parametrize("code", ["AUTH_FAILED", "TIMEOUT", "RATE_LIMITED"])
def test_provider_errors_stop_at_once(code):
    llm, a = agent(LLMError(code))
    p = a.propose("متوسط الراتب", SCHEMA, DF)
    assert (p.status, p.code, len(llm.calls)) == ("error", code, 1)


def test_declined_is_not_retried():
    llm, a = agent({"cannot_answer": True})
    p = a.propose("اكتب قصيدة", SCHEMA, DF)
    assert (p.status, p.code, len(llm.calls)) == ("declined", "CANNOT_ANSWER", 1)


@pytest.mark.parametrize("attempts", [0, 6])
def test_max_attempts_has_a_ceiling(attempts):
    with pytest.raises(ValueError):
        agent(GOOD, max_attempts=attempts)


# ------------------------------------------------------------------ closed-fail

def test_broken_detect_sends_nothing():
    llm = MockLLM([GOOD])

    def boom(_):
        raise RuntimeError("x")

    p = Agent(llm, boom, table_check=lambda df: None, alias_values=no_mask).propose("متوسط الراتب", SCHEMA, DF)
    assert (p.status, p.code, llm.calls) == ("blocked", "DETECT_FAILED", [])


@pytest.mark.parametrize("error,code", [(SecretInTable("x"), "SECRET_IN_TABLE"),
                                        (RuntimeError("x"), "TABLE_CHECK_FAILED")])
def test_table_check_failure_blocks_both_steps(error, code):
    def check(df):
        raise error

    llm, a = agent(GOOD, table_check=check)
    p = a.propose("متوسط الراتب", SCHEMA, DF)
    assert (p.status, p.code, llm.calls) == ("blocked", code, [])
    _, ok = agent(GOOD)
    r = run(a, ok.propose("متوسط الراتب", SCHEMA, DF))
    assert (r.status, r.code, r.result) == ("blocked", code, None)


def test_broken_masking_sends_nothing():
    llm, a = agent(GOOD, alias_values=lambda *a: 1 / 0)
    p = a.propose("متوسط الراتب", SCHEMA, DF)
    assert (p.code, llm.calls) == ("MASK_FAILED", [])


def test_table_with_only_hidden_columns_sends_nothing():
    llm, a = agent(GOOD)
    p = a.propose("كام واحد", TableSchema.from_columns([("رقم قومي", "id")]), DF)
    assert (p.code, llm.calls) == ("NO_USABLE_COLUMNS", [])


def test_differencing_block_returns_no_result_and_does_not_replan():
    llm, a = agent(GOOD)
    r = run(a, a.propose("متوسط الراتب", SCHEMA, DF), guard=Guard(block=True))
    assert (r.status, r.code, r.result, len(llm.calls)) == ("blocked", "DIFFERENCING", None, 1)


def test_column_kind_changed_after_approval_is_caught():
    _, a = agent(GOOD)
    p = a.propose("متوسط الراتب", SCHEMA, DF)
    changed = TableSchema.from_columns([("الاسم", "text"), ("القسم", "category"),
                                        ("الراتب", "id"), ("الرقم القومي", "id")])
    r = run(a, p, changed)
    assert (r.status, r.code, r.result) == ("blocked", "SECRET_COLUMN", None)


def test_small_group_is_not_replanned_around():
    llm, a = agent(plan(filters=[{"column": "col_3", "op": "eq", "value": 5000}]), GOOD)
    r = run(a, a.propose("راتب أقل واحد", SCHEMA, DF))
    assert r.status == "nothing_to_show" and len(llm.calls) == 1
    assert "5000" not in json.dumps(r.result.to_jsonable(), ensure_ascii=False)


def test_output_policy_is_respected():
    _, a = agent(GOOD)
    r = run(a, a.propose("متوسط الراتب", SCHEMA, DF), policy=OutputPolicy(min_group_size=6, lang="en"))
    assert r.result.to_jsonable()["rows"] == [["IT", "12500.00"]]


def test_trace_and_repr_carry_no_values():
    _, a = agent(plan(filters=[{"column": "col_2", "op": "eq", "value": "[PHONE_1]"}]))
    p = a.propose(f"متوسط {PHONE}", SCHEMA, DF)
    text = repr(p) + repr(run(a, p))
    assert PHONE not in text and "person1" not in text
