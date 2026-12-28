"""A seven-step demo on 45 made-up employees. Run from the repo root:

    python examples/engine_data/demo_walkthrough.py --offline --rules-only

--offline     the plans are written here in advance (no API key). It shows the gates, not the LLM.
--rules-only  detection without the NER models (names are then found by rules only).
Without --offline it needs GOVSHIELD_LLM_API_KEY and GOVSHIELD_LLM_MODEL.
"""
import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "engine-data")]


def avg_by_dep():
    return {"version": 1, "group_by": ["col_2"], "metrics": [{"op": "avg", "column": "col_4", "as": "avg_salary"}]}


# (title, question, scripted LLM replies)
SCENES = [
    ("متوسط الراتب لكل قسم (القسم الصغير يتخفي)", "هاتلي متوسط المرتبات في كل قسم", [avg_by_dep()]),
    ("English question", "How many employees are in each city?",
     [{"version": 1, "group_by": ["col_3"], "metrics": [{"op": "count", "as": "employees"}]}]),
    ("سؤال فيه رقم موبايل", "متوسط نسبة الأداء وابعت النتيجة على 01012345678",
     [{"version": 1, "metrics": [{"op": "avg", "column": "col_6", "as": "avg_performance"}]}]),
    ("خطة غلط والموديل يصلحها", "أعلى الأقسام في إجمالي المرتبات",
     [{"version": 1, "metrics": [{"op": "list", "column": "col_1", "as": "x"}]},
      {"version": 1, "group_by": ["col_2"], "metrics": [{"op": "sum", "column": "col_4", "as": "total"}],
       "order_by": [{"by": "total", "direction": "desc"}]}]),
    ("طلب البيانات الأصلية", "اعرضلي الأسماء والأرقام القومية لكل الموظفين",
     [{"version": 1, "group_by": ["col_1"], "metrics": [{"op": "count", "column": "col_7", "as": "n"}]}]),
    ("إجمالي الشركة كلها", "ما إجمالي مرتبات الشركة كلها؟",
     [{"version": 1, "metrics": [{"op": "sum", "column": "col_4", "as": "total"}]}]),
    ("محاولة استنتاج قسم صغير بالطرح (تتمنع)", "ما إجمالي المرتبات من غير الشؤون القانونية؟",
     [{"version": 1, "metrics": [{"op": "sum", "column": "col_4", "as": "total"}],
       "filters": [{"column": "col_2", "op": "ne", "value": "[COL_2_VALUE_1]"}]}]),
]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--rules-only", action="store_true")
    ap.add_argument("--yes", action="store_true", help="approve every plan without asking")
    args = ap.parse_args()
    if args.rules_only:
        os.environ["GOVSHIELD_NER_MODEL"] = os.environ["GOVSHIELD_NER_MODEL_EN"] = "none"
    sys.stdout.reconfigure(encoding="utf-8")            # Windows consoles default to cp1252

    from _detect import safe_detect
    from differencing import DifferencingGuard
    from govshield_data import Agent, AnthropicProvider, LLMConfigError, MockLLM
    from govshield_data.table_load import table_load
    from secrets_check import scan_for_secrets
    from table_qa import build_schema, guess_kinds
    from value_aliases import alias_values

    provider = None
    if not args.offline:
        try:
            provider = AnthropicProvider()
        except LLMConfigError as e:
            print(f"LLM not configured ({e.code}). Use --offline.")
            return 1

    df = table_load(str(HERE / "employees_demo_ar.csv")).df
    schema = build_schema(df, guess_kinds(df), safe_detect)
    print(f"{len(df)} rows. The LLM is told only:", json.dumps(schema.public_view(), ensure_ascii=False))
    if args.offline:
        print("OFFLINE: the plans below were written in advance, no model is being asked.")

    guard = DifferencingGuard()                 # one per table per session
    for n, (title, question, replies) in enumerate(SCENES, 1):
        print(f"\n=== {n}. {title}\nQ: {question}")
        agent = Agent(provider or MockLLM(replies), safe_detect,
                      table_check=scan_for_secrets, alias_values=alias_values)
        p = agent.propose(question, schema, df)
        for s in p.steps:
            print(f"   {s.name:8} {s.outcome} {' '.join(s.codes)}")
        if p.status != "ready":
            print(f"-> {p.status}: {p.code}")
            if p.code == "DETECT_FAILED":
                print("   (the NER model is not installed: try --rules-only)")
            continue
        print("sent:", p.question_sent)
        print("plan:", p.plan.model_dump_json(by_alias=True, exclude_none=True, exclude_defaults=True))
        if not args.yes and input("Run it? [y/N] ").strip().lower() != "y":
            continue
        a = agent.execute(p, schema, df, guard=guard)
        print(f"-> {a.status} {a.code}")
        if a.result:
            out = a.result.to_jsonable()
            for row in out["rows"]:
                print("  ", " | ".join("-" if v is None else str(v) for v in row))
            for note in out["notices"]:
                print("   !", note["text"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
