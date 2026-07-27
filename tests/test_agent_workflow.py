from app.services.agent.llm import LLMClient
from app.services.agent.workflow import KnowledgeGraphBuilder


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
