from __future__ import annotations

import json
import time
from typing import Callable

from langgraph.graph import END, StateGraph
from sqlalchemy.orm import Session

from app.schemas.common import Citation
from app.services.agent.evidence import build_execution_budget, build_investigation_ledger
from app.services.agent.llm import LLMClient
from app.services.agent.tools import build_tool_call, build_tool_registry, get_tool_catalog, resolve_tool_invocation
from app.services.agent.types import AgentState
from app.services.retrieval.service import RetrievedChunk, RetrievalService


class KnowledgeGraphBuilder:
    """Build a bounded plan-act-observe agent over read-only enterprise tools."""

    def __init__(self, *, llm_client: LLMClient, retrieval_service: RetrievalService) -> None:
        self.llm_client = llm_client
        self.retrieval_service = retrieval_service
        self.tool_registry = build_tool_registry()

    def build(self, db: Session, *, checkpointer=None):
        graph = StateGraph(AgentState)
        graph.add_node("goal_analyzer", self._wrap("目标识别", self.goal_analyzer))
        graph.add_node("investigation_planner", self._wrap("调查规划", self.investigation_planner))
        graph.add_node("action_selector", self._wrap("行动选择", self.action_selector))
        graph.add_node("tool_executor", self._wrap("工具执行", lambda state: self.tool_executor(state, db)))
        graph.add_node("observation_evaluator", self._wrap("观察评估", self.observation_evaluator))
        graph.add_node("plan_reviser", self._wrap("计划修订", self.plan_reviser))
        graph.add_node("answer_composer", self._wrap("结论生成", self.answer_composer))
        graph.add_node("citation_verifier", self._wrap("证据校验", self.citation_verifier))
        graph.set_entry_point("goal_analyzer")
        graph.add_conditional_edges(
            "goal_analyzer",
            self._route_after_node,
            {"continue": "investigation_planner", "end": END},
        )
        graph.add_conditional_edges(
            "investigation_planner",
            self._route_after_node,
            {"continue": "action_selector", "end": END},
        )
        graph.add_conditional_edges(
            "action_selector",
            self._route_after_action,
            {"continue": "tool_executor", "answer": "answer_composer", "end": END},
        )
        graph.add_conditional_edges(
            "tool_executor",
            self._route_after_node,
            {"continue": "observation_evaluator", "end": END},
        )
        graph.add_conditional_edges(
            "observation_evaluator",
            self._route_after_observation,
            {
                "act": "action_selector",
                "revise": "plan_reviser",
                "answer": "answer_composer",
                "end": END,
            },
        )
        graph.add_conditional_edges(
            "plan_reviser",
            self._route_after_node,
            {"continue": "action_selector", "end": END},
        )
        graph.add_conditional_edges(
            "answer_composer",
            self._route_after_node,
            {"continue": "citation_verifier", "end": END},
        )
        graph.add_conditional_edges(
            "citation_verifier",
            self._route_after_verification,
            {"revise": "plan_reviser", "end": END},
        )
        return graph.compile(checkpointer=checkpointer)

    def _wrap(self, node_name: str, func: Callable[[AgentState], AgentState]) -> Callable[[AgentState], AgentState]:
        def runner(state: AgentState) -> AgentState:
            started = time.perf_counter()
            try:
                new_state = func(dict(state))
                success = True
            except Exception as exc:
                new_state = dict(state)
                new_state["next_action"] = "clarify"
                new_state["draft_answer"] = f"Agent 在“{node_name}”阶段安全停止：{exc}"
                new_state["final_answer"] = new_state["draft_answer"]
                new_state["agent_route"] = "end"
                new_state["run_outcome"] = {
                    "status": "failed_safe",
                    "reason": type(exc).__name__,
                    "node": node_name,
                }
                new_state["model_runtime"] = self.llm_client.runtime_info()
                new_state["debug_summary"] = self._build_debug_summary(new_state)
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

    def goal_analyzer(self, state: AgentState) -> AgentState:
        route_decision = self.llm_client.route_task(
            query=state["query"],
            task_mode_hint=str(state.get("task_mode", "auto")),
            retrieval_context=dict(state.get("retrieval_context", {})),
        )
        state["route_decision"] = route_decision
        state["task_mode"] = str(route_decision["task_mode"])
        state["tool_catalog"] = get_tool_catalog(state["task_mode"])
        return state

    def investigation_planner(self, state: AgentState) -> AgentState:
        goal, plan, planning_debug = self.llm_client.create_investigation_plan(
            query=state["query"],
            task_mode=str(state.get("task_mode", "procurement_fit_review")),
            retrieval_context=dict(state.get("retrieval_context", {})),
            tool_catalog=list(state.get("tool_catalog", [])),
        )
        state["goal"] = goal
        state["investigation_plan"] = plan
        state["planning_debug"] = planning_debug
        state["execution_budget"] = build_execution_budget(
            top_k=int(state.get("top_k", 5) or 5),
            investigation_count=len(plan),
        )
        state["budget_usage"] = {
            "iterations": 0,
            "tool_calls": 0,
            "retrieval_rounds": 0,
            "plan_revisions": 0,
        }
        state["observations"] = []
        state["agent_route"] = "act"
        return state

    def action_selector(self, state: AgentState) -> AgentState:
        budget = dict(state.get("execution_budget", {}))
        usage = dict(state.get("budget_usage", {}))
        retrieval_exhausted = int(usage.get("retrieval_rounds", 0) or 0) >= int(
            budget.get("max_retrieval_rounds", 1) or 1
        )
        if retrieval_exhausted:
            plan = [dict(item) for item in list(state.get("investigation_plan", []))]
            for item in plan:
                if (
                    str(item.get("status", "pending")) in {"pending", "missing"}
                    and str(item.get("recommended_tool", "")) == "search_knowledge"
                ):
                    item["status"] = "blocked"
                    item["block_reason"] = "retrieval_budget_exhausted"
            state["investigation_plan"] = plan
            state["tool_catalog"] = [
                item for item in list(state.get("tool_catalog", [])) if item.get("name") != "search_knowledge"
            ]
            self._refresh_investigation_ledger(state)

        document_count = len(
            {
                str(item.get("document_id", ""))
                for item in list(state.get("retrieved_chunks", []))
                if isinstance(item, dict) and item.get("document_id")
            }
        )
        action, selection_debug = self.llm_client.select_investigation_action(
            goal=str(state.get("goal", state["query"])),
            task_mode=str(state.get("task_mode", "procurement_fit_review")),
            investigation_plan=list(state.get("investigation_plan", [])),
            observations=list(state.get("observations", [])),
            tool_catalog=list(state.get("tool_catalog", [])),
            retrieved_document_count=document_count,
        )
        state["selected_action"] = action
        state["action_selection_debug"] = selection_debug
        if not action:
            state["agent_route"] = "answer"
            state["run_outcome"] = {
                "status": "ready_to_answer",
                "reason": "no_actionable_investigation",
                "unresolved_count": int(dict(state.get("evidence_ledger_summary", {})).get("missing_count", 0) or 0),
            }
            return state

        tool_name = str(action.get("tool_name", ""))
        if tool_name == "search_knowledge":
            action_query = str(action.get("query") or state["query"])
            task_mode = str(state.get("task_mode", "procurement_fit_review"))
            retrieval_context = dict(state.get("retrieval_context", {}))
            action_plan = self.llm_client.build_retrieval_plan(
                action_query,
                task_mode,
                int(state.get("top_k", 5) or 5),
                use_model=False,
            )
            context_plan = self.llm_client.build_retrieval_plan(
                str(state["query"]),
                task_mode,
                int(state.get("top_k", 5) or 5),
                retrieval_context=retrieval_context,
                use_model=False,
            )
            plan = {
                **context_plan,
                "query_variants": list(
                    dict.fromkeys(
                        [
                            *list(action_plan.get("query_variants", [])),
                            action_query,
                            str(state["query"]),
                            *list(context_plan.get("query_variants", [])),
                        ]
                    )
                )[:8],
                "document_hints": list(
                    dict.fromkeys(
                        [
                            *list(action_plan.get("document_hints", [])),
                            *list(context_plan.get("document_hints", [])),
                        ]
                    )
                )[:12],
                "specific_document_hints": list(
                    dict.fromkeys(
                        [
                            *list(action_plan.get("specific_document_hints", [])),
                            *list(context_plan.get("specific_document_hints", [])),
                        ]
                    )
                )[:8],
                "source_type_hints": list(
                    dict.fromkeys(
                        [
                            *list(action_plan.get("source_type_hints", [])),
                            *list(context_plan.get("source_type_hints", [])),
                        ]
                    )
                )[:8],
                "domain_labels": list(
                    dict.fromkeys(
                        [
                            *list(action_plan.get("domain_labels", [])),
                            *list(context_plan.get("domain_labels", [])),
                        ]
                    )
                )[:8],
                "ranking_query": action_query,
                "retrieval_context": retrieval_context,
                "planner_source": "investigation_context_merge",
            }
            plan["top_k"] = min(
                int(plan.get("top_k", state.get("top_k", 5)) or 5),
                int(budget.get("max_top_k", 16) or 16),
            )
            search_investigation_count = sum(
                str(item.get("recommended_tool", "")) == "search_knowledge"
                for item in list(state.get("investigation_plan", []))
            )
            plan["retrieval_strategy"] = "adaptive"
            plan["strategy_policy_reason"] = "evidence_aware_domain_router"
            plan["search_investigation_count"] = search_investigation_count
            active_item = next(
                (
                    item
                    for item in list(state.get("investigation_plan", []))
                    if str(item.get("id", "")) == str(action.get("investigation_id", ""))
                ),
                {},
            )
            evidence_hints = [str(item) for item in active_item.get("evidence_hints", []) if str(item).strip()]
            plan["document_hints"] = list(dict.fromkeys([*evidence_hints, *list(plan.get("document_hints", []))]))[:12]
            plan["specific_document_hints"] = list(
                dict.fromkeys([*evidence_hints, *list(plan.get("specific_document_hints", []))])
            )[:8]
            plan["retry_round"] = int(active_item.get("attempt_count", 0) or 0)
            state["retrieval_plan"] = plan
        return state

    def tool_executor(self, state: AgentState, db: Session) -> AgentState:
        action = dict(state.get("selected_action", {}))
        tool_name = str(action.get("tool_name", ""))
        usage = dict(state.get("budget_usage", {}))
        iteration = int(usage.get("iterations", 0) or 0) + 1
        if not tool_name:
            state["last_tool_execution"] = {
                "status": "error",
                "tool_name": "",
                "output_summary": "没有可执行的调查行动。",
                "output": {},
            }
            return state

        budget = dict(state.get("execution_budget", {}))
        if tool_name == "search_knowledge" and int(usage.get("retrieval_rounds", 0) or 0) >= int(
            budget.get("max_retrieval_rounds", 1) or 1
        ):
            state["last_tool_execution"] = {
                "status": "error",
                "tool_name": tool_name,
                "output_summary": "知识检索预算已耗尽，拒绝继续调用。",
                "output": {"reason": "retrieval_budget_exhausted"},
            }
            return self._record_tool_call(
                state,
                build_tool_call(
                    tool_name=tool_name,
                    canonical_tool_name=tool_name,
                    tool_type="retrieval",
                    domain=("legal" if state.get("task_mode") == "legal_contract_review" else "procurement"),
                    purpose="拒绝超预算检索",
                    status="error",
                    input_summary=str(action.get("query", ""))[:120],
                    output_summary=state["last_tool_execution"]["output_summary"],
                    output={"reason": "retrieval_budget_exhausted"},
                ).model_dump(mode="json"),
                iteration=iteration,
                retrieval=False,
            )

        invocation = resolve_tool_invocation(
            tool_name=tool_name,
            task_mode=str(state.get("task_mode", "procurement_fit_review")),
            retrieval_plan=dict(state.get("retrieval_plan", {})),
        )
        if invocation is None:
            state["last_tool_execution"] = {
                "status": "error",
                "tool_name": tool_name,
                "output_summary": "调查计划选择了未注册或不属于当前领域的工具。",
                "output": {},
            }
            return self._record_tool_call(
                state,
                build_tool_call(
                    tool_name=tool_name,
                    purpose="拒绝未注册工具",
                    status="error",
                    input_summary=str(action.get("query", ""))[:120],
                    output_summary=state["last_tool_execution"]["output_summary"],
                ).model_dump(mode="json"),
                iteration=iteration,
                retrieval=False,
            )

        input_args = self._build_call_input_args(invocation.canonical_name, invocation.input_args, state)
        if invocation.spec.side_effects != "none" or invocation.spec.requires_human_approval:
            state["last_tool_execution"] = {
                "status": "approval_required",
                "tool_name": tool_name,
                "output_summary": "有副作用的工具禁止自动执行。",
                "output": {"executed": False, "reason": "human_approval_required"},
            }
            return self._record_tool_call(
                state,
                build_tool_call(
                    tool_name=tool_name,
                    canonical_tool_name=invocation.canonical_name,
                    tool_type=invocation.spec.tool_type,
                    domain=invocation.domain,
                    purpose=invocation.spec.purpose,
                    status="approval_required",
                    input_summary=str(action.get("query", ""))[:120],
                    output_summary="有副作用的工具禁止自动执行，需经人工审批。",
                    input_args={**input_args, "idempotency_key": state.get("trace_id", "")},
                    output={"executed": False, "reason": "human_approval_required"},
                ).model_dump(mode="json"),
                iteration=iteration,
                retrieval=False,
            )

        execution = self.tool_registry[invocation.canonical_name].execute(
            invocation=invocation,
            state=state,
            db=db,
            retrieval_service=self.retrieval_service,
        )
        state.update(execution.state_updates)
        state["last_tool_execution"] = {
            "status": "success",
            "tool_name": invocation.canonical_name,
            "output_summary": execution.output_summary,
            "output": execution.output,
        }
        tool_call = build_tool_call(
            tool_name=f"{invocation.canonical_name}#step{iteration}",
            canonical_tool_name=invocation.canonical_name,
            tool_type=invocation.spec.tool_type,
            domain=invocation.domain,
            purpose=invocation.spec.purpose,
            status="success",
            input_summary=self._summarize_tool_input(invocation.canonical_name, state),
            output_summary=execution.output_summary,
            input_args=input_args,
            output=execution.output,
        ).model_dump(mode="json")
        return self._record_tool_call(
            state,
            tool_call,
            iteration=iteration,
            retrieval=invocation.spec.tool_type == "retrieval",
        )

    def _record_tool_call(
        self,
        state: AgentState,
        tool_call: dict[str, object],
        *,
        iteration: int,
        retrieval: bool,
    ) -> AgentState:
        calls = list(state.get("tool_calls", []))
        calls.append(tool_call)
        state["tool_calls"] = calls
        usage = dict(state.get("budget_usage", {}))
        usage["iterations"] = iteration
        usage["tool_calls"] = len(calls)
        if retrieval:
            usage["retrieval_rounds"] = int(usage.get("retrieval_rounds", 0) or 0) + 1
        state["budget_usage"] = usage
        return state

    def observation_evaluator(self, state: AgentState) -> AgentState:
        action = dict(state.get("selected_action", {}))
        execution = dict(state.get("last_tool_execution", {}))
        investigation_id = str(action.get("investigation_id", ""))
        observations = list(state.get("observations", []))
        observation = {
            "id": f"obs-{len(observations) + 1}",
            "investigation_id": investigation_id,
            "tool_name": str(execution.get("tool_name", action.get("tool_name", ""))),
            "status": str(execution.get("status", "error")),
            "summary": str(execution.get("output_summary", "")),
            "output": dict(execution.get("output", {})),
            "iteration": int(dict(state.get("budget_usage", {})).get("iterations", 0) or 0),
        }
        observations.append(observation)
        state["observations"] = observations

        plan = [dict(item) for item in list(state.get("investigation_plan", []))]
        active = next((item for item in plan if str(item.get("id", "")) == investigation_id), None)
        if active is not None:
            active["attempt_count"] = int(active.get("attempt_count", 0) or 0) + 1
            chunks = [RetrievedChunk(**item) for item in state.get("retrieved_chunks", [])]
            item_ledger, _summary = build_investigation_ledger(
                investigation_plan=[active],
                chunks=chunks,
                observations=observations,
                retrieval_history=self._ledger_retrieval_history(state),
            )
            evidence_assessment = {
                **(item_ledger[0] if item_ledger else {}),
                "available_citation_count": len(list(state.get("citations", []))),
                "available_citation_titles": list(
                    dict.fromkeys(
                        str(item.get("document_title", ""))
                        for item in list(state.get("citations", []))
                        if isinstance(item, dict) and item.get("document_title")
                    )
                ),
            }
            evaluation, evaluation_debug = self.llm_client.evaluate_investigation_observation(
                investigation=active,
                action=action,
                execution=execution,
                evidence_assessment=evidence_assessment,
            )
            evaluation_debug = {
                **evaluation_debug,
                "evidence_contract": {
                    key: evidence_assessment.get(key)
                    for key in (
                        "support_score",
                        "required_evidence_coverage",
                        "required_evidence_matches",
                        "question_coverage",
                        "semantic_support_score",
                        "support_basis",
                        "citation_ids",
                    )
                },
            }
            if active.get("source") == "citation_verifier" and evaluation["status"] == "missing":
                evaluation = {
                    **evaluation,
                    "status": "blocked",
                    "rationale": f"{evaluation['rationale']} 已用完一次最终补证机会。",
                }
            active["status"] = str(evaluation["status"])
            observation["evaluation"] = evaluation
            observation["evaluation_debug"] = evaluation_debug
        state["investigation_plan"] = plan
        self._refresh_investigation_ledger(state)

        budget = dict(state.get("execution_budget", {}))
        usage = dict(state.get("budget_usage", {}))
        exhausted = int(usage.get("tool_calls", 0) or 0) >= int(budget.get("max_tool_calls", 1) or 1) or int(
            usage.get("iterations", 0) or 0
        ) >= int(budget.get("max_iterations", 1) or 1)
        pending = [
            item
            for item in plan
            if str(item.get("status", "pending")) == "pending" and int(item.get("attempt_count", 0) or 0) < 3
        ]
        missing = [
            item
            for item in plan
            if str(item.get("status", "pending")) == "missing" and int(item.get("attempt_count", 0) or 0) < 3
        ]
        revision_exhausted = int(usage.get("plan_revisions", 0) or 0) >= int(budget.get("max_plan_revisions", 1) or 1)
        if missing and not exhausted and not revision_exhausted:
            state["agent_route"] = "revise"
            state["revision_reason"] = "observation_evidence_gap"
        elif pending and not exhausted:
            state["agent_route"] = "act"
        else:
            state["agent_route"] = "answer"
            unresolved_count = len(pending) + len(missing)
            state["run_outcome"] = {
                "status": "ready_to_answer" if not unresolved_count else "budget_exhausted",
                "reason": "plan_resolved" if not unresolved_count else "execution_budget_exhausted",
                "unresolved_count": unresolved_count,
            }
        return state

    def plan_reviser(self, state: AgentState) -> AgentState:
        revised, revision_debug = self.llm_client.revise_investigation_plan(
            goal=str(state.get("goal", state["query"])),
            task_mode=str(state.get("task_mode", "procurement_fit_review")),
            investigation_plan=list(state.get("investigation_plan", [])),
            observations=list(state.get("observations", [])),
            tool_catalog=list(state.get("tool_catalog", [])),
            revision_reason=str(state.get("revision_reason", "new_observation")),
        )
        state["investigation_plan"] = revised
        history = list(dict(state.get("plan_revision_debug", {})).get("history", []))
        history.append(revision_debug)
        state["plan_revision_debug"] = {
            "count": len(history),
            "latest": revision_debug,
            "history": history,
        }
        usage = dict(state.get("budget_usage", {}))
        usage["plan_revisions"] = int(usage.get("plan_revisions", 0) or 0) + 1
        state["budget_usage"] = usage
        state["agent_route"] = "act"
        return state

    def answer_composer(self, state: AgentState) -> AgentState:
        citations = [Citation.model_validate(item) for item in state.get("citations", [])]
        retrieved_chunks = [RetrievedChunk(**item) for item in state.get("retrieved_chunks", [])]
        source_gap_reason = self._source_context_gap_reason(state)
        if source_gap_reason:
            answer = self._compose_source_gap_answer(
                state=state,
                citations=citations,
                reason=source_gap_reason,
            )
            state["draft_answer"] = answer
            state["confidence"] = 0.3
            state["next_action"] = "clarify"
            state["generation_debug"] = {
                "generation_source": "source_context_guardrail",
                "reason": source_gap_reason,
            }
            return state
        answer, confidence, next_action, generation_debug = self.llm_client.compose_answer(
            query=f"{state.get('goal', '')}\n原始任务：{state['query']}".strip(),
            task_mode=str(state.get("task_mode", "procurement_fit_review")),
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

    @staticmethod
    def _compose_source_gap_answer(
        *,
        state: AgentState,
        citations: list[Citation],
        reason: str,
    ) -> str:
        context = dict(state.get("retrieval_context", {}) or {})
        reference = "[1]" if citations else ""
        if reason == "missing_supplier_materials":
            missing = [
                str(item).strip()
                for item in [*context.get("missing_fields", []), *context.get("missing_materials", [])]
                if str(item).strip()
            ]
            missing_text = "、".join(dict.fromkeys(missing)) or "供应商主体、能力或合规材料"
            return (
                f"现有知识证据只能说明适用的准入与审查要求{reference}，"
                f"但供应商原始材料仍缺少：{missing_text}。"
                "在补齐并核验这些源事实前，不能给出准入结论；请补充材料后继续审查。"
            )
        return (
            f"现有知识证据只能说明合同审查标准{reference}，"
            "但当前没有可核验的待审合同条款、差异或原文。"
            "在提供实际条款前，不能判断该供应商合同是否触及红线；请补充合同原文或红线差异。"
        )

    def citation_verifier(self, state: AgentState) -> AgentState:
        answer = str(state.get("draft_answer", ""))
        citations = [Citation.model_validate(item) for item in state.get("citations", [])]
        verified_confidence, verified_action, verification_debug = self.llm_client.verify_citations(answer, citations)
        state["confidence"] = round(min(float(state.get("confidence", 0.0) or 0.0), verified_confidence), 2)
        state["verification_debug"] = verification_debug
        reason = self._verification_revision_reason(
            citations=citations,
            verification_debug=verification_debug,
            verified_action=verified_action,
            ledger_summary=dict(state.get("evidence_ledger_summary", {})),
        )
        source_gap_reason = self._source_context_gap_reason(state)
        if source_gap_reason:
            reason = source_gap_reason
            verified_action = "clarify"
            state["confidence"] = round(min(float(state.get("confidence", 0.0) or 0.0), 0.35), 2)
        budget = dict(state.get("execution_budget", {}))
        usage = dict(state.get("budget_usage", {}))
        can_revise = (
            not source_gap_reason
            and int(usage.get("tool_calls", 0) or 0) < int(budget.get("max_tool_calls", 1) or 1)
            and int(usage.get("plan_revisions", 0) or 0) < int(budget.get("max_plan_revisions", 1) or 1)
            and len(list(state.get("investigation_plan", []))) < int(budget.get("max_investigations", 6) or 6)
            and not any(
                str(item.get("source", "")) == "citation_verifier" for item in list(state.get("investigation_plan", []))
            )
        )
        if reason and can_revise:
            plan = [dict(item) for item in list(state.get("investigation_plan", []))]
            plan.append(
                {
                    "id": f"inv-{len(plan) + 1}",
                    "question": "补足最终结论中尚未获得可靠支持的主张",
                    "required_evidence": "能够直接支持结论的制度或条款引用",
                    "recommended_tool": "search_knowledge",
                    "query": f"{state['query']} {reason} 适用制度 直接证据",
                    "priority": 99,
                    "status": "pending",
                    "attempt_count": 0,
                    "source": "citation_verifier",
                }
            )
            state["investigation_plan"] = plan
            state["agent_route"] = "revise"
            state["revision_reason"] = reason
            return state

        state["agent_route"] = "end"
        # The verifier is the final action gate. Keeping a generator's stale
        # `refuse`/`clarify` label after the answer is fully grounded produces
        # contradictory state (`verified` run with a non-answer action).
        state["next_action"] = verified_action
        state["final_answer"] = answer
        existing_outcome = dict(state.get("run_outcome", {}))
        final_reason = "verified"
        if reason:
            final_reason = (
                "execution_budget_exhausted" if existing_outcome.get("status") == "budget_exhausted" else reason
            )
        state["run_outcome"] = {
            **existing_outcome,
            "status": "completed" if not reason else "completed_with_evidence_gap",
            "reason": final_reason,
            "verification_action": verified_action,
        }
        state["model_runtime"] = self.llm_client.runtime_info()
        state["debug_summary"] = self._build_debug_summary(state)
        return state

    def _refresh_investigation_ledger(self, state: AgentState) -> None:
        chunks = [RetrievedChunk(**item) for item in state.get("retrieved_chunks", [])]
        ledger, summary = build_investigation_ledger(
            investigation_plan=list(state.get("investigation_plan", [])),
            chunks=chunks,
            observations=list(state.get("observations", [])),
            retrieval_history=self._ledger_retrieval_history(state),
        )
        state["evidence_ledger"] = ledger
        state["evidence_ledger_summary"] = summary

    @staticmethod
    def _ledger_retrieval_history(state: AgentState) -> list[dict[str, object]] | None:
        history = state.get("retrieval_history")
        if history is None:
            return None
        return [dict(batch) for batch in history]

    @staticmethod
    def _verification_revision_reason(
        *,
        citations: list[Citation],
        verification_debug: dict[str, object],
        verified_action: str,
        ledger_summary: dict[str, object],
    ) -> str:
        if not citations:
            return "no_citations"
        if ledger_summary and int(ledger_summary.get("missing_count", 0) or 0) > 0:
            return "investigation_evidence_gap"
        if verification_debug.get("has_conflict"):
            return "conflicting_evidence"
        if verification_debug.get("invalid_citation_ids"):
            return "invalid_citation_reference"
        if (
            verification_debug.get("verification_mode") == "claim_level"
            and float(verification_debug.get("claim_support_rate", 0.0) or 0.0) < 0.8
        ):
            return "unsupported_claim"
        if float(verification_debug.get("coverage_ratio", 0.0) or 0.0) < 0.18 or verified_action != "answer":
            return "low_citation_coverage"
        return ""

    @staticmethod
    def _source_context_gap_reason(state: AgentState) -> str:
        context = dict(state.get("retrieval_context", {}) or {})
        task_mode = str(state.get("task_mode", "procurement_fit_review"))
        if task_mode == "procurement_fit_review":
            missing = [
                str(item).strip()
                for item in [*context.get("missing_fields", []), *context.get("missing_materials", [])]
                if str(item).strip()
            ]
            return "missing_supplier_materials" if missing else ""
        contract_facts = [
            str(item).strip()
            for key in ("clause_differences", "clause_descriptions", "contract_snippets")
            for item in context.get(key, [])
            if str(item).strip()
        ]
        return "missing_contract_evidence" if not contract_facts else ""

    @staticmethod
    def _route_after_observation(state: AgentState) -> str:
        if dict(state.get("run_outcome", {})).get("status") == "failed_safe":
            return "end"
        route = str(state.get("agent_route", "answer"))
        return route if route in {"act", "revise"} else "answer"

    @staticmethod
    def _route_after_verification(state: AgentState) -> str:
        return "revise" if state.get("agent_route") == "revise" else "end"

    @staticmethod
    def _route_after_node(state: AgentState) -> str:
        return "end" if dict(state.get("run_outcome", {})).get("status") == "failed_safe" else "continue"

    @staticmethod
    def _route_after_action(state: AgentState) -> str:
        if dict(state.get("run_outcome", {})).get("status") == "failed_safe":
            return "end"
        return "answer" if state.get("agent_route") == "answer" else "continue"

    @staticmethod
    def _build_call_input_args(
        tool_name: str,
        input_args: dict[str, object],
        state: AgentState,
    ) -> dict[str, object]:
        args = dict(input_args)
        action = dict(state.get("selected_action", {}))
        if tool_name == "search_knowledge":
            args["query"] = action.get("query", state.get("query", ""))
        if tool_name == "compare_evidence":
            retrieved = list(state.get("retrieved_chunks", []))
            args["document_ids"] = list(
                dict.fromkeys(str(chunk["document_id"]) for chunk in retrieved if chunk.get("document_id"))
            )[:5]
        args["investigation_id"] = action.get("investigation_id", "")
        return args

    @staticmethod
    def _summarize_tool_input(tool_name: str, state: AgentState) -> str:
        action = dict(state.get("selected_action", {}))
        if tool_name == "search_knowledge":
            plan = state.get("retrieval_plan", {})
            return f"investigation={action.get('investigation_id')} query={str(action.get('query', ''))[:80]} top_k={plan.get('top_k')}"
        if tool_name == "compare_evidence":
            return f"investigation={action.get('investigation_id')} documents={len(state.get('retrieved_chunks', []))}"
        return f"investigation={action.get('investigation_id')} context_inspection=true"

    @staticmethod
    def _build_debug_summary(state: AgentState) -> dict[str, object]:
        retrieval_history = list(state.get("retrieval_history", []))
        latest_retrieval = (
            dict(retrieval_history[-1].get("debug", {}))
            if retrieval_history and isinstance(retrieval_history[-1], dict)
            else {}
        )
        return {
            "task_mode": state.get("task_mode", "procurement_fit_review"),
            "intent": state.get("task_mode", "procurement_fit_review"),
            "route": state.get("route_decision", {}),
            "goal": state.get("goal", ""),
            "investigation_plan": list(state.get("investigation_plan", [])),
            "planning": state.get("planning_debug", {}),
            "observations": list(state.get("observations", [])),
            "plan_revision": state.get("plan_revision_debug", {"count": 0, "history": []}),
            "execution_budget": state.get("execution_budget", {}),
            "budget_usage": state.get("budget_usage", {}),
            "model_runtime": state.get("model_runtime", {}),
            "generation": state.get("generation_debug", {}),
            "tool_catalog": list(state.get("tool_catalog", [])),
            "tool_calls": list(state.get("tool_calls", [])),
            "retrieval_plan": state.get("retrieval_plan", {}),
            "retrieval": latest_retrieval,
            "retrieval_history": retrieval_history,
            "comparison_view": state.get("comparison_view", {}),
            "evidence_ledger": list(state.get("evidence_ledger", [])),
            "evidence_ledger_summary": state.get("evidence_ledger_summary", {}),
            "verification": state.get("verification_debug", {}),
            "run_outcome": state.get("run_outcome", {}),
        }

    @staticmethod
    def _summarize_input(node_name: str, state: AgentState) -> str:
        if node_name in {"行动选择", "工具执行", "观察评估"}:
            return json.dumps(
                {
                    "goal": state.get("goal", ""),
                    "active_investigation_id": dict(state.get("selected_action", {})).get("investigation_id", ""),
                    "selected_action": state.get("selected_action", {}),
                },
                ensure_ascii=False,
            )
        return f"task_mode={state.get('task_mode')} query={state.get('query', '')[:100]}"

    @staticmethod
    def _summarize_output(node_name: str, state: AgentState) -> str:
        if node_name == "目标识别":
            return json.dumps(state.get("route_decision", {}), ensure_ascii=False)
        if node_name == "调查规划":
            return json.dumps(
                {
                    "goal": state.get("goal", ""),
                    "planning": state.get("planning_debug", {}),
                    "investigation_count": len(state.get("investigation_plan", [])),
                },
                ensure_ascii=False,
            )
        if node_name == "行动选择":
            return json.dumps(
                {
                    "selected_action": state.get("selected_action", {}),
                    "selection": state.get("action_selection_debug", {}),
                },
                ensure_ascii=False,
            )
        if node_name == "工具执行":
            return json.dumps(state.get("last_tool_execution", {}), ensure_ascii=False)
        if node_name == "观察评估":
            return json.dumps(
                {
                    "route": state.get("agent_route", ""),
                    "ledger": state.get("evidence_ledger_summary", {}),
                },
                ensure_ascii=False,
            )
        if node_name == "计划修订":
            return json.dumps(dict(state.get("plan_revision_debug", {})).get("latest", {}), ensure_ascii=False)
        if node_name == "结论生成":
            return f"next_action={state.get('next_action', '')} confidence={state.get('confidence', 0.0)}"
        return json.dumps(
            {
                "route": state.get("agent_route", ""),
                "verification": state.get("verification_debug", {}),
                "outcome": state.get("run_outcome", {}),
            },
            ensure_ascii=False,
        )
