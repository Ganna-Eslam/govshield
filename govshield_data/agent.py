"""The Agent loop (Phase 2, week 3): observe -> plan -> [user approves] -> execute -> evaluate,
with a bounded number of re-plans.

Two calls, matching "show the plan, run it after approval":

    agent = Agent(provider, detect, table_check=scan_for_secrets, alias_values=alias_values)
    proposal = agent.propose(question, schema, df)               # talks to the LLM, computes nothing
    answer   = agent.execute(proposal, schema, df, guard=guard)  # local only, after the user approves

table_check and alias_values come from engine-data/ (secrets_check, value_aliases) and guard is a
differencing.DifferencingGuard, one per table per session. They are required arguments, so a caller
cannot drop one by forgetting it.

What the LLM receives: column aliases/kinds/safe labels, the question after detect() with table
values replaced, and on a re-plan the refusal codes. Never rows, results, or the refused plan.

Re-planning happens only when a plan is refused or unreadable. It does NOT happen after approval: if
a guard blocks or hides a result, a loop that tried another plan would be searching for a way around it.

Closed-fail: every failure ends in a status with a code; nothing partial is run or returned.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from .errors import Issue, PlanRejected
from .limits import DEFAULT_LIMITS, Limits
from .llm import LLMError, LLMProvider
from .output_guard import OutputPolicy, ProtectedResult, default_label_scan, run_protected
from .plan import ComputePlan
from .planner import PlanDeclined, plan_once
from .question_gate import GatedQuestion, QuestionBlocked, gate_question
from .schema_map import TableSchema
from .validator import validate_plan

MAX_ATTEMPTS_CEILING = 5
_NOT_FIXABLE = {"TABLE_TOO_LARGE"}          # another plan cannot change these


@dataclass(frozen=True)
class Step:
    """One line of the trace. Codes only: safe to log and to show."""
    name: str                   # observe | plan | execute | evaluate
    outcome: str                # ok | rejected | declined | blocked | error
    attempt: int = 0
    codes: tuple[str, ...] = ()


@dataclass
class AgentProposal:
    status: str                 # ready | blocked | declined | rejected | error
    code: str = ""
    plan: ComputePlan | None = field(default=None, repr=False)      # filter values may hold originals
    question_sent: str = field(default="", repr=False)
    attempts: int = 0
    issues: list[Issue] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)


@dataclass
class AgentAnswer:
    status: str                 # answered | nothing_to_show | blocked
    code: str = ""
    result: ProtectedResult | None = field(default=None, repr=False)
    steps: list[Step] = field(default_factory=list)


def _table_problem(table_check, df) -> str:
    try:
        table_check(df)
    except Exception as e:
        return "SECRET_IN_TABLE" if type(e).__name__ == "SecretInTable" else "TABLE_CHECK_FAILED"
    return ""


class Agent:
    def __init__(self, provider: LLMProvider, detect, *, table_check, alias_values,
                 max_attempts: int = 3, limits: Limits = DEFAULT_LIMITS):
        if not 1 <= max_attempts <= MAX_ATTEMPTS_CEILING:
            raise ValueError(f"max_attempts must be between 1 and {MAX_ATTEMPTS_CEILING}")
        self._provider, self._detect = provider, detect
        self._table_check, self._alias_values = table_check, alias_values
        self._max_attempts, self._limits = max_attempts, limits

    # ------------------------------------------------------------------ before approval

    def propose(self, question: str, schema: TableSchema, df) -> AgentProposal:
        steps: list[Step] = []

        def stop(status, code, attempt=0, issues=(), name="plan"):
            steps.append(Step(name, status, attempt, (code,)))
            return AgentProposal(status, code, attempts=attempt, issues=list(issues), steps=steps)

        # observe: everything that may leave this machine is prepared here
        problem = _table_problem(self._table_check, df)
        if problem:
            return stop("blocked", problem, name="observe")
        try:
            gated = gate_question(question, self._detect)
        except QuestionBlocked as e:
            return stop("blocked", e.code, name="observe")
        if not schema.public_view():
            return stop("blocked", "NO_USABLE_COLUMNS", name="observe")
        try:
            text, hidden = self._alias_values(gated.text, df, schema)
        except Exception:
            return stop("blocked", "MASK_FAILED", name="observe")
        gated = GatedQuestion(text, {**gated.replacements, **hidden})
        steps.append(Step("observe", "ok"))

        rejected: list[Issue] = []
        last_code = ""
        for attempt in range(1, self._max_attempts + 1):
            try:
                planned = plan_once(gated, schema, self._provider, rejected=rejected,
                                    n_rows=len(df), limits=self._limits)
            except PlanDeclined:
                return stop("declined", "CANNOT_ANSWER", attempt)
            except PlanRejected as e:
                rejected, last_code = e.issues, "PLAN_REJECTED"
                codes = tuple(sorted({i.code for i in e.issues}))
                steps.append(Step("plan", "rejected", attempt, codes))
                if _NOT_FIXABLE & set(codes):
                    return AgentProposal("rejected", last_code, attempts=attempt,
                                         issues=rejected, steps=steps)
            except LLMError as e:
                if e.code != "BAD_RESPONSE":            # auth, timeout...: asking again cannot help
                    return stop("error", e.code, attempt)
                rejected, last_code = [], e.code
                steps.append(Step("plan", "error", attempt, (e.code,)))
            except Exception:
                return stop("error", "INTERNAL", attempt)
            else:
                steps.append(Step("plan", "ok", attempt))
                return AgentProposal("ready", plan=planned.plan, question_sent=gated.text,
                                     attempts=attempt, steps=steps)
        status = "error" if last_code == "BAD_RESPONSE" else "rejected"
        return AgentProposal(status, last_code, attempts=self._max_attempts, issues=rejected, steps=steps)

    # ------------------------------------------------------------------ after approval

    def _label_is_sensitive(self, label: str) -> bool:
        try:
            return default_label_scan(label) or bool(self._detect(label))
        except Exception:
            return True                                 # unknown means unsafe

    def execute(self, proposal: AgentProposal, schema: TableSchema, df, *, guard,
                policy: OutputPolicy = OutputPolicy()) -> AgentAnswer:
        """Call only after the user approved `proposal`. Never talks to the LLM."""
        steps: list[Step] = []

        def block(code):
            steps.append(Step("execute", "blocked", codes=(code,)))
            return AgentAnswer("blocked", code, steps=steps)

        if proposal.status != "ready" or proposal.plan is None:
            return block("NOT_APPROVABLE")
        problem = _table_problem(self._table_check, df)         # the table may not be the one seen before
        if problem:
            return block(problem)
        own = policy.label_is_sensitive
        guarded = replace(policy, label_is_sensitive=lambda s: self._label_is_sensitive(s) or bool(own and own(s)))
        try:
            validate_plan(proposal.plan, schema, n_rows=len(df), limits=self._limits)
            guard.check_and_record(proposal.plan, schema, df)   # differencing: before anything is shown
            result = run_protected(proposal.plan, schema, df, guarded, self._limits)
        except PlanRejected as e:
            return block(e.issues[0].code if e.issues else "PLAN_REJECTED")
        except Exception as e:                                  # includes DifferencingBlocked (has a code)
            return block(getattr(e, "code", "INTERNAL"))
        steps.append(Step("execute", "ok"))

        # evaluate: is there anything to show? A null cell or an empty table is not an answer.
        metric_at = [i for i, c in enumerate(result.columns) if c.role == "metric"]
        visible = any(row[i] is not None for row in result.rows for i in metric_at)
        status = "answered" if visible else "nothing_to_show"
        steps.append(Step("evaluate", "ok", codes=tuple(n.code for n in result.notices)))
        return AgentAnswer(status, result=result, steps=steps)
