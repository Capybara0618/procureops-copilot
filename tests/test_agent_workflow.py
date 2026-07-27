from app.services.agent.llm import LLMClient
from app.services.agent.evidence import build_investigation_ledger
from app.services.agent.workflow import KnowledgeGraphBuilder
from app.services.retrieval.service import RetrievedChunk


def test_action_selector_blocks_search_when_retrieval_budget_is_exhausted():
    builder = KnowledgeGraphBuilder(llm_client=LLMClient(), retrieval_service=None)  # type: ignore[arg-type]
    state = {
        "query": "供应商还需要哪些材料",
        "session_id": "session-1",
        "user_role": "procurement",
        "top_k": 5,
        "task_mode": "procurement_fit_review",
        "history": [],
        "trace_id": "trace-1",
        "goal": "判断供应商材料是否齐全",
        "investigation_plan": [
            {
                "id": "inv-1",
                "question": "缺失材料是否阻断准入",
                "required_evidence": "供应商准入材料制度",
                "recommended_tool": "search_knowledge",
                "query": "供应商准入材料",
                "priority": 1,
                "status": "pending",
                "attempt_count": 0,
            }
        ],
        "tool_catalog": [
            {
                "name": "search_knowledge",
                "tool_type": "retrieval",
                "purpose": "知识检索",
            }
        ],
        "execution_budget": {
            "max_retrieval_rounds": 1,
            "max_top_k": 10,
        },
        "budget_usage": {
            "iterations": 1,
            "tool_calls": 1,
            "retrieval_rounds": 1,
            "plan_revisions": 0,
        },
        "observations": [],
    }

    updated = builder.action_selector(state)  # type: ignore[arg-type]

    assert updated["selected_action"] == {}
    assert updated["agent_route"] == "answer"
    assert updated["investigation_plan"][0]["status"] == "blocked"
    assert updated["investigation_plan"][0]["block_reason"] == "retrieval_budget_exhausted"
    assert updated["evidence_ledger_summary"]["blocked_count"] == 1


def test_citation_verifier_preserves_specific_gap_reason_when_plan_is_resolved(monkeypatch):
    llm_client = LLMClient()
    builder = KnowledgeGraphBuilder(llm_client=llm_client, retrieval_service=None)  # type: ignore[arg-type]
    monkeypatch.setattr(
        llm_client,
        "verify_citations",
        lambda *_: (
            0.32,
            "clarify",
            {
                "verification_mode": "claim_level",
                "claim_support_rate": 1.0,
                "coverage_ratio": 0.1,
                "invalid_citation_ids": [],
                "has_conflict": False,
            },
        ),
    )
    state = {
        "draft_answer": "当前证据不足，需要补充材料。",
        "citations": [
            {
                "document_id": "doc-1",
                "document_title": "供应商准入制度",
                "location": "第 1 条",
                "snippet": "供应商应提供安全合规材料。",
                "score": 0.9,
            }
        ],
        "confidence": 0.6,
        "execution_budget": {
            "max_tool_calls": 1,
            "max_plan_revisions": 1,
            "max_investigations": 4,
        },
        "budget_usage": {"tool_calls": 1, "plan_revisions": 1},
        "investigation_plan": [],
        "evidence_ledger_summary": {"missing_count": 0},
        "run_outcome": {
            "status": "ready_to_answer",
            "reason": "plan_resolved",
            "unresolved_count": 0,
        },
    }

    updated = builder.citation_verifier(state)  # type: ignore[arg-type]

    assert updated["run_outcome"]["status"] == "completed_with_evidence_gap"
    assert updated["run_outcome"]["reason"] == "low_citation_coverage"
    assert updated["run_outcome"]["unresolved_count"] == 0


