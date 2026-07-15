from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

from sqlalchemy.orm import Session

from app.schemas.common import ToolCallRead
from app.services.agent.types import AgentState
from app.services.retrieval.service import RetrievalService


ToolDomain = Literal["procurement", "legal"]
ToolType = Literal["retrieval", "evidence_compare"]
ToolSideEffect = Literal["none", "external_write"]


DOMAIN_FOCUS: dict[ToolDomain, tuple[str, ...]] = {
    "procurement": ("供应商准入", "审批矩阵", "安全评审", "供应商治理"),
    "legal": ("合同红线", "责任限制", "数据处理", "审计权", "安全事件通知"),
}

TASK_MODE_DOMAIN: dict[str, ToolDomain] = {
    "procurement_fit_review": "procurement",
    "legal_contract_review": "legal",
}


@dataclass(frozen=True)
class ToolSpec:
    name: str
    display_name: str
    tool_type: ToolType
    purpose: str
    input_schema: dict[str, object]
    output_schema: dict[str, object]
    side_effects: ToolSideEffect
    requires_human_approval: bool
    idempotent: bool


@dataclass(frozen=True)
class ToolInvocation:
    requested_name: str
    canonical_name: str
    spec: ToolSpec
    domain: ToolDomain
    focus: tuple[str, ...]
    input_args: dict[str, object] = field(default_factory=dict)


@dataclass
class AgentToolExecution:
    state_updates: dict[str, object]
    output_summary: str
    output: dict[str, object] = field(default_factory=dict)


class AgentTool:
    def __init__(self, *, spec: ToolSpec) -> None:
        self.spec = spec

    @property
    def name(self) -> str:
        return self.spec.name

    @property
    def purpose(self) -> str:
        return self.spec.purpose

    def execute(
        self,
        *,
        invocation: ToolInvocation,
        state: AgentState,
        db: Session,
        retrieval_service: RetrievalService,
    ) -> AgentToolExecution:
        raise NotImplementedError


class KnowledgeSearchTool(AgentTool):
    def execute(
        self,
        *,
        invocation: ToolInvocation,
        state: AgentState,
        db: Session,
        retrieval_service: RetrievalService,
    ) -> AgentToolExecution:
        plan = {
            **dict(state["retrieval_plan"]),
            "tool_name": invocation.canonical_name,
            "tool_domain": invocation.domain,
            "focus": list(invocation.focus),
        }
        retrieved, retrieval_debug = retrieval_service.retrieve(
            db,
            query=state["query"],
            user_role=state["user_role"],
            top_k=int(plan["top_k"]),
            plan=plan,
        )
        citations = retrieval_service.to_citations(retrieved)
        compressed_context = retrieval_service.compress_context(retrieved)
        selected_titles = list(dict.fromkeys(chunk.document_title for chunk in retrieved))
        return AgentToolExecution(
            state_updates={
                "retrieved_chunks": [asdict(chunk) for chunk in retrieved],
                "retrieval_debug": retrieval_debug,
                "citations": [citation.model_dump(mode="json") for citation in citations],
                "compressed_context": compressed_context,
            },
            output_summary=f"召回 {len(retrieved)} 个片段，生成 {len(citations)} 条引用",
            output={
                "retrieved_count": len(retrieved),
                "citation_count": len(citations),
                "selected_titles": selected_titles,
            },
        )


class EvidenceCompareTool(AgentTool):
    def execute(
        self,
        *,
        invocation: ToolInvocation,
        state: AgentState,
        db: Session,
        retrieval_service: RetrievalService,
    ) -> AgentToolExecution:
        retrieved = list(state.get("retrieved_chunks", []))
        document_ids = list(dict.fromkeys(str(chunk["document_id"]) for chunk in retrieved[:3]))
        if len(document_ids) < 2:
            return AgentToolExecution(
                state_updates={"comparison_view": {"risk_flags": [], "missing_clauses": {}, "clause_matrix": {}}},
                output_summary=f"命中文档不足 2 份，当前仅保留 {len(document_ids)} 份证据，不执行深度对比",
                output={
                    "document_count": len(document_ids),
                    "risk_flag_count": 0,
                    "skipped": True,
                    "reason": "insufficient_documents",
                },
            )
        sections = retrieval_service.fetch_document_sections(db, document_ids=document_ids)
        comparison_view = retrieval_service.compare_evidence(sections)
        risk_flags = list(comparison_view.get("risk_flags", [])) if isinstance(comparison_view, dict) else []
        clause_matrix = comparison_view.get("clause_matrix", {}) if isinstance(comparison_view, dict) else {}
        return AgentToolExecution(
            state_updates={"comparison_view": comparison_view},
            output_summary=f"对比 {len(document_ids)} 份文档，识别 {len(risk_flags)} 个风险信号",
            output={
                "document_count": len(document_ids),
                "risk_flag_count": len(risk_flags),
                "clause_count": len(clause_matrix) if isinstance(clause_matrix, dict) else 0,
                "skipped": False,
            },
        )


