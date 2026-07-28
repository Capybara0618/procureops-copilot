from dataclasses import asdict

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


def test_action_selector_routes_each_first_search_adaptively_and_preserves_context():
    builder = KnowledgeGraphBuilder(llm_client=LLMClient(), retrieval_service=None)  # type: ignore[arg-type]
    state = {
        "query": "业务指定单一来源供应商并缺少报价，能否推进？",
        "session_id": "session-1",
        "user_role": "procurement",
        "top_k": 5,
        "task_mode": "procurement_fit_review",
        "history": [],
        "trace_id": "trace-1",
        "goal": "判断供应商能否进入下一阶段",
        "retrieval_context": {
            "supplier": {"vendor_name": "OnlyOne"},
            "risk_signals": ["业务指定单一来源"],
            "document_hints": ["竞争性比选与单一来源规则"],
        },
        "investigation_plan": [
            {
                "id": "inv-1",
                "question": "单一来源是否成立",
                "required_evidence": "单一来源论证要求",
                "recommended_tool": "search_knowledge",
                "query": "单一来源论证 排他参数",
                "priority": 1,
                "status": "pending",
                "attempt_count": 0,
            },
            {
                "id": "inv-2",
                "question": "报价材料是否充分",
                "required_evidence": "报价与审批要求",
                "recommended_tool": "search_knowledge",
                "query": "报价单 审批",
                "priority": 2,
                "status": "pending",
                "attempt_count": 0,
            },
        ],
        "tool_catalog": [{"name": "search_knowledge", "tool_type": "retrieval", "purpose": "知识检索"}],
        "execution_budget": {"max_retrieval_rounds": 4, "max_top_k": 10},
        "budget_usage": {"iterations": 0, "tool_calls": 0, "retrieval_rounds": 0, "plan_revisions": 0},
        "observations": [],
    }

    updated = builder.action_selector(state)  # type: ignore[arg-type]
    plan = updated["retrieval_plan"]

    assert plan["retrieval_strategy"] == "adaptive"
    assert plan["strategy_policy_reason"] == "evidence_aware_domain_router"
    assert plan["ranking_query"] == "单一来源论证 排他参数"
    assert plan["query_variants"][0] != state["query"]
    assert state["query"] in plan["query_variants"]
    assert "竞争性比选与单一来源规则" in plan["document_hints"]
    assert plan["search_investigation_count"] == 2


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


def test_irrelevant_result_does_not_satisfy_required_evidence():
    chunk = RetrievedChunk(
        chunk_id="chunk-unrelated",
        document_id="doc-unrelated",
        document_title="办公用品报销说明",
        document_version=1,
        location="报销流程",
        heading="发票提交",
        content="员工应在月底前提交办公用品发票和付款记录。",
        score=9.0,
        score_breakdown={"bm25": 9.0, "semantic": 0.0},
        source_type="markdown",
        authority_level="policy",
    )

    ledger, summary = build_investigation_ledger(
        investigation_plan=[
            {
                "id": "inv-liability",
                "question": "责任上限降为三个月服务费是否突破红线",
                "required_evidence": "责任上限与赔偿责任红线",
                "status": "pending",
            }
        ],
        chunks=[chunk],
        observations=[],
    )

    assert ledger[0]["status"] == "missing"
    assert ledger[0]["citation_ids"] == []
    assert summary["missing_count"] == 1


