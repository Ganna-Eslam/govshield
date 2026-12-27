"""The review checklist for the Agent, on the 45-row demo table with the real modules (detector rules
only, NER models off; Hend's classifier, secrets check, value aliases and differencing guard) and a
scripted LLM."""
import sys
from decimal import ROUND_HALF_UP, Decimal

import pytest

from conftest import EXAMPLES, ROOT
from govshield_data import Agent, MockLLM
from govshield_data.table_load import table_load

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "engine-data"))

PLAN = {"version": 1, "group_by": ["col_2"], "metrics": [{"op": "avg", "column": "col_4", "as": "a"}]}


@pytest.fixture(scope="module")
def mods():
    mp = pytest.MonkeyPatch()
    mp.setenv("GOVSHIELD_NER_MODEL", "none")
    mp.setenv("GOVSHIELD_NER_MODEL_EN", "none")
    import table_qa
    from _detect import safe_detect
    from secrets_check import scan_for_secrets
    from value_aliases import alias_values
    from differencing import DifferencingGuard

    def build(llm):
        return Agent(llm, safe_detect, table_check=scan_for_secrets, alias_values=alias_values)

    yield table_qa, safe_detect, build, DifferencingGuard
    mp.undo()


@pytest.fixture(scope="module")
def data(mods):
    table_qa, detect, _, _ = mods
    df = table_load(str(EXAMPLES / "employees_demo_ar.csv")).df
    return df, table_qa.build_schema(df, table_qa.guess_kinds(df), detect)


def independent_averages(df):
    out = {}
    for dep, grp in df.groupby("القسم"):
        if len(grp) >= 5:
            total = sum(Decimal(v) for v in grp["الراتب"])
            out[dep] = str((total / len(grp)).quantize(Decimal("0.01"), ROUND_HALF_UP))
    return out


@pytest.mark.parametrize("question", [
    "ما متوسط الراتب في كل قسم؟",                        # فصحى
    "هاتلي متوسط المرتبات في كل قسم",                     # عامية
    "عايز أعرف كل قسم بيقبض كام في المتوسط",               # عامية
    "What is the average salary per department?",        # English
    "متوسط ال salary لكل department",                    # mixed
])
def test_languages(question, data, mods):
    _, _, build, Guard = mods
    df, schema = data
    agent = build(MockLLM([PLAN]))
    p = agent.propose(question, schema, df)
    assert p.status == "ready" and p.question_sent == question        # nothing over-masked
    r = agent.execute(p, schema, df, guard=Guard())
    assert dict(r.result.to_jsonable()["rows"]) == independent_averages(df)
    assert "الشؤون القانونية" not in dict(r.result.rows)              # 3 people: hidden


@pytest.mark.parametrize("secret,question", [
    ("01012345678", "متوسط الراتب وابعت النتيجة على 01012345678"),
    ("29801011234567", "What is the salary of 29801011234567?"),
    ("test.user@example.com", "متوسط الراتب للموظف test.user@example.com"),
])
def test_sensitive_values_in_the_question_stay_local(secret, question, data, mods):
    _, _, build, _ = mods
    df, schema = data
    llm = MockLLM([PLAN])
    p = build(llm).propose(question, schema, df)
    assert secret not in llm.everything_sent and secret not in p.question_sent


def test_llm_never_sees_table_values_even_across_replans_and_execution(data, mods):
    _, _, build, Guard = mods
    df, schema = data
    llm = MockLLM([{"version": 1, "rows": "all"}, PLAN])
    agent = build(llm)
    p = agent.propose("متوسط الراتب لكل قسم", schema, df)
    agent.execute(p, schema, df, guard=Guard())
    assert p.attempts == 2
    for value in [*df["الاسم"], *df["الرقم القومي"], *df["الراتب"], "المبيعات", "القاهرة"]:
        assert value not in llm.everything_sent


def test_department_name_in_the_question_is_hidden(data, mods):
    _, _, build, _ = mods
    df, schema = data
    llm = MockLLM([PLAN])
    build(llm).propose("متوسط الراتب في المبيعات", schema, df)
    assert "المبيعات" not in llm.everything_sent and "[COL_2_VALUE_1]" in llm.everything_sent


def test_disallowed_operation_then_fixed(data, mods):
    _, _, build, _ = mods
    df, schema = data
    llm = MockLLM([{"version": 1, "metrics": [{"op": "list", "column": "col_1", "as": "x"}]}, PLAN])
    p = build(llm).propose("متوسط الراتب لكل قسم", schema, df)
    assert (p.status, p.attempts) == ("ready", 2)
    assert "DISALLOWED_OPERATION" in llm.calls[1]["user"]


def test_every_attempt_fails(data, mods):
    _, _, build, Guard = mods
    df, schema = data
    llm = MockLLM(["not json"])
    agent = build(llm)
    p = agent.propose("متوسط الراتب", schema, df)
    assert (p.status, p.code, p.attempts, len(llm.calls)) == ("error", "BAD_RESPONSE", 3, 3)
    assert agent.execute(p, schema, df, guard=Guard()).result is None


def test_a_secret_in_any_cell_blocks_the_table(data, mods):
    _, _, build, _ = mods
    df, schema = data
    bad = df.copy()
    bad.iloc[0, 0] = "password: Xy7$kLm9Qp2"
    llm = MockLLM([PLAN])
    p = build(llm).propose("متوسط الراتب", schema, bad)
    assert (p.status, p.code, llm.calls) == ("blocked", "SECRET_IN_TABLE", [])


def test_total_minus_one_department_is_blocked(data, mods):
    _, _, build, Guard = mods
    df, schema = data
    total = {"version": 1, "metrics": [{"op": "sum", "column": "col_4", "as": "t"}]}
    without = {**total, "filters": [{"column": "col_2", "op": "ne", "value": "[COL_2_VALUE_1]"}]}
    agent, guard = build(MockLLM([total, without])), Guard()
    first = agent.execute(agent.propose("إجمالي المرتبات", schema, df), schema, df, guard=guard)
    second = agent.execute(agent.propose("إجمالي المرتبات من غير الشؤون القانونية", schema, df),
                           schema, df, guard=guard)
    assert (first.status, second.status, second.code) == ("answered", "blocked", "DIFFERENCING")
