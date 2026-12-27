"""Try the Agent against a real LLM on a made-up table. Run from the repo root:

    GOVSHIELD_LLM_API_KEY=... GOVSHIELD_LLM_MODEL=... python examples/engine_data/agent_demo.py "متوسط الراتب لكل قسم"

It shows the plan, asks for approval, then runs it locally. Needs the full privacy engine (NER model).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "engine-data")]

from _detect import safe_detect  # noqa: E402
from differencing import DifferencingGuard  # noqa: E402
from govshield_data import Agent, AnthropicProvider, LLMConfigError  # noqa: E402
from govshield_data.table_load import table_load  # noqa: E402
from secrets_check import scan_for_secrets  # noqa: E402
from table_qa import build_schema, guess_kinds  # noqa: E402
from value_aliases import alias_values  # noqa: E402


def main() -> int:
    question = sys.argv[1] if len(sys.argv) > 1 else "متوسط الراتب لكل قسم"
    try:
        provider = AnthropicProvider()
    except LLMConfigError as e:
        print(f"LLM not configured: {e.code}")
        return 1
    df = table_load(str(Path(__file__).with_name("employees_ar.csv"))).df
    schema = build_schema(df, guess_kinds(df), safe_detect)
    agent = Agent(provider, safe_detect, table_check=scan_for_secrets, alias_values=alias_values)
    proposal = agent.propose(question, schema, df)
    for s in proposal.steps:
        print(s.name, s.outcome, s.attempt or "", " ".join(s.codes))
    if proposal.status != "ready":
        print(proposal.status, proposal.code)
        return 1
    print("sent:", proposal.question_sent)
    print(proposal.plan.model_dump_json(by_alias=True, exclude_none=True, indent=1))
    if input("Run this plan? [y/N] ").strip().lower() != "y":
        return 0
    answer = agent.execute(proposal, schema, df, guard=DifferencingGuard())
    print(answer.status, answer.code)
    if answer.result:
        print(answer.result.to_jsonable())
    return 0


if __name__ == "__main__":
    sys.exit(main())