def test_chunks_retrieved_for_one_investigation_cannot_support_another():
    semantic_match_from_inv_1 = RetrievedChunk(
        chunk_id="chunk-security",
        document_id="doc-security",
        document_title="供应商安全审查制度",
        document_version=1,
        location="安全能力",
        heading="安全能力",
        content="供应商应提交安全能力与事件响应材料。",
        score=0.95,
        score_breakdown={"semantic": 0.94},
        source_type="markdown",
        authority_level="policy",
    )
    irrelevant_result_from_inv_2 = RetrievedChunk(
        chunk_id="chunk-expense",
        document_id="doc-expense",
        document_title="差旅报销制度",
        document_version=1,
        location="报销材料",
        heading="票据要求",
        content="出差人员应提交交通票据。",
        score=0.4,
        score_breakdown={"semantic": 0.1},
        source_type="markdown",
        authority_level="policy",
    )
    ledger, summary = build_investigation_ledger(
        investigation_plan=[
            {
                "id": "inv-security",
                "question": "供应商安全能力是否满足要求",
                "required_evidence": "安全能力与事件响应材料",
                "status": "pending",
            },
            {
                "id": "inv-liability",
                "question": "合同责任上限是否突破红线",
                "required_evidence": "责任上限与赔偿责任红线",
                "status": "pending",
            },
        ],
        chunks=[semantic_match_from_inv_1, irrelevant_result_from_inv_2],
        observations=[],
        retrieval_history=[
            {
                "batch_id": "retrieval-1",
                "investigation_id": "inv-security",
                "chunk_snapshot": [asdict(semantic_match_from_inv_1)],
            },
            {
                "batch_id": "retrieval-2",
                "investigation_id": "inv-liability",
                "chunk_snapshot": [asdict(irrelevant_result_from_inv_2)],
            },
        ],
    )

    assert ledger[0]["status"] == "supported"
    assert ledger[0]["citation_ids"] == [1]
    assert ledger[1]["status"] == "missing"
    assert ledger[1]["citation_ids"] == []
    assert summary["supported_count"] == 1
    assert summary["missing_count"] == 1


def test_observation_evaluator_uses_active_investigations_retrieval_batches():
    builder = KnowledgeGraphBuilder(llm_client=LLMClient(), retrieval_service=None)  # type: ignore[arg-type]
    foreign_chunk = RetrievedChunk(
        chunk_id="chunk-security",
        document_id="doc-security",
        document_title="供应商安全审查制度",
        source_type="markdown",
        location="安全能力",
        heading="安全能力",
        content="供应商应提交安全能力与事件响应材料。",
        score=0.95,
        score_breakdown={"semantic": 0.94},
    )
    own_irrelevant_chunk = RetrievedChunk(
        chunk_id="chunk-expense",
        document_id="doc-expense",
        document_title="差旅报销制度",
        source_type="markdown",
        location="报销材料",
        heading="票据要求",
        content="出差人员应提交交通票据。",
        score=0.4,
        score_breakdown={"semantic": 0.1},
    )
    state = {
        "selected_action": {
            "investigation_id": "inv-liability",
            "tool_name": "search_knowledge",
            "query": "责任上限红线",
        },
        "last_tool_execution": {
            "status": "success",
            "tool_name": "search_knowledge",
            "output_summary": "召回 1 个片段",
            "output": {"retrieved_count": 1},
        },
        "investigation_plan": [
            {
                "id": "inv-liability",
                "question": "合同责任上限是否突破红线",
                "required_evidence": "责任上限与赔偿责任红线",
                "recommended_tool": "search_knowledge",
                "status": "pending",
                "attempt_count": 0,
            }
        ],
        "retrieved_chunks": [asdict(foreign_chunk), asdict(own_irrelevant_chunk)],
        "retrieval_history": [
            {
                "batch_id": "retrieval-1",
                "investigation_id": "inv-security",
                "chunk_snapshot": [asdict(foreign_chunk)],
            },
            {
                "batch_id": "retrieval-2",
                "investigation_id": "inv-liability",
                "chunk_snapshot": [asdict(own_irrelevant_chunk)],
            },
        ],
        "citations": [
            {"document_title": foreign_chunk.document_title},
            {"document_title": own_irrelevant_chunk.document_title},
        ],
        "observations": [],
        "execution_budget": {"max_tool_calls": 4, "max_iterations": 4, "max_plan_revisions": 1},
        "budget_usage": {"iterations": 1, "tool_calls": 1, "plan_revisions": 0},
    }

    updated = builder.observation_evaluator(state)  # type: ignore[arg-type]

    assert updated["investigation_plan"][0]["status"] == "missing"
    assert updated["observations"][0]["evaluation_debug"]["evidence_contract"]["citation_ids"] == []
    assert updated["evidence_ledger"][0]["status"] == "missing"
    assert updated["agent_route"] == "revise"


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
