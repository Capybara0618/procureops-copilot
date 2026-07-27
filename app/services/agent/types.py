from __future__ import annotations

from typing import TypedDict
from typing_extensions import NotRequired


class AgentState(TypedDict):
    query: str
    session_id: str
    user_role: str
    top_k: int
    task_mode: str
    history: list[dict[str, str]]
    trace_id: str
    retrieval_context: NotRequired[dict[str, object]]
    route_decision: NotRequired[dict[str, object]]
    goal: NotRequired[str]
    investigation_plan: NotRequired[list[dict[str, object]]]
    planning_debug: NotRequired[dict[str, object]]
    active_investigation_id: NotRequired[str]
    selected_action: NotRequired[dict[str, object]]
    action_selection_debug: NotRequired[dict[str, object]]
    last_tool_execution: NotRequired[dict[str, object]]
    observations: NotRequired[list[dict[str, object]]]
    plan_revision_debug: NotRequired[dict[str, object]]
    iteration_count: NotRequired[int]
    execution_budget: NotRequired[dict[str, int]]
    budget_usage: NotRequired[dict[str, int]]
    retrieval_plan: NotRequired[dict[str, object]]
    tool_catalog: NotRequired[list[dict[str, object]]]
    # Checkpointed values deliberately stay JSON-serializable. Runtime domain
    # objects are reconstructed only at provider/tool boundaries.
    tool_calls: NotRequired[list[dict[str, object]]]
    tool_call_history: NotRequired[list[dict[str, object]]]
    citations: NotRequired[list[dict[str, object]]]
    compressed_context: NotRequired[str]
    retrieval_debug: NotRequired[dict[str, object]]
    retrieval_history: NotRequired[list[dict[str, object]]]
    comparison_view: NotRequired[dict[str, object]]
    evidence_ledger: NotRequired[list[dict[str, object]]]
    evidence_ledger_summary: NotRequired[dict[str, object]]
    draft_answer: NotRequired[str]
    final_answer: NotRequired[str]
    confidence: NotRequired[float]
    next_action: NotRequired[str]
    verification_debug: NotRequired[dict[str, object]]
    generation_debug: NotRequired[dict[str, object]]
    agent_route: NotRequired[str]
    run_outcome: NotRequired[dict[str, object]]
    revision_reason: NotRequired[str]
    debug_summary: NotRequired[dict[str, object]]
    model_runtime: NotRequired[dict[str, object]]
    trace_steps: NotRequired[list[dict[str, object]]]
    retrieved_chunks: NotRequired[list[dict[str, object]]]
