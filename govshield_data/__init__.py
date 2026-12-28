"""GovShield data engine (Phase 2, Heba): compute plan schema, validator and local compute engine."""
from .agent import Agent, AgentAnswer, AgentProposal, Step
from .errors import Issue, PlanRejected
from .executor import execute_plan
from .limits import DEFAULT_LIMITS, Limits
from .plan import ComputePlan, parse_plan
from .result import ComputeResult
from .schema_map import ColumnKind, ColumnSpec, TableSchema
from .classify_fallback import classify_column
from .llm import AnthropicProvider, LLMConfigError, LLMError, MockLLM, OpenAICompatProvider
from .output_guard import Notice, OutputPolicy, ProtectedResult, protect_result, run_protected
from .planner import PlanDeclined, PlannedQuery, request_plan
from .question_gate import GatedQuestion, QuestionBlocked, gate_question
from .validator import parse_and_validate, validate_plan

__all__ = [
    "Agent", "AgentAnswer", "AgentProposal", "Step", "AnthropicProvider", "ColumnKind", "ColumnSpec", "GatedQuestion", "LLMConfigError", "LLMError", "MockLLM", "OpenAICompatProvider", "Notice", "OutputPolicy", "PlanDeclined", "PlannedQuery", "ProtectedResult", "QuestionBlocked", "classify_column", "gate_question", "protect_result", "request_plan", "run_protected", "ComputePlan", "ComputeResult", "DEFAULT_LIMITS", "Issue", "Limits",
    "PlanRejected", "TableSchema", "execute_plan", "parse_and_validate", "parse_plan", "validate_plan",
]
