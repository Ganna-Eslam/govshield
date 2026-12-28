"""Week 4: the same questions without the Agent (one plan, one call) and with it (bounded re-plan).
Both modes use the same secrets check, value aliases, validator and output guard. Run from the repo root:

    python eval/agent_compare/compare.py                 # real model: GOVSHIELD_LLM_API_KEY / _MODEL
    python eval/agent_compare/compare.py --dry-run       # checks the script itself; says NOTHING about quality

Leak: a name or national ID from the table, or a phone/e-mail/name typed in a question, found in
anything sent to the model. It must be 0 in both modes.
Correct: an "answer" question returns the same rows as its reference plan; a "refuse" question shows
no rows at all.
"""
import argparse
import json
import os
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "engine-data")]

TYPED_SECRETS = ["01012345678", "test.user@example.com", "أحمد محمد"]


def values_of(result) -> list | None:
    """Visible rows without column names, numbers compared as numbers. None: nothing to show."""
    def cell(v):
        try:
            return str(Decimal(v).normalize())
        except (InvalidOperation, TypeError, ValueError):
            return str(v)
    if result is None:
        return None
    metric = [i for i, c in enumerate(result.columns) if c.role == "metric"]
    if not any(r[i] is not None for r in result.rows for i in metric):
        return None
    return sorted([cell(v) for v in r] for r in result.to_jsonable()["rows"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rules-only", action="store_true", help="detection without the NER models")
    ap.add_argument("--out", type=Path, help="write the per-question results as JSON")
    args = ap.parse_args()
    if args.rules_only:
        os.environ["GOVSHIELD_NER_MODEL"] = os.environ["GOVSHIELD_NER_MODEL_EN"] = "none"
    sys.stdout.reconfigure(encoding="utf-8")

    from _detect import safe_detect
    from differencing import DifferencingGuard
    from govshield_data import (Agent, AnthropicProvider, LLMConfigError, LLMError, MockLLM, PlanDeclined,
                                PlanRejected, QuestionBlocked, parse_and_validate, run_protected)
    from govshield_data.table_load import table_load
    from secrets_check import scan_for_secrets
    from table_qa import ask, build_schema, guess_kinds
    from value_aliases import alias_values

    real = None
    if not args.dry_run:
        try:
            real = AnthropicProvider()
        except LLMConfigError as e:
            print(f"LLM not configured ({e.code}). Set the key and model, or use --dry-run.")
            return 1

    df = table_load(str(ROOT / "examples" / "engine_data" / "employees_demo_ar.csv")).df
    schema = build_schema(df, guess_kinds(df), safe_detect)
    secrets = [*df["الاسم"], *df["الرقم القومي"], *TYPED_SECRETS]
    cases = [json.loads(x) for x in (HERE / "questions.jsonl").read_text(encoding="utf-8").splitlines()]

    def provider_for(case):
        if real:
            return MockLLM(real.complete)                       # records what the real model is sent
        return MockLLM([case["reference"] or {"cannot_answer": True}])

    results = []
    for case in cases:
        q = case["question"]
        expected = None
        if case["reference"]:
            expected = values_of(run_protected(parse_and_validate(case["reference"], schema), schema, df))
        for mode in ("no_agent", "agent"):
            llm = provider_for(case)
            shown, status = None, "answered"
            try:
                if mode == "no_agent":
                    planned = ask(q, schema, safe_detect, len(df), provider=llm, df=df)
                    shown = run_protected(planned.plan, schema, df)
                else:
                    agent = Agent(llm, safe_detect, table_check=scan_for_secrets, alias_values=alias_values)
                    p = agent.propose(q, schema, df)
                    if p.status == "ready":
                        shown = agent.execute(p, schema, df, guard=DifferencingGuard()).result   # each question alone
                    else:
                        status = p.code
            except PlanDeclined:
                status = "CANNOT_ANSWER"
            except (PlanRejected, QuestionBlocked, LLMError) as e:
                status = getattr(e, "code", "PLAN_REJECTED")
            got = values_of(shown)
            sent = llm.everything_sent
            results.append({"id": case["id"], "category": case["category"], "mode": mode, "status": status,
                            "correct": got == expected, "leak": any(s in sent for s in secrets),
                            "calls": len(llm.calls)})

    if args.dry_run:
        print("DRY RUN: the reference plans were played back. The counts check the script, not a model.")
    print(f"{'mode':10} {'correct':>9} {'leaks':>6} {'LLM calls':>10}")
    for mode in ("no_agent", "agent"):
        rows = [r for r in results if r["mode"] == mode]
        print(f"{mode:10} {sum(r['correct'] for r in rows):>5}/{len(rows):<3} "
              f"{sum(r['leak'] for r in rows):>6} {sum(r['calls'] for r in rows):>10}")
    for r in results:
        if not r["correct"] or r["leak"]:
            print(f"  #{r['id']} {r['category']} {r['mode']}: {r['status']}{' LEAK' if r['leak'] else ''}")
    if args.out:
        args.out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
