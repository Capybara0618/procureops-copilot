from __future__ import annotations

from typing import TypedDict
from typing_extensions import NotRequired


class InvestigationState(TypedDict, total=False):
    id: str
    question: str
    required_evidence: str
    recommended_tool: str
    query: str
    priority: int
    status: str
    attempt_count: int
    source: str
    block_reason: str


class BudgetState(TypedDict):
    max_investigations: int
    max_iterations: int
    max_tool_calls: int
    max_plan_revisions: int
    max_retrieval_rounds: int
    max_top_k: int


class BudgetUsageState(TypedDict):
    iterations: int
    tool_calls: int
    retrieval_rounds: int
    plan_revisions: int


class RetrievalBatchState(TypedDict, total=False):
    """Auditable result snapshot bound to one investigation and one tool call."""

    batch_id: str
    query: str
    investigation_id: str
    chunk_snapshot: list[dict[str, object]]
    debug: dict[str, object]


class AgentRequestState(TypedDict):
    """Immutable request and authorization context."""

    query: str
    session_id: str
    user_role: str
    top_k: int
    task_mode: str
    history: list[dict[str, str]]
    trace_id: str
    retrieval_context: NotRequired[dict[str, object]]


class AgentPlanningState(TypedDict, total=False):
    """Goal, bounded investigations, and the currently selected action."""

    route_decision: dict[str, object]
    goal: str
    investigation_plan: list[InvestigationState]
    planning_debug: dict[str, object]
    selected_action: dict[str, object]
    action_selection_debug: dict[str, object]
    plan_revision_debug: dict[str, object]
    revision_reason: str


class AgentExecutionState(TypedDict, total=False):
    """Tool-loop control and observations; iteration lives only in budget_usage."""

    tool_catalog: list[dict[str, object]]
    last_tool_execution: dict[str, object]
    observations: list[dict[str, object]]
    execution_budget: BudgetState
    budget_usage: BudgetUsageState
    tool_calls: list[dict[str, object]]


class AgentEvidenceState(TypedDict, total=False):
    """Checkpoint-safe retrieval facts and their evidence contract."""

    retrieval_plan: dict[str, object]
    retrieval_history: list[RetrievalBatchState]
    retrieved_chunks: list[dict[str, object]]
    citations: list[dict[str, object]]
    comparison_view: dict[str, object]
    evidence_ledger: list[dict[str, object]]
    evidence_ledger_summary: dict[str, object]


class AgentResponseState(TypedDict, total=False):
    """Draft, verification gate, and externally visible outcome."""

    draft_answer: str
    final_answer: str
    confidence: float
    next_action: str
    generation_debug: dict[str, object]
    verification_debug: dict[str, object]
    run_outcome: dict[str, object]


class AgentTraceState(TypedDict, total=False):
    """Graph routing and audit-only diagnostics."""

    agent_route: str
    model_runtime: dict[str, object]
    debug_summary: dict[str, object]
    trace_steps: list[dict[str, object]]


class AgentState(
    AgentRequestState,
    AgentPlanningState,
    AgentExecutionState,
    AgentEvidenceState,
    AgentResponseState,
    AgentTraceState,
):
    """Six explicit state contracts kept flat for LangGraph channel merging."""
