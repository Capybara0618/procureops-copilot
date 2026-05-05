from __future__ import annotations

import json
import time
from typing import Callable

from sqlalchemy.orm import Session

from app.services.agent.llm import LLMClient
from app.services.agent.tools import build_tool_call, build_tool_registry, get_tool_catalog, resolve_tool_invocation
from app.services.agent.types import AgentState
from app.services.retrieval.service import RetrievalService

try:
    from langgraph.graph import END, StateGraph
except ImportError:
    END = "__end__"

    class _CompiledGraph:
        def __init__(self, entry_point: str, nodes: dict[str, Callable[[AgentState], AgentState]], edges: dict[str, str]) -> None:
            self.entry_point = entry_point
            self.nodes = nodes
            self.edges = edges

        def invoke(self, state: AgentState) -> AgentState:
            current = self.entry_point
            while current != END:
                state = self.nodes[current](state)
                current = self.edges[current]
            return state

    class StateGraph:
        def __init__(self, _: object) -> None:
            self.nodes: dict[str, Callable[[AgentState], AgentState]] = {}
            self.edges: dict[str, str] = {}
            self.entry_point = ""

        def add_node(self, name: str, fn: Callable[[AgentState], AgentState]) -> None:
            self.nodes[name] = fn

        def add_edge(self, start: str, end: str) -> None:
            self.edges[start] = end

        def set_entry_point(self, name: str) -> None:
            self.entry_point = name

        def compile(self) -> _CompiledGraph:
            return _CompiledGraph(self.entry_point, self.nodes, self.edges)


TASK_TOOL_DEFAULTS = {
    "knowledge_qa": ["search_knowledge"],
    "procurement_fit_review": ["search_knowledge"],
    "legal_contract_review": ["search_knowledge", "compare_evidence"],
}


class KnowledgeGraphBuilder:
    def __init__(self, *, llm_client: LLMClient, retrieval_service: RetrievalService) -> None:
        self.llm_client = llm_client
        self.retrieval_service = retrieval_service
        self.tool_registry = build_tool_registry()

    def build(self, db: Session):
        graph = StateGraph(AgentState)
        graph.add_node("tool_selector", self._wrap("任务模式选择", lambda state: self.tool_selector(state)))
        graph.add_node("tool_executor", self._wrap("工具执行", lambda state: self.tool_executor(state, db)))
        graph.add_node("answer_composer", self._wrap("答案生成", lambda state: self.answer_composer(state)))
        graph.add_node("citation_verifier", self._wrap("引用校验", lambda state: self.citation_verifier(state)))
        graph.set_entry_point("tool_selector")
        graph.add_edge("tool_selector", "tool_executor")
        graph.add_edge("tool_executor", "answer_composer")
        graph.add_edge("answer_composer", "citation_verifier")
        graph.add_edge("citation_verifier", END)
        return graph.compile()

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

    def tool_selector(self, state: AgentState) -> AgentState:
        task_mode = state.get("task_mode", "knowledge_qa")
        retrieval_plan = self.llm_client.build_retrieval_plan(state["query"], task_mode, state["top_k"])
        requested_tools = [tool_name for tool_name in list(state.get("requested_tools", [])) if tool_name]
        if requested_tools:
            tool_sequence = requested_tools
        else:
            tool_sequence = list(TASK_TOOL_DEFAULTS.get(task_mode, ["search_knowledge"]))
            if retrieval_plan.get("allow_multi_doc") and "compare_evidence" not in tool_sequence and task_mode == "knowledge_qa":
                tool_sequence.append("compare_evidence")
        state["retrieval_plan"] = retrieval_plan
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
                task_mode=str(state.get("task_mode", "knowledge_qa")),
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
                    )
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
                    )
                )
                continue

            execution = tool.execute(
                invocation=invocation,
                state=state,
                db=db,
                retrieval_service=self.retrieval_service,
            )
            state.update(execution.state_updates)
            tool_calls.append(
                build_tool_call(
                    tool_name=invocation.requested_name,
                    canonical_tool_name=invocation.canonical_name,
                    tool_type=invocation.spec.tool_type,
                    domain=invocation.domain,
                    purpose=invocation.spec.purpose,
                    status="success",
                    input_summary=self._summarize_tool_input(invocation.canonical_name, state),
                    output_summary=execution.output_summary,
                    input_args=call_input_args,
                    output=execution.output,
                )
            )
        state["tool_calls"] = tool_calls
        state["resolved_tool_sequence"] = resolved_tool_sequence
        return state

    def answer_composer(self, state: AgentState) -> AgentState:
        answer, confidence, next_action = self.llm_client.compose_answer(
            query=state["query"],
            task_mode=state.get("task_mode", "knowledge_qa"),
            citations=list(state.get("citations", [])),
            retrieved_chunks=list(state.get("retrieved_chunks", [])),
            comparison_view=state.get("comparison_view"),
            history=state["history"],
        )
        state["draft_answer"] = answer
        state["confidence"] = confidence
        state["next_action"] = next_action
        return state

    def citation_verifier(self, state: AgentState) -> AgentState:
        answer = str(state.get("draft_answer", ""))
        citations = list(state.get("citations", []))
        verified_confidence, verified_action, verification_debug = self.llm_client.verify_citations(answer, citations)
        state["confidence"] = round(min(state.get("confidence", 0.0), verified_confidence), 2)
        if verified_action != "answer":
            state["next_action"] = verified_action
            if verification_debug.get("has_conflict"):
                answer = f"{answer}\n\n说明：当前引用到的多份资料存在潜在冲突，建议进一步确认适用的制度版本或部门范围。"
        state["verification_debug"] = verification_debug
        state["final_answer"] = answer
        state["debug_summary"] = {
            "task_mode": state.get("task_mode", "knowledge_qa"),
            "intent": state.get("task_mode", "knowledge_qa"),
            "tool_sequence": list(state.get("tool_sequence", [])),
            "resolved_tool_sequence": list(state.get("resolved_tool_sequence", [])),
            "tool_catalog": list(state.get("tool_catalog", [])),
            "tool_calls": [tool_call.model_dump() for tool_call in list(state.get("tool_calls", []))],
            "retrieval_plan": state.get("retrieval_plan", {}),
            "retrieval": state.get("retrieval_debug", {}),
            "comparison_view": state.get("comparison_view", {}),
            "verification": verification_debug,
        }
        return state

    @staticmethod
    def _summarize_input(node_name: str, state: AgentState) -> str:
        if node_name == "工具执行":
            plan = state.get("retrieval_plan", {})
            return f"task_mode={state.get('task_mode')} top_k={plan.get('top_k')} role={state.get('user_role')}"
        return f"task_mode={state.get('task_mode')} query={state['query'][:80]}"

    @staticmethod
    def _summarize_output(node_name: str, state: AgentState) -> str:
        if node_name == "任务模式选择":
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
            args["document_ids"] = list(dict.fromkeys(chunk.document_id for chunk in retrieved[:3]))
        return args
