from dataclasses import asdict

from app.services.agent.tools import build_tool_call, build_tool_registry, get_tool_catalog, resolve_tool_invocation
from app.services.retrieval.service import RetrievedChunk, RetrievalService


def test_tool_registry_exposes_canonical_tools_only():
    registry = build_tool_registry()

    assert set(registry) == {
        "inspect_supplier_profile",
        "inspect_contract_changes",
        "search_knowledge",
        "compare_evidence",
    }


def test_canonical_tools_resolve_to_domain_invocations():
    procurement = resolve_tool_invocation(
        tool_name="search_knowledge",
        task_mode="procurement_fit_review",
        retrieval_plan={"top_k": 5, "document_hints": ["policy"], "source_type_hints": ["markdown"]},
    )
    legal = resolve_tool_invocation(
        tool_name="compare_evidence",
        task_mode="legal_contract_review",
        retrieval_plan={"top_k": 6},
    )

    assert procurement is not None
    assert procurement.canonical_name == "search_knowledge"
    assert procurement.domain == "procurement"
    assert procurement.input_args["top_k"] == 5

    assert legal is not None
    assert legal.canonical_name == "compare_evidence"
    assert legal.domain == "legal"
    assert legal.input_args["document_ids"] == "<from_retrieved_chunks>"


def test_tool_call_read_keeps_structured_metadata():
    tool_call = build_tool_call(
        tool_name="search_knowledge",
        canonical_tool_name="search_knowledge",
        tool_type="retrieval",
        domain="legal",
        purpose="test",
        status="success",
        input_summary="query=q top_k=5",
        output_summary="retrieved",
        input_args={"domain": "legal"},
        output={"retrieved_count": 2},
    )

    assert tool_call.tool_name == "search_knowledge"
    assert tool_call.canonical_tool_name == "search_knowledge"
    assert tool_call.domain == "legal"
    assert tool_call.input_args["domain"] == "legal"
    assert tool_call.output["retrieved_count"] == 2


def test_tool_catalog_documents_schemas_and_execution_policy():
    catalog = get_tool_catalog()
    search_tool = next(item for item in catalog if item["name"] == "search_knowledge")

    assert "aliases" not in search_tool
    assert "input_schema" in search_tool
    assert "output_schema" in search_tool
    assert search_tool["execution_policy"] == {
        "side_effects": "none",
        "requires_human_approval": False,
        "idempotent": True,
        "automatic_execution": True,
    }


def test_tool_catalog_and_resolution_enforce_domain_boundaries():
    procurement_names = {item["name"] for item in get_tool_catalog("procurement_fit_review")}
    legal_names = {item["name"] for item in get_tool_catalog("legal_contract_review")}

    assert procurement_names == {"inspect_supplier_profile", "search_knowledge"}
    assert legal_names == {"inspect_contract_changes", "search_knowledge", "compare_evidence"}
    assert (
        resolve_tool_invocation(
            tool_name="compare_evidence",
            task_mode="procurement_fit_review",
            retrieval_plan={"top_k": 5},
        )
        is None
    )


def test_knowledge_search_records_chunk_snapshot_for_selected_investigation():
    chunk = RetrievedChunk(
        chunk_id="chunk-liability",
        document_id="doc-redline",
        document_title="合同审查红线",
        source_type="markdown",
        location="责任限制",
        heading="责任上限",
        content="责任上限不得低于十二个月服务费。",
        score=0.91,
        score_breakdown={"semantic": 0.88},
    )

    class StubRetrievalService:
        last_plan = None

        def retrieve(self, _db, **_kwargs):
            self.last_plan = _kwargs["plan"]
            return [chunk], {"selected_strategy": "hybrid_rrf"}

        @staticmethod
        def to_citations(chunks):
            return RetrievalService.to_citations(chunks)

    invocation = resolve_tool_invocation(
        tool_name="search_knowledge",
        task_mode="legal_contract_review",
        retrieval_plan={"top_k": 5},
    )
    assert invocation is not None
    service = StubRetrievalService()
    execution = build_tool_registry()["search_knowledge"].execute(
        invocation=invocation,
        state={
            "query": "审查责任上限",
            "user_role": "legal",
            "selected_action": {
                "investigation_id": "inv-liability",
                "query": "责任上限红线",
            },
            "retrieval_plan": {"top_k": 5},
            "retrieved_chunks": [],
            "retrieval_history": [],
        },  # type: ignore[arg-type]
        db=None,  # type: ignore[arg-type]
        retrieval_service=service,  # type: ignore[arg-type]
    )

    assert service.last_plan["investigation_id"] == "inv-liability"
    history = execution.state_updates["retrieval_history"]
    assert isinstance(history, list)
    assert history == [
        {
            "batch_id": "retrieval-1",
            "query": "责任上限红线",
            "investigation_id": "inv-liability",
            "chunk_snapshot": [asdict(chunk)],
            "debug": {"selected_strategy": "hybrid_rrf"},
        }
    ]


def test_compare_evidence_selects_one_primary_document_per_supported_investigation():
    class StubRetrievalService:
        selected_document_ids = None

        def fetch_document_sections(self, _db, *, document_ids):
            self.selected_document_ids = document_ids
            return {}

        @staticmethod
        def compare_evidence(_sections):
            return {"risk_flags": [], "clause_matrix": {}}

    retrieved = [
        {
            "chunk_id": "chunk-a-1",
            "document_id": "doc-a",
            "document_title": "AI数据与模型条款指引",
        },
        {
            "chunk_id": "chunk-a-2",
            "document_id": "doc-a-extra",
            "document_title": "AI补充材料",
        },
        {
            "chunk_id": "chunk-b-1",
            "document_id": "doc-b",
            "document_title": "知识产权与侵权赔偿指引",
        },
    ]
    state = {
        "retrieved_chunks": retrieved,
        "evidence_ledger": [
            {
                "id": "inv-ai",
                "status": "supported",
                "sources": [{"document_id": "doc-a"}, {"document_id": "doc-a-extra"}],
            },
            {
                "id": "inv-ip",
                "status": "supported",
                "sources": [{"document_id": "doc-b"}],
            },
        ],
    }
    invocation = resolve_tool_invocation(
        tool_name="compare_evidence",
        task_mode="legal_contract_review",
        retrieval_plan={"top_k": 6},
    )
    assert invocation is not None
    service = StubRetrievalService()

    execution = build_tool_registry()["compare_evidence"].execute(
        invocation=invocation,
        state=state,  # type: ignore[arg-type]
        db=None,  # type: ignore[arg-type]
        retrieval_service=service,  # type: ignore[arg-type]
    )

    assert service.selected_document_ids[:2] == ["doc-a", "doc-b"]
    assert execution.output["document_titles"][:2] == [
        "AI数据与模型条款指引",
        "知识产权与侵权赔偿指引",
    ]