TOOL_SPECS: dict[str, ToolSpec] = {
    "search_knowledge": ToolSpec(
        name="search_knowledge",
        display_name="知识检索",
        tool_type="retrieval",
        purpose="按领域检索内部制度、模板、流程和审查依据",
        input_schema={
            "query": "string",
            "domain": ["procurement", "legal"],
            "top_k": "integer",
            "focus": "string[]",
        },
        output_schema={
            "retrieved_count": "integer",
            "citation_count": "integer",
            "selected_titles": "string[]",
        },
        side_effects="none",
        requires_human_approval=False,
        idempotent=True,
    ),
    "compare_evidence": ToolSpec(
        name="compare_evidence",
        display_name="证据对比",
        tool_type="evidence_compare",
        purpose="按领域对多文档证据做条款差异、缺失项和风险信号对比",
        input_schema={
            "domain": ["procurement", "legal"],
            "document_ids": "string[]",
            "focus": "string[]",
        },
        output_schema={
            "document_count": "integer",
            "risk_flag_count": "integer",
            "clause_count": "integer",
            "skipped": "boolean",
        },
        side_effects="none",
        requires_human_approval=False,
        idempotent=True,
    ),
}

TOOL_ALIASES: dict[str, tuple[str, ToolDomain]] = {
    "retrieve_procurement_knowledge": ("search_knowledge", "procurement"),
    "compare_procurement_evidence": ("compare_evidence", "procurement"),
    "retrieve_legal_redlines": ("search_knowledge", "legal"),
    "compare_legal_clauses": ("compare_evidence", "legal"),
}


def infer_domain(task_mode: str) -> ToolDomain:
    return TASK_MODE_DOMAIN.get(task_mode, "procurement")


def build_tool_registry() -> dict[str, AgentTool]:
    return {
        "search_knowledge": KnowledgeSearchTool(spec=TOOL_SPECS["search_knowledge"]),
        "compare_evidence": EvidenceCompareTool(spec=TOOL_SPECS["compare_evidence"]),
    }


def resolve_tool_invocation(
    *,
    tool_name: str,
    task_mode: str,
    retrieval_plan: dict[str, object] | None = None,
) -> ToolInvocation | None:
    canonical_name, domain = TOOL_ALIASES.get(tool_name, (tool_name, infer_domain(task_mode)))
    spec = TOOL_SPECS.get(canonical_name)
    if spec is None:
        return None

    focus = DOMAIN_FOCUS[domain]
    input_args: dict[str, object] = {
        "domain": domain,
        "focus": list(focus),
    }
    if retrieval_plan:
        input_args["top_k"] = retrieval_plan.get("top_k")
        input_args["document_hints"] = list(retrieval_plan.get("document_hints", []))
        input_args["source_type_hints"] = list(retrieval_plan.get("source_type_hints", []))
    if spec.tool_type == "retrieval":
        input_args["query"] = "<user_query>"
    else:
        input_args["document_ids"] = "<from_retrieved_chunks>"

    return ToolInvocation(
        requested_name=tool_name,
        canonical_name=canonical_name,
        spec=spec,
        domain=domain,
        focus=focus,
        input_args=input_args,
    )


def get_tool_catalog() -> list[dict[str, object]]:
    return [
        {
            "name": spec.name,
            "display_name": spec.display_name,
            "tool_type": spec.tool_type,
            "purpose": spec.purpose,
            "input_schema": spec.input_schema,
            "output_schema": spec.output_schema,
            "execution_policy": {
                "side_effects": spec.side_effects,
                "requires_human_approval": spec.requires_human_approval,
                "idempotent": spec.idempotent,
                "automatic_execution": spec.side_effects == "none" and not spec.requires_human_approval,
            },
            "aliases": sorted(alias for alias, (canonical, _) in TOOL_ALIASES.items() if canonical == spec.name),
        }
        for spec in TOOL_SPECS.values()
    ]


def build_tool_call(
    *,
    tool_name: str,
    purpose: str,
    status: str,
    input_summary: str,
    output_summary: str,
    canonical_tool_name: str = "",
    tool_type: str = "",
    domain: str = "",
    input_args: dict[str, object] | None = None,
    output: dict[str, object] | None = None,
) -> ToolCallRead:
    return ToolCallRead(
        tool_name=tool_name,
        canonical_tool_name=canonical_tool_name,
        tool_type=tool_type,
        domain=domain,
        purpose=purpose,
        status=status,
        input_summary=input_summary,
        output_summary=output_summary,
        input_args=input_args or {},
        output=output or {},
    )
