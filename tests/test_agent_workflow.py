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
