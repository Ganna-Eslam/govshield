"""القيم الفئوية اللي في السؤال مبتروحش للـ LLM، وبترجع محلياً في الخطة."""
import json
import os
import sys

import pandas as pd
import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import table_qa  # noqa: E402
from govshield_data import MockLLM, PlanRejected, TableSchema  # noqa: E402

DF = pd.DataFrame({"القسم": ["المالية", "الإدارة"] * 6, "الراتب": range(8000, 8012)})
SCHEMA = TableSchema.from_columns([("القسم", "category"), ("الراتب", "currency")])


def plan(value):
    return {"version": 1, "filters": [{"column": "col_1", "op": "eq", "value": value}],
            "metrics": [{"op": "avg", "column": "col_2", "as": "a"}]}


@pytest.mark.parametrize("question", ["متوسط الراتب في قسم المالية", "متوسط الراتب للمالية",
                                      "متوسط الراتب بالماليه", "والمالية متوسطها كام؟"])
def test_value_is_hidden_from_the_llm_and_restored_locally(question):
    llm = MockLLM([plan("[COL_1_VALUE_1]")])
    planned = table_qa.ask(question, SCHEMA, lambda s: [], len(DF), provider=llm, df=DF)
    sent = json.loads(llm.calls[0]["user"])["question"]
    assert "[COL_1_VALUE_1]" in sent and "مالي" not in llm.calls[0]["user"]
    assert planned.plan.filters[0].value == "المالية"


def test_alef_spelling_difference_is_still_hidden():
    text, mapping = table_qa.alias_values("كام واحد في الاداره؟", DF, SCHEMA)
    assert list(mapping.values()) == ["الإدارة"] and "الاداره" not in text


def test_part_of_a_word_and_existing_placeholders_are_left_alone():
    df = pd.DataFrame({"x": ["مال", "NAME"]})
    schema = TableSchema.from_columns([("x", "category")])
    text = "رأس المالية [NAME_1]"
    assert table_qa.alias_values(text, df, schema) == (text, {})


def test_unknown_placeholder_is_refused():
    llm = MockLLM([plan("[COL_1_VALUE_9]")])
    with pytest.raises(PlanRejected):
        table_qa.ask("متوسط المالية", SCHEMA, lambda s: [], len(DF), provider=llm, df=DF)
