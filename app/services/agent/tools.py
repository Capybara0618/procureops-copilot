from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

from sqlalchemy.orm import Session

from app.schemas.common import ToolCallRead
from app.services.agent.types import AgentState
from app.services.retrieval.service import RetrievedChunk, RetrievalService


ToolDomain = Literal["procurement", "legal"]
ToolType = Literal["context_inspection", "retrieval", "evidence_compare"]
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
    domains: tuple[ToolDomain, ...]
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
        selected_action = dict(state.get("selected_action", {}))
        action_query = str(selected_action.get("query") or state["query"]).strip()
        plan = {
            **dict(state["retrieval_plan"]),
            "tool_name": invocation.canonical_name,
            "tool_domain": invocation.domain,
            "focus": list(invocation.focus),
            "ranking_query": action_query,
            "investigation_id": str(selected_action.get("investigation_id", "")),
        }
        retrieved, retrieval_debug = retrieval_service.retrieve(
            db,
            query=action_query,
            user_role=state["user_role"],
            top_k=int(plan["top_k"]),
            plan=plan,
        )
        existing = {
            str(item["chunk_id"]): item
            for item in list(state.get("retrieved_chunks", []))
            if isinstance(item, dict) and item.get("chunk_id")
        }
        for chunk in retrieved:
            existing[chunk.chunk_id] = asdict(chunk)
        accumulated = list(existing.values())
        accumulated_chunks = [RetrievedChunk(**item) for item in accumulated]
        citations = retrieval_service.to_citations(accumulated_chunks)
        selected_titles = list(dict.fromkeys(chunk.document_title for chunk in retrieved))
        retrieval_history = list(state.get("retrieval_history", []))
        retrieval_history.append(
            {
                "batch_id": f"retrieval-{len(retrieval_history) + 1}",
                "query": action_query,
                "investigation_id": selected_action.get("investigation_id", ""),
                "chunk_snapshot": [asdict(chunk) for chunk in retrieved],
                "debug": retrieval_debug,
            }
        )
        return AgentToolExecution(
            state_updates={
                "retrieved_chunks": accumulated,
                "retrieval_history": retrieval_history,
                "citations": [citation.model_dump(mode="json") for citation in citations],
            },
            output_summary=f"召回 {len(retrieved)} 个片段，生成 {len(citations)} 条引用",
            output={
                "retrieved_count": len(retrieved),
                "accumulated_count": len(accumulated),
                "citation_count": len(citations),
                "selected_titles": selected_titles,
                "query": action_query,
            },
        )


class SupplierProfileInspectionTool(AgentTool):
    def execute(
        self,
        *,
        invocation: ToolInvocation,
        state: AgentState,
        db: Session,
        retrieval_service: RetrievalService,
    ) -> AgentToolExecution:
        del invocation, db, retrieval_service
        context = dict(state.get("retrieval_context", {}))
        supplier = dict(context.get("supplier", {})) if isinstance(context.get("supplier"), dict) else {}
        missing = [
            str(item)
            for item in [*context.get("missing_fields", []), *context.get("missing_materials", [])]
            if str(item).strip()
        ]
        risk_signals = [str(item) for item in context.get("risk_signals", []) if str(item).strip()]
        facts = {key: value for key, value in supplier.items() if value not in ("", None, [], {})}
        return AgentToolExecution(
            state_updates={},
            output_summary=f"检查 {len(facts)} 个供应商事实，发现 {len(missing)} 个材料缺口",
            output={
                "supplier_facts": facts,
                "risk_signals": risk_signals,
                "missing_materials": list(dict.fromkeys(missing)),
                "fact_count": len(facts),
                "complete": not missing,
            },
        )


