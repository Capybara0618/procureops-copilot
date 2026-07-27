from __future__ import annotations


def test_readiness_and_request_observability_headers(client):
    response = client.get("/ready", headers={"X-Request-ID": "interview-demo-request"})

    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["database"] == "ready"
    assert response.headers["X-Request-ID"] == "interview-demo-request"
    assert float(response.headers["X-Process-Time-Ms"]) >= 0


def test_query_returns_citations_trace_and_debug_summary(client, auth_headers):
    procurement_headers = auth_headers("procurement")
    admin_headers = auth_headers("admin")

    response = client.post(
        "/chat/query",
        headers=procurement_headers,
        json={
            "query": "供应商准入前必须收集哪些基础材料？",
            "top_k": 5,
            "task_mode": "procurement_fit_review",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["citations"]
    assert payload["trace_id"]
    assert payload["next_action"] in {"answer", "clarify", "refuse"}
    assert payload["tool_calls"]
    assert payload["debug_summary"]["tool_calls"]
    assert "retrieval" in payload["debug_summary"]
    assert "verification" in payload["debug_summary"]

    trace = client.get(f"/trace/{payload['trace_id']}", headers=admin_headers)
    assert trace.status_code == 200
    trace_payload = trace.json()
    assert [step["node_name"] for step in trace_payload["steps"]] == [
        "意图路由",
        "问题分解",
        "检索规划",
        "工具选择",
        "工具执行",
        "证据聚合",
        "答案生成",
        "引用校验",
    ]
    assert trace_payload["debug_summary"]["task_mode"] == "procurement_fit_review"
    assert trace_payload["debug_summary"]["intent"] == "procurement_fit_review"
    assert trace_payload["debug_summary"]["route"]["decision_source"] == "request_constraint"
    assert trace_payload["debug_summary"]["decomposition"]["sub_question_count"] >= 1
    assert trace_payload["debug_summary"]["evidence_ledger_summary"]["supported_count"] >= 1
    assert trace_payload["debug_summary"]["execution_budget"]["max_retrieval_rounds"] == 2
    assert trace_payload["debug_summary"]["generation"]["generation_source"] == "deterministic_fallback"
    assert trace_payload["debug_summary"]["workflow_transition"]["to"] == "end"
    assert trace_payload["debug_summary"]["workflow_transition"]["reason"] == "verified"
    assert trace_payload["debug_summary"]["checkpoint"] == {
        "backend": "memory",
        "durable": False,
        "fault_recovery": False,
        "in_process_history": True,
        "thread_key": "trace_id",
        "thread_id": payload["trace_id"],
    }

    checkpoints = client.get(f"/trace/{payload['trace_id']}/checkpoints", headers=admin_headers)
    assert checkpoints.status_code == 200
    checkpoint_payload = checkpoints.json()
    assert len(checkpoint_payload) >= 6
    assert checkpoint_payload[0]["checkpoint_id"]
    assert any("verification_debug" in item["updated_channels"] for item in checkpoint_payload)


def test_auto_mode_routes_legal_questions_to_contract_review(client, auth_headers):
    legal_headers = auth_headers("legal")

    response = client.post(
        "/chat/query",
        headers=legal_headers,
        json={"query": "请对比合同红线，检查责任上限和审计权条款。", "top_k": 4},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["task_mode"] == "legal_contract_review"
    assert payload["debug_summary"]["route"]["decision_source"] == "deterministic_fallback"
    assert [item["canonical_tool_name"] for item in payload["tool_calls"][:2]] == [
        "search_knowledge",
        "compare_evidence",
    ]


def test_business_cannot_use_internal_assistant_and_non_admin_cannot_search_trace(client, auth_headers):
    business_headers = auth_headers("business")
    procurement_headers = auth_headers("procurement")

    query_response = client.post(
        "/chat/query",
        headers=business_headers,
        json={"query": "哪些情况必须升级法务审批？", "top_k": 5, "task_mode": "procurement_fit_review"},
    )
    assert query_response.status_code == 403

    trace_search = client.get("/trace/search", headers=procurement_headers, params={"failed_only": True})
    assert trace_search.status_code == 403


def test_low_citation_coverage_triggers_evidence_retry(client, auth_headers, monkeypatch):
    from app.api.dependencies import get_container
    from app.schemas.common import Citation
    from app.services.retrieval.service import RetrievedChunk

    procurement_headers = auth_headers("procurement")
    admin_headers = auth_headers("admin")
    container = client.app.dependency_overrides.get(get_container, lambda: client.app.state.container)()
    retrieval_service = container.retrieval_service
    calls = {"count": 0}

    def fake_retrieve(db, *, query, user_role, top_k, plan=None):
        calls["count"] += 1
        content = (
            "无关短句"
            if calls["count"] == 1
            else "供应商主体信息、公开来源、产品服务说明、商务材料和联系人信息是准入必备材料。"
        )
        return [
            RetrievedChunk(
                chunk_id=f"c{calls['count']}",
                document_id="d1",
                document_title="采购核心-供应商准入办法.md",
                source_type="markdown",
                location="sec-1",
                content=content,
                heading="基础准入材料",
                score=1.0,
                score_breakdown={"bm25": 1.0},
            )
        ], {"call": calls["count"], "plan_top_k": (plan or {}).get("top_k")}

    monkeypatch.setattr(retrieval_service, "retrieve", fake_retrieve)
    monkeypatch.setattr(
        retrieval_service,
        "to_citations",
        lambda chunks: (
            []
            if calls["count"] == 1
            else [
                Citation(
                    document_id=chunk.document_id,
                    document_title=chunk.document_title,
                    location=chunk.location,
                    snippet=chunk.content,
                    score=chunk.score,
                )
                for chunk in chunks
            ]
        ),
    )

    response = client.post(
        "/chat/query",
        headers=procurement_headers,
        json={
            "query": "供应商准入前必须收集哪些基础材料？",
            "top_k": 2,
            "task_mode": "procurement_fit_review",
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    retry_debug = payload["debug_summary"]["evidence_retry"]
    assert calls["count"] == 2
    assert retry_debug["triggered"] is True, payload["debug_summary"]
    assert retry_debug["reason"] == "no_citations"
    assert retry_debug["retry_plan"]["top_k"] > 2
    assert payload["debug_summary"]["retrieval"]["call"] == 2
    assert any("#retry1" in item["tool_name"] for item in payload["tool_calls"])
    assert payload["debug_summary"]["workflow_transition"] == {
        "from": "citation_verifier",
        "to": "end",
        "reason": "verified",
        "retry_round": 1,
        "retry_limit": 1,
    }

    trace = client.get(f"/trace/{payload['trace_id']}", headers=admin_headers)
    assert trace.status_code == 200
    assert [step["node_name"] for step in trace.json()["steps"]] == [
        "意图路由",
        "问题分解",
        "检索规划",
        "工具选择",
        "工具执行",
        "证据聚合",
        "答案生成",
        "引用校验",
        "证据重检索",
        "工具执行",
        "证据聚合",
        "答案生成",
        "引用校验",
    ]


def test_multi_risk_request_is_decomposed_and_tracked_in_evidence_ledger(client, auth_headers):
    legal_headers = auth_headers("legal")

    response = client.post(
        "/chat/query",
        headers=legal_headers,
        json={
            "query": "请同时核验责任上限、审计权和安全事件通知，并说明是否需要升级法务。",
            "top_k": 5,
            "task_mode": "legal_contract_review",
        },
    )

    assert response.status_code == 200, response.text
    debug = response.json()["debug_summary"]
    assert len(debug["sub_questions"]) >= 3
    assert debug["decomposition"]["complex_request"] is True
    assert debug["evidence_ledger_summary"]["sub_question_count"] == len(debug["sub_questions"])
    assert all(item["citation_ids"] for item in debug["evidence_ledger"] if item["status"] == "supported")
    assert debug["budget_usage"]["retrieval_rounds"] in {1, 2}
