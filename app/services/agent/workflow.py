from __future__ import annotations

import json
import time
from typing import Callable

from sqlalchemy.orm import Session

from app.schemas.common import Citation
from app.services.agent.evidence import build_evidence_ledger, build_execution_budget
from app.services.agent.llm import LLMClient
from app.services.agent.tools import build_tool_call, build_tool_registry, get_tool_catalog, resolve_tool_invocation
from app.services.agent.types import AgentState
from app.services.retrieval.service import RetrievedChunk, RetrievalService
from langgraph.graph import END, StateGraph

TASK_TOOL_DEFAULTS = {
    "procurement_fit_review": ["search_knowledge"],
    "legal_contract_review": ["search_knowledge", "compare_evidence"],
}


class KnowledgeGraphBuilder:
    def __init__(self, *, llm_client: LLMClient, retrieval_service: RetrievalService) -> None:
        self.llm_client = llm_client
        self.retrieval_service = retrieval_service
        self.tool_registry = build_tool_registry()

    def build(self, db: Session, *, checkpointer=None):
        graph = StateGraph(AgentState)
        graph.add_node("intent_router", self._wrap("意图路由", lambda state: self.intent_router(state)))
        graph.add_node("task_decomposer", self._wrap("问题分解", lambda state: self.task_decomposer(state)))
        graph.add_node("retrieval_planner", self._wrap("检索规划", lambda state: self.retrieval_planner(state)))
        graph.add_node("tool_selector", self._wrap("工具选择", lambda state: self.tool_selector(state)))
        graph.add_node("tool_executor", self._wrap("工具执行", lambda state: self.tool_executor(state, db)))
        graph.add_node("evidence_aggregator", self._wrap("证据聚合", lambda state: self.evidence_aggregator(state)))
        graph.add_node("answer_composer", self._wrap("答案生成", lambda state: self.answer_composer(state)))
        graph.add_node("evidence_retry", self._wrap("证据重检索", lambda state: self.evidence_retry(state, db)))
        graph.add_node("citation_verifier", self._wrap("引用校验", lambda state: self.citation_verifier(state)))
        graph.set_entry_point("intent_router")
        graph.add_edge("intent_router", "task_decomposer")
        graph.add_edge("task_decomposer", "retrieval_planner")
        graph.add_edge("retrieval_planner", "tool_selector")
        graph.add_edge("tool_selector", "tool_executor")
        graph.add_edge("tool_executor", "evidence_aggregator")
        graph.add_edge("evidence_aggregator", "answer_composer")
        graph.add_edge("answer_composer", "citation_verifier")
        graph.add_conditional_edges(
            "citation_verifier",
            self._route_after_verification,
            {"retry": "evidence_retry", "end": END},
        )
        graph.add_edge("evidence_retry", "tool_executor")
        return graph.compile(checkpointer=checkpointer)

    def _wrap(self, node_name: str, func: Callable[[AgentState], AgentState]) -> Callable[[AgentState], AgentState]:
        def runner(state: AgentState) -> AgentState:
            started = time.perf_counter()
            try:
                new_state = func(state)
                success = True
            except Exception as exc:
                new_state = state.copy()
                new_state["next_action"] = "clarify"
                new_state["final_answer"] = f"工作流在“{node_name}”阶段发生降级：{exc}"
                if node_name == "证据重检索":
                    new_state["evidence_retry_debug"] = {
                        "triggered": False,
                        "error": str(exc),
                    }
                success = False
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            trace_steps = list(new_state.get("trace_steps", []))
            trace_steps.append(
                {
                    "node_name": node_name,
                    "input_summary": self._summarize_input(node_name, state),
                    "output_summary": self._summarize_output(node_name, new_state),
                    "latency_ms": latency_ms,
                    "success": success,
                }
            )
            new_state["trace_steps"] = trace_steps
            return new_state

        return runner

    def intent_router(self, state: AgentState) -> AgentState:
        route_decision = self.llm_client.route_task(
            query=state["query"],
            task_mode_hint=str(state.get("task_mode", "auto")),
            retrieval_context=dict(state.get("retrieval_context", {})),
        )
        state["route_decision"] = route_decision
        state["task_mode"] = str(route_decision["task_mode"])
        return state

    def task_decomposer(self, state: AgentState) -> AgentState:
        sub_questions, decomposition_debug = self.llm_client.decompose_question(
            query=state["query"],
            task_mode=str(state.get("task_mode", "procurement_fit_review")),
            retrieval_context=dict(state.get("retrieval_context", {})),
        )
        state["sub_questions"] = sub_questions
        state["decomposition_debug"] = decomposition_debug
        state["execution_budget"] = build_execution_budget(
            top_k=int(state.get("top_k", 5) or 5),
            sub_question_count=len(sub_questions),
        )
        state["budget_usage"] = {
            "retrieval_rounds": 0,
            "tool_calls": 0,
        }
        return state

    def retrieval_planner(self, state: AgentState) -> AgentState:
        retrieval_context = dict(state.get("retrieval_context", {}))
        sub_questions = list(state.get("sub_questions", []))
        retrieval_context["sub_questions"] = sub_questions
        plan = self.llm_client.build_retrieval_plan(
            state["query"],
            str(state.get("task_mode", "procurement_fit_review")),
            state["top_k"],
            retrieval_context,
        )
        sub_queries = [
            str(item.get("question", "")).strip()
            for item in sub_questions
            if isinstance(item, dict) and str(item.get("question", "")).strip()
        ]
        existing_variants = [str(item) for item in plan.get("query_variants", []) if str(item).strip()]
        plan["query_variants"] = list(dict.fromkeys([*sub_queries, *existing_variants]))[:8]
        plan["sub_questions"] = sub_questions
        if sub_queries:
            plan["ranking_query"] = sub_queries[0][:240]
        state["retrieval_plan"] = plan
        return state

    def tool_selector(self, state: AgentState) -> AgentState:
        task_mode = str(state.get("task_mode", "procurement_fit_review"))
        requested_tools = [tool_name for tool_name in list(state.get("requested_tools", [])) if tool_name]
        if requested_tools:
            tool_sequence = requested_tools
        else:
            routed_tools = list(dict(state.get("route_decision", {})).get("tool_sequence", []))
            tool_sequence = routed_tools or list(TASK_TOOL_DEFAULTS.get(task_mode, ["search_knowledge"]))
        state["tool_sequence"] = tool_sequence
        state["tool_catalog"] = get_tool_catalog()
        return state

    def tool_executor(self, state: AgentState, db: Session) -> AgentState:
        tool_calls = list(state.get("tool_calls", []))
        resolved_tool_sequence: list[dict[str, object]] = []
        for tool_name in list(state.get("tool_sequence", [])):
            if not tool_name:
                continue
            invocation = resolve_tool_invocation(
                tool_name=tool_name,
                task_mode=str(state.get("task_mode", "procurement_fit_review")),
                retrieval_plan=dict(state.get("retrieval_plan", {})),
            )
            if invocation is None:
                resolved_tool_sequence.append(
                    {
                        "requested_name": tool_name,
                        "canonical_name": "",
                        "status": "error",
                    }
                )
                tool_calls.append(
                    build_tool_call(
                        tool_name=tool_name,
                        purpose="未注册工具",
                        status="error",
                        input_summary=f"task_mode={state.get('task_mode', '')}",
                        output_summary="未找到对应工具定义。",
                    ).model_dump(mode="json")
                )
                continue

            call_input_args = self._build_call_input_args(invocation.canonical_name, invocation.input_args, state)
            resolved_tool_sequence.append(
                {
                    "requested_name": invocation.requested_name,
                    "canonical_name": invocation.canonical_name,
                    "domain": invocation.domain,
                    "tool_type": invocation.spec.tool_type,
                    "status": "ready",
                }
            )
            tool = self.tool_registry.get(invocation.canonical_name)
            if tool is None:
                tool_calls.append(
                    build_tool_call(
                        tool_name=tool_name,
                        canonical_tool_name=invocation.canonical_name,
                        tool_type=invocation.spec.tool_type,
                        domain=invocation.domain,
                        purpose="未注册工具",
                        status="error",
                        input_summary=f"task_mode={state.get('task_mode', '')}",
                        output_summary="未找到对应工具实现。",
                        input_args=call_input_args,
                    ).model_dump(mode="json")
                )
                continue

            if invocation.spec.side_effects != "none" or invocation.spec.requires_human_approval:
                resolved_tool_sequence[-1]["status"] = "approval_required"
                tool_calls.append(
                    build_tool_call(
                        tool_name=tool_name,
                        canonical_tool_name=invocation.canonical_name,
                        tool_type=invocation.spec.tool_type,
                        domain=invocation.domain,
                        purpose=invocation.spec.purpose,
                        status="approval_required",
                        input_summary=self._summarize_tool_input(invocation.canonical_name, state),
                        output_summary="有副作用的工具禁止自动执行，需经人工审批并提供幂等键。",
                        input_args={**call_input_args, "idempotency_key": state.get("trace_id", "")},
                        output={"executed": False, "reason": "human_approval_required"},
                    ).model_dump(mode="json")
                )
                state["next_action"] = "clarify"
                continue

            execution = tool.execute(
                invocation=invocation,
                state=state,
                db=db,
                retrieval_service=self.retrieval_service,
            )
            state.update(execution.state_updates)
            retry_round = int(state.get("evidence_retry_round", 0) or 0)
            tool_calls.append(
                build_tool_call(
                    tool_name=invocation.requested_name
                    if retry_round <= 0
                    else f"{invocation.requested_name}#retry{retry_round}",
                    canonical_tool_name=invocation.canonical_name,
                    tool_type=invocation.spec.tool_type,
                    domain=invocation.domain,
                    purpose=invocation.spec.purpose,
                    status="success",
                    input_summary=self._summarize_tool_input(invocation.canonical_name, state),
                    output_summary=execution.output_summary,
                    input_args=call_input_args,
                    output=execution.output,
                ).model_dump(mode="json")
            )
        state["tool_calls"] = tool_calls
        state["resolved_tool_sequence"] = resolved_tool_sequence
        budget_usage = dict(state.get("budget_usage", {}))
        budget_usage["tool_calls"] = len(tool_calls)
        budget_usage["retrieval_rounds"] = int(state.get("evidence_retry_round", 0) or 0) + 1
        state["budget_usage"] = budget_usage
        return state

    def evidence_aggregator(self, state: AgentState) -> AgentState:
        chunks = [RetrievedChunk(**item) for item in state.get("retrieved_chunks", [])]
        ledger, summary = build_evidence_ledger(
            sub_questions=list(state.get("sub_questions", [])),
            chunks=chunks,
        )
        state["evidence_ledger"] = ledger
        state["evidence_ledger_summary"] = summary
        return state

    def answer_composer(self, state: AgentState) -> AgentState:
        citations = [Citation.model_validate(item) for item in state.get("citations", [])]
        retrieved_chunks = [RetrievedChunk(**item) for item in state.get("retrieved_chunks", [])]
        answer, confidence, next_action, generation_debug = self.llm_client.compose_answer(
            query=state["query"],
            task_mode=state.get("task_mode", "procurement_fit_review"),
            citations=citations,
            retrieved_chunks=retrieved_chunks,
            comparison_view=state.get("comparison_view"),
            history=state["history"],
            evidence_ledger=list(state.get("evidence_ledger", [])),
        )
        state["draft_answer"] = answer
        state["confidence"] = confidence
        state["next_action"] = next_action
        state["generation_debug"] = generation_debug
        return state

    def evidence_retry(self, state: AgentState, db: Session) -> AgentState:
        state = dict(state)
        retry_reason = str(dict(state.get("workflow_transition", {})).get("reason", "insufficient_evidence"))
        verification_debug = dict(state.get("verification_debug", {}))
        verified_confidence = float(state.get("confidence", 0.0) or 0.0)
        verified_action = str(state.get("next_action", "clarify"))
        citations = list(state.get("citations", []))
        previous_plan = dict(state.get("retrieval_plan", {}))
        retry_plan = self._build_retry_plan(state, retry_reason=retry_reason, previous_plan=previous_plan)
        previous_debug = dict(state.get("retrieval_debug", {}))
        previous_citation_count = len(citations)
        previous_tool_calls = list(state.get("tool_calls", []))
        previous_tool_count = len(previous_tool_calls)

        state["evidence_retry_round"] = int(state.get("evidence_retry_round", 0) or 0) + 1
        state["retrieval_plan"] = retry_plan
        state["resolved_tool_sequence"] = []
        state.pop("retrieved_chunks", None)
        state.pop("citations", None)
        state.pop("compressed_context", None)
        state.pop("retrieval_debug", None)
        state.pop("comparison_view", None)
        state.pop("draft_answer", None)
        state.pop("final_answer", None)
        state["workflow_route"] = "retrying"
        state["evidence_retry_debug"] = {
            "triggered": True,
            "reason": retry_reason,
            "previous_verification": verification_debug,
            "previous_confidence": verified_confidence,
            "previous_action": verified_action,
            "previous_citation_count": previous_citation_count,
            "previous_tool_count": previous_tool_count,
            "previous_retrieval": previous_debug,
            "retry_plan": retry_plan,
            "retry_round": state["evidence_retry_round"],
            "retry_status": "scheduled",
        }
        return state

    def citation_verifier(self, state: AgentState) -> AgentState:
        answer = str(state.get("draft_answer", ""))
        citation_records = list(state.get("citations", []))
        citations = [Citation.model_validate(item) for item in citation_records]
        verified_confidence, verified_action, verification_debug = self.llm_client.verify_citations(answer, citations)
        state["confidence"] = round(min(state.get("confidence", 0.0), verified_confidence), 2)
        state["verification_debug"] = verification_debug
        retry_reason = self._evidence_retry_reason(
            citations,
            verification_debug,
            verified_action,
            dict(state.get("evidence_ledger_summary", {})),
        )
        retry_round = int(state.get("evidence_retry_round", 0) or 0)
        budget = dict(state.get("execution_budget", {}))
        max_retrieval_rounds = max(int(budget.get("max_retrieval_rounds", 2) or 2), 1)
        retry_limit = max(max_retrieval_rounds - 1, 0)
        max_tool_calls = max(int(budget.get("max_tool_calls", 4) or 4), 1)
        tool_call_count = len(list(state.get("tool_calls", [])))
        can_retry = retry_round < retry_limit and tool_call_count < max_tool_calls
        if retry_reason and can_retry:
            state["workflow_route"] = "retry"
            state["workflow_transition"] = {
                "from": "citation_verifier",
                "to": "evidence_retry",
                "reason": retry_reason,
                "retry_round": retry_round + 1,
                "retry_limit": retry_limit,
                "budget_remaining": {
                    "retrieval_rounds": max(retry_limit - retry_round, 0),
                    "tool_calls": max(max_tool_calls - tool_call_count, 0),
                },
            }
            state["pre_retry_verification_debug"] = verification_debug
            return state

        state["workflow_route"] = "end"
        state["workflow_transition"] = {
            "from": "citation_verifier",
            "to": "end",
            "reason": "verified" if not retry_reason else "execution_budget_exhausted",
            "retry_round": retry_round,
            "retry_limit": retry_limit,
            **({"budget_usage": dict(state.get("budget_usage", {}))} if retry_reason else {}),
        }
        if verified_action != "answer":
            state["next_action"] = verified_action
            if verification_debug.get("has_conflict"):
                answer = f"{answer}\n\n说明：当前引用到的多份资料存在潜在冲突，建议进一步确认适用的制度版本或部门范围。"
        state["final_answer"] = answer
        evidence_retry_debug = state.get("evidence_retry_debug")
        if not evidence_retry_debug and dict(state.get("retrieval_plan", {})).get("retry_round"):
            evidence_retry_debug = {
                "triggered": True,
                "reason": dict(state.get("retrieval_plan", {})).get("retry_reason", "unknown"),
                "retry_plan": state.get("retrieval_plan", {}),
                "retry_citation_count": len(citations),
            }
        elif evidence_retry_debug:
            evidence_retry_debug = {
                **dict(evidence_retry_debug),
                "retry_status": "completed",
                "retry_citation_count": len(citations),
                "final_verification": verification_debug,
            }
            state["evidence_retry_debug"] = evidence_retry_debug
        state["debug_summary"] = {
            "task_mode": state.get("task_mode", "procurement_fit_review"),
            "intent": state.get("task_mode", "procurement_fit_review"),
            "route": state.get("route_decision", {}),
            "decomposition": state.get("decomposition_debug", {}),
            "sub_questions": list(state.get("sub_questions", [])),
            "execution_budget": state.get("execution_budget", {}),
            "budget_usage": state.get("budget_usage", {}),
            "model_runtime": self.llm_client.runtime_info(),
            "generation": state.get("generation_debug", {}),
            "tool_sequence": list(state.get("tool_sequence", [])),
            "resolved_tool_sequence": list(state.get("resolved_tool_sequence", [])),
            "tool_catalog": list(state.get("tool_catalog", [])),
            "tool_calls": list(state.get("tool_calls", [])),
            "retrieval_plan": state.get("retrieval_plan", {}),
            "retrieval": state.get("retrieval_debug", {}),
            "comparison_view": state.get("comparison_view", {}),
            "evidence_ledger": list(state.get("evidence_ledger", [])),
            "evidence_ledger_summary": state.get("evidence_ledger_summary", {}),
            "verification": verification_debug,
            "evidence_retry": evidence_retry_debug or {"triggered": False},
            "workflow_transition": state.get("workflow_transition", {}),
        }
        return state

    @staticmethod
    def _route_after_verification(state: AgentState) -> str:
        return "retry" if state.get("workflow_route") == "retry" else "end"

    @staticmethod
    def _summarize_input(node_name: str, state: AgentState) -> str:
        if node_name == "工具执行":
            plan = state.get("retrieval_plan", {})
            return f"task_mode={state.get('task_mode')} top_k={plan.get('top_k')} role={state.get('user_role')}"
        return f"task_mode={state.get('task_mode')} query={state['query'][:80]}"

    @staticmethod
    def _summarize_output(node_name: str, state: AgentState) -> str:
        if node_name == "意图路由":
            return json.dumps(state.get("route_decision", {}), ensure_ascii=False)
        if node_name == "检索规划":
            return json.dumps(
                {
                    "planner_source": dict(state.get("retrieval_plan", {})).get("planner_source"),
                    "query_variant_count": len(dict(state.get("retrieval_plan", {})).get("query_variants", [])),
                    "document_hints": dict(state.get("retrieval_plan", {})).get("document_hints", []),
                },
                ensure_ascii=False,
            )
        if node_name == "工具选择":
            return json.dumps(
                {
                    "task_mode": state.get("task_mode"),
                    "tool_sequence": list(state.get("tool_sequence", [])),
                    "resolved_tool_catalog_size": len(list(state.get("tool_catalog", []))),
                },
                ensure_ascii=False,
            )
        if node_name == "工具执行":
            retrieval_debug = state.get("retrieval_debug", {})
            return json.dumps(
                {
                    "tool_count": len(state.get("tool_calls", [])),
                    "citation_count": len(state.get("citations", [])),
                    "resolved_tool_sequence": list(state.get("resolved_tool_sequence", [])),
                    "retrieval": retrieval_debug,
                },
                ensure_ascii=False,
            )
        if node_name == "答案生成":
            return f"next_action={state.get('next_action', '')} confidence={state.get('confidence', 0.0)}"
        if node_name == "证据重检索":
            return json.dumps(state.get("evidence_retry_debug", {"triggered": False}), ensure_ascii=False)
        return json.dumps(state.get("verification_debug", {}), ensure_ascii=False)

    @staticmethod
    def _summarize_tool_input(tool_name: str, state: AgentState) -> str:
        if tool_name == "search_knowledge":
            plan = state.get("retrieval_plan", {})
            return f"query={state.get('query', '')[:80]} top_k={plan.get('top_k')}"
        if tool_name == "compare_evidence":
            return f"documents={len(list(state.get('retrieved_chunks', []))[:3])}"
        return state.get("query", "")[:80]

    @staticmethod
    def _build_call_input_args(
        tool_name: str,
        input_args: dict[str, object],
        state: AgentState,
    ) -> dict[str, object]:
        args = dict(input_args)
        if tool_name == "search_knowledge":
            args["query"] = state.get("query", "")
        if tool_name == "compare_evidence":
            retrieved = list(state.get("retrieved_chunks", []))
            args["document_ids"] = list(dict.fromkeys(str(chunk["document_id"]) for chunk in retrieved[:3]))
        return args

    @staticmethod
    def _evidence_retry_reason(
        citations: list[object],
        verification_debug: dict[str, object],
        verified_action: str,
        evidence_ledger_summary: dict[str, object],
    ) -> str:
        if not citations:
            return "no_citations"
        if evidence_ledger_summary and not bool(evidence_ledger_summary.get("complete", False)):
            return "sub_question_evidence_gap"
        if verification_debug.get("has_conflict"):
            return "conflicting_evidence"
        if verification_debug.get("invalid_citation_ids"):
            return "invalid_citation_reference"
        if (
            verification_debug.get("verification_mode") == "claim_level"
            and float(verification_debug.get("claim_support_rate", 0.0) or 0.0) < 0.8
        ):
            return "unsupported_claim"
        coverage_ratio = float(verification_debug.get("coverage_ratio", 0.0) or 0.0)
        if coverage_ratio < 0.18 or verified_action != "answer":
            return "low_citation_coverage"
        return ""

    @staticmethod
    def _build_retry_plan(
        state: AgentState,
        *,
        retry_reason: str,
        previous_plan: dict[str, object],
    ) -> dict[str, object]:
        retry_plan = dict(previous_plan)
        top_k = int(retry_plan.get("top_k") or state.get("top_k", 5) or 5)
        rerank_k = int(retry_plan.get("rerank_k") or max(top_k * 3, 10))
        budget = dict(state.get("execution_budget", {}))
        max_top_k = max(int(budget.get("max_top_k", 10) or 10), top_k)
        retry_plan["top_k"] = min(max(top_k + 2, top_k * 2), max_top_k)
        retry_plan["rerank_k"] = min(max(rerank_k + 6, retry_plan["top_k"] * 3), 30)
        retry_plan["retry_reason"] = retry_reason
        retry_plan["retry_round"] = int(state.get("evidence_retry_round", 0) or 0) + 1

        query = str(state.get("query", ""))
        query_variants = [str(item) for item in retry_plan.get("query_variants", []) if str(item).strip()]
        missing_sub_questions = [
            str(item.get("question", "")).strip()
            for item in list(state.get("evidence_ledger", []))
            if isinstance(item, dict) and item.get("status") == "missing" and str(item.get("question", "")).strip()
        ]
        fallback_variants = [
            *missing_sub_questions,
            query,
            f"{query} 必备材料 制度依据 风险 升级条件",
            f"{query} 引用依据 审查清单 红线 条款",
        ]
        retry_plan["query_variants"] = list(dict.fromkeys([*query_variants, *fallback_variants]))[:8]

        document_hints = [str(item) for item in retry_plan.get("document_hints", []) if str(item).strip()]
        task_mode = str(state.get("task_mode", "procurement_fit_review"))
        if task_mode == "legal_contract_review":
            document_hints.extend(["法务核心", "合同审查红线", "标准主服务协议", "供应商回传红线"])
        else:
            document_hints.extend(["采购核心", "供应商准入", "采购审批矩阵", "安全评审", "常见问答"])
        retry_plan["document_hints"] = list(dict.fromkeys(document_hints))[:10]
        return retry_plan
