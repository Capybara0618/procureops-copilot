from __future__ import annotations


def test_readiness_and_request_observability_headers(client):
    response = client.get("/ready", headers={"X-Request-ID": "interview-demo-request"})

    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["database"] == "ready"
    assert response.headers["X-Request-ID"] == "interview-demo-request"
    assert float(response.headers["X-Process-Time-Ms"]) >= 0


def test_readiness_fails_when_configured_redis_queue_is_unavailable(client, monkeypatch):
    monkeypatch.setattr(
        client.app.state.container.task_dispatcher,
        "runtime_info",
        lambda: {
            "mode": "redis_rq",
            "durable": True,
            "queue": "indexing",
            "available": False,
            "queued_jobs": -1,
            "error": "ConnectionError",
        },
    )

    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json()["status"] == "not_ready"
    assert response.json()["database"] == "ready"
    assert response.json()["task_queue"]["available"] is False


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
        "目标识别",
        "调查规划",
        "行动选择",
        "工具执行",
        "观察评估",
        "结论生成",
        "证据校验",
    ]
    assert trace_payload["debug_summary"]["task_mode"] == "procurement_fit_review"
    assert trace_payload["debug_summary"]["intent"] == "procurement_fit_review"
    assert trace_payload["debug_summary"]["route"]["decision_source"] == "request_constraint"
    assert len(trace_payload["debug_summary"]["investigation_plan"]) >= 1
    assert trace_payload["debug_summary"]["planning"]["investigation_count"] >= 1
    assert trace_payload["debug_summary"]["evidence_ledger_summary"]["supported_count"] >= 1
    assert trace_payload["debug_summary"]["execution_budget"]["max_retrieval_rounds"] == 2
    assert trace_payload["debug_summary"]["generation"]["generation_source"] == "deterministic_fallback"
    assert trace_payload["debug_summary"]["run_outcome"]["status"] == "completed"
    assert trace_payload["debug_summary"]["run_outcome"]["reason"] == "verified"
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
    tool_names = [item["canonical_tool_name"] for item in payload["tool_calls"]]
    assert tool_names.count("search_knowledge") >= 2
    assert tool_names[-1] == "compare_evidence"
    questions = [item["question"] for item in payload["debug_summary"]["investigation_plan"]]
    assert any("责任上限" in item for item in questions)
    assert any("审计权" in item for item in questions)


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


def test_agent_stops_at_failed_tool_node_instead_of_continuing_with_partial_state(
    client,
    auth_headers,
    monkeypatch,
):
    from app.api.dependencies import get_container

    procurement_headers = auth_headers("procurement")
    admin_headers = auth_headers("admin")
    container = client.app.dependency_overrides.get(get_container, lambda: client.app.state.container)()
    monkeypatch.setattr(
        container.retrieval_service,
        "retrieve",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("retrieval unavailable")),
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
    assert payload["next_action"] == "clarify"
    assert payload["debug_summary"]["run_outcome"] == {
        "status": "failed_safe",
        "reason": "RuntimeError",
        "node": "工具执行",
    }
    trace = client.get(f"/trace/{payload['trace_id']}", headers=admin_headers)
    assert [step["node_name"] for step in trace.json()["steps"]][-1] == "工具执行"
    assert trace.json()["steps"][-1]["success"] is False


def test_missing_observation_triggers_plan_revision_and_new_action(client, auth_headers, monkeypatch):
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
        ], {
            "call": calls["count"],
            "plan_top_k": (plan or {}).get("top_k"),
            "retry_round": (plan or {}).get("retry_round", 0),
        }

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
    assert 2 <= calls["count"] <= 4
    revision_debug = payload["debug_summary"]["plan_revision"]
    assert revision_debug["count"] >= 1, payload["debug_summary"]
    assert revision_debug["history"][0]["reason"] == "observation_evidence_gap"
    assert payload["debug_summary"]["retrieval"]["call"] == calls["count"]
    assert any(int(item["debug"].get("retry_round", 0)) >= 1 for item in payload["debug_summary"]["retrieval_history"])
    assert {item["canonical_tool_name"] for item in payload["tool_calls"]} == {"search_knowledge"}
    assert payload["debug_summary"]["observations"][0]["evaluation"]["status"] == "missing"
    assert any(item["evaluation"]["status"] == "supported" for item in payload["debug_summary"]["observations"][1:])

    trace = client.get(f"/trace/{payload['trace_id']}", headers=admin_headers)
    assert trace.status_code == 200
    node_names = [step["node_name"] for step in trace.json()["steps"]]
    assert node_names[:6] == ["目标识别", "调查规划", "行动选择", "工具执行", "观察评估", "计划修订"]
    assert node_names.count("行动选择") in {calls["count"], calls["count"] + 1}
    assert node_names.count("工具执行") == calls["count"]
    assert node_names[-2:] == ["结论生成", "证据校验"]


def test_multi_risk_request_creates_dynamic_investigations_and_evidence_ledger(client, auth_headers):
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
    questions = [item["question"] for item in debug["investigation_plan"]]
    assert len(questions) == 3
    assert any("责任上限" in item for item in questions)
    assert any("审计权" in item and "安全事件" in item for item in questions)
    assert debug["evidence_ledger_summary"]["investigation_count"] == len(questions)
    assert all(
        item["citation_ids"] or item["observation_ids"]
        for item in debug["evidence_ledger"]
        if item["status"] == "supported"
    )
    assert debug["budget_usage"]["retrieval_rounds"] == 2
    assert debug["tool_calls"][-1]["canonical_tool_name"] == "compare_evidence"