class ContractChangeInspectionTool(AgentTool):
    def execute(
        self,
        *,
        invocation: ToolInvocation,
        state: AgentState,
        db: Session,
        retrieval_service: RetrievalService,
    ) -> AgentToolExecution:
        del invocation, db, retrieval_service
        context = dict(state.get("retrieval_context", {}))
        differences = [str(item) for item in context.get("clause_differences", []) if str(item).strip()]
        descriptions = [str(item) for item in context.get("clause_descriptions", []) if str(item).strip()]
        snippets = [str(item) for item in context.get("contract_snippets", []) if str(item).strip()]
        return AgentToolExecution(
            state_updates={},
            output_summary=f"检查合同差异，发现 {len(differences)} 个条款变化和 {len(snippets)} 个证据片段",
            output={
                "clause_differences": differences,
                "clause_descriptions": descriptions,
                "contract_snippets": snippets,
                "difference_count": len(differences),
                "complete": bool(differences or descriptions or snippets),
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
        retrieved_by_id = {
            str(chunk.get("document_id", "")): chunk
            for chunk in retrieved
            if isinstance(chunk, dict) and chunk.get("document_id")
        }
        investigations_by_id = {
            str(item.get("id", "")): item
            for item in list(state.get("investigation_plan", []))
            if isinstance(item, dict) and item.get("id")
        }
        priority_groups: list[list[str]] = []
        for ledger_item in list(state.get("evidence_ledger", [])):
            if not isinstance(ledger_item, dict) or str(ledger_item.get("status", "")) != "supported":
                continue
            investigation_id = str(ledger_item.get("investigation_id") or ledger_item.get("id") or "")
            investigation = investigations_by_id.get(investigation_id, {})
            normalized_hints = {
                str(hint).strip().lower().removesuffix(".md")
                for hint in list(investigation.get("evidence_hints", []))
                if str(hint).strip()
            }
            hinted_document_ids = [
                document_id
                for document_id, chunk in retrieved_by_id.items()
                if (normalized_title := str(chunk.get("document_title", "")).strip().lower().removesuffix(".md"))
                and normalized_title in normalized_hints
            ]
            source_document_ids = [
                str(source.get("document_id", ""))
                for source in list(ledger_item.get("sources", []))
                if isinstance(source, dict) and source.get("document_id")
            ]
            group = list(
                dict.fromkeys(
                    [
                        *hinted_document_ids[:1],
                        *source_document_ids[:1],
                        *hinted_document_ids[1:],
                        *source_document_ids[1:],
                    ]
                )
            )
            if group:
                priority_groups.append(group)

        prioritized_document_ids: list[str] = []
        for index in range(max((len(group) for group in priority_groups), default=0)):
            prioritized_document_ids.extend(group[index] for group in priority_groups if index < len(group))
        document_ids = list(
            dict.fromkeys(
                [
                    *prioritized_document_ids,
                    *(
                        str(chunk.get("document_id", ""))
                        for chunk in retrieved
                        if isinstance(chunk, dict) and chunk.get("document_id")
                    ),
                ]
            )
        )[:10]
        document_titles = [
            str(retrieved_by_id[document_id].get("document_title", ""))
            for document_id in document_ids
            if document_id in retrieved_by_id and retrieved_by_id[document_id].get("document_title")
        ]
        if len(document_ids) < 2:
            return AgentToolExecution(
                state_updates={"comparison_view": {"risk_flags": [], "missing_clauses": {}, "clause_matrix": {}}},
                output_summary=f"命中文档不足 2 份，当前仅保留 {len(document_ids)} 份证据，不执行深度对比",
                output={
                    "document_count": len(document_ids),
                    "risk_flag_count": 0,
                    "skipped": True,
                    "reason": "insufficient_documents",
                    "document_titles": document_titles,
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
                "document_titles": document_titles,
            },
        )


TOOL_SPECS: dict[str, ToolSpec] = {
    "search_knowledge": ToolSpec(
        name="search_knowledge",
        display_name="知识检索",
        tool_type="retrieval",
        purpose="按领域检索内部制度、模板、流程和审查依据",
        domains=("procurement", "legal"),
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
        domains=("legal",),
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
            "document_titles": "string[]",
        },
        side_effects="none",
        requires_human_approval=False,
        idempotent=True,
    ),
    "inspect_supplier_profile": ToolSpec(
        name="inspect_supplier_profile",
        display_name="供应商事实检查",
        tool_type="context_inspection",
        purpose="读取项目提交的供应商画像、风险信号和材料缺口",
        domains=("procurement",),
        input_schema={"supplier": "project_context"},
        output_schema={
            "supplier_facts": "object",
            "risk_signals": "string[]",
            "missing_materials": "string[]",
            "complete": "boolean",
        },
        side_effects="none",
        requires_human_approval=False,
        idempotent=True,
    ),
    "inspect_contract_changes": ToolSpec(
        name="inspect_contract_changes",
        display_name="合同差异检查",
        tool_type="context_inspection",
        purpose="读取已解析的合同差异、语义描述和原文片段",
        domains=("legal",),
        input_schema={"contract_comparison": "project_context"},
        output_schema={
            "clause_differences": "string[]",
            "clause_descriptions": "string[]",
            "contract_snippets": "string[]",
            "complete": "boolean",
        },
        side_effects="none",
        requires_human_approval=False,
        idempotent=True,
    ),
}


def infer_domain(task_mode: str) -> ToolDomain:
    return TASK_MODE_DOMAIN.get(task_mode, "procurement")


def build_tool_registry() -> dict[str, AgentTool]:
    return {
        "inspect_supplier_profile": SupplierProfileInspectionTool(spec=TOOL_SPECS["inspect_supplier_profile"]),
        "inspect_contract_changes": ContractChangeInspectionTool(spec=TOOL_SPECS["inspect_contract_changes"]),
        "search_knowledge": KnowledgeSearchTool(spec=TOOL_SPECS["search_knowledge"]),
        "compare_evidence": EvidenceCompareTool(spec=TOOL_SPECS["compare_evidence"]),
    }


def resolve_tool_invocation(
    *,
    tool_name: str,
    task_mode: str,
    retrieval_plan: dict[str, object] | None = None,
) -> ToolInvocation | None:
    domain = infer_domain(task_mode)
    spec = TOOL_SPECS.get(tool_name)
    if spec is None or domain not in spec.domains:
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
    elif spec.tool_type == "evidence_compare":
        input_args["document_ids"] = "<from_retrieved_chunks>"

    return ToolInvocation(
        requested_name=tool_name,
        canonical_name=tool_name,
        spec=spec,
        domain=domain,
        focus=focus,
        input_args=input_args,
    )


def get_tool_catalog(task_mode: str | None = None) -> list[dict[str, object]]:
    domain = infer_domain(task_mode) if task_mode else None
    return [
        {
            "name": spec.name,
            "display_name": spec.display_name,
            "tool_type": spec.tool_type,
            "purpose": spec.purpose,
            "domains": list(spec.domains),
            "input_schema": spec.input_schema,
            "output_schema": spec.output_schema,
            "execution_policy": {
                "side_effects": spec.side_effects,
                "requires_human_approval": spec.requires_human_approval,
                "idempotent": spec.idempotent,
                "automatic_execution": spec.side_effects == "none" and not spec.requires_human_approval,
            },
        }
        for spec in TOOL_SPECS.values()
        if domain is None or domain in spec.domains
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