def test_citation_verifier_overrides_stale_generator_refusal(monkeypatch):
    llm_client = LLMClient()
    builder = KnowledgeGraphBuilder(llm_client=llm_client, retrieval_service=None)  # type: ignore[arg-type]
    monkeypatch.setattr(
        llm_client,
        "verify_citations",
        lambda *_: (
            0.88,
            "answer",
            {
                "verification_mode": "claim_level",
                "claim_support_rate": 1.0,
                "coverage_ratio": 0.6,
                "invalid_citation_ids": [],
                "has_conflict": False,
            },
        ),
    )
    state = {
        "draft_answer": "责任上限被明显弱化[1]。",
        "citations": [
            {
                "document_id": "doc-1",
                "document_title": "合同审查红线指引",
                "location": "责任限制",
                "snippet": "责任上限原则上不得明显弱化。",
                "score": 0.9,
            }
        ],
        "confidence": 0.8,
        "next_action": "refuse",
        "execution_budget": {"max_tool_calls": 3, "max_plan_revisions": 1, "max_investigations": 4},
        "budget_usage": {"tool_calls": 3, "plan_revisions": 0},
        "investigation_plan": [],
        "evidence_ledger_summary": {"missing_count": 0},
        "run_outcome": {"status": "ready_to_answer", "reason": "plan_resolved"},
    }

    updated = builder.citation_verifier(state)  # type: ignore[arg-type]

    assert updated["next_action"] == "answer"
    assert updated["run_outcome"]["status"] == "completed"
    assert updated["run_outcome"]["reason"] == "verified"


def test_source_context_gap_distinguishes_missing_supplier_and_contract_facts():
    assert (
        KnowledgeGraphBuilder._source_context_gap_reason(
            {
                "task_mode": "procurement_fit_review",
                "retrieval_context": {"missing_materials": ["安全能力说明"]},
            }  # type: ignore[arg-type]
        )
        == "missing_supplier_materials"
    )
    assert (
        KnowledgeGraphBuilder._source_context_gap_reason(
            {
                "task_mode": "legal_contract_review",
                "retrieval_context": {
                    "clause_differences": [],
                    "clause_descriptions": [],
                    "contract_snippets": [],
                },
            }  # type: ignore[arg-type]
        )
        == "missing_contract_evidence"
    )


def test_blocked_investigation_is_not_double_counted_as_supported():
    chunk = RetrievedChunk(
        chunk_id="chunk-1",
        document_id="doc-1",
        document_title="供应商准入办法",
        document_version=1,
        location="主体核验",
        heading="主体核验",
        content="供应商必须提供可核验的主体证明。",
        score=0.9,
        source_type="baseline",
        authority_level="policy",
    )
    ledger, summary = build_investigation_ledger(
        investigation_plan=[
            {
                "id": "inv-1",
                "question": "供应商是否已经提供主体证明",
                "status": "blocked",
            }
        ],
        chunks=[chunk],
        observations=[],
    )

    assert ledger[0]["status"] == "blocked"
    assert summary == {
        "investigation_count": 1,
        "supported_count": 0,
        "blocked_count": 1,
        "missing_count": 0,
        "coverage": 0.0,
        "resolved": True,
        "complete": False,
    }


def test_answer_composer_uses_source_gap_guardrail_without_model_call(monkeypatch):
    llm_client = LLMClient(api_key="test", api_base="https://example.com", model="test-model")
    builder = KnowledgeGraphBuilder(llm_client=llm_client, retrieval_service=None)  # type: ignore[arg-type]
    monkeypatch.setattr(
        llm_client,
        "compose_answer",
        lambda **_: (_ for _ in ()).throw(AssertionError("model generation must be skipped")),
    )
    state = {
        "query": "判断供应商是否可以准入",
        "goal": "核验供应商准入条件",
        "task_mode": "procurement_fit_review",
        "history": [],
        "retrieval_context": {"missing_materials": ["主体证明", "安全能力说明"]},
        "citations": [
            {
                "document_id": "doc-1",
                "document_title": "供应商准入办法",
                "location": "主体核验",
                "snippet": "供应商应提交主体证明。",
                "score": 0.9,
            }
        ],
        "retrieved_chunks": [],
        "evidence_ledger": [],
    }

    updated = builder.answer_composer(state)  # type: ignore[arg-type]

    assert updated["next_action"] == "clarify"
    assert updated["generation_debug"]["generation_source"] == "source_context_guardrail"
    assert "主体证明、安全能力说明" in updated["draft_answer"]
