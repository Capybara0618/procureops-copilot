from __future__ import annotations

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm.exc import StaleDataError

from app.models.entities import AgentReview, ProcurementProject, TraceRecord


def make_pdf_bytes(text: str) -> bytes:
    def escape_pdf(value: str) -> str:
        return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    lines = [line for line in text.splitlines() if line.strip()] or [text]
    text_ops = " ".join(f"({escape_pdf(line)}) Tj T*" for line in lines)
    stream = f"BT /F1 12 Tf 14 TL 72 720 Td {text_ops} ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        f"<< /Length {len(stream.encode('latin-1'))} >>\nstream\n{stream}\nendstream".encode("latin-1"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    payload = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(payload))
        payload.extend(f"{index} 0 obj\n".encode("ascii"))
        payload.extend(obj)
        payload.extend(b"\nendobj\n")
    xref_offset = len(payload)
    payload.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    payload.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        payload.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    payload.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return bytes(payload)


def create_project(client, headers, **overrides):
    payload = {
        "title": "AlphaDesk SaaS Procurement",
        "category": "software",
        "budget_amount": 1200000,
        "summary": "Procure a customer support SaaS platform with customer data exposure.",
        "data_scope": "customer_data",
    }
    payload.update(overrides)
    response = client.post(
        "/projects",
        headers=headers,
        json=payload,
    )
    assert response.status_code == 200, response.text
    return get_project(client, headers, response.json()["id"])


def test_project_optimistic_lock_rejects_stale_writer(client, auth_headers):
    project = create_project(client, auth_headers("business"))
    session_factory = client.app.state.container.session_factory
    first_session = session_factory()
    stale_session = session_factory()
    try:
        first_copy = first_session.get(ProcurementProject, project["id"])
        stale_copy = stale_session.get(ProcurementProject, project["id"])
        assert first_copy is not None
        assert stale_copy is not None

        first_copy.summary = "first concurrent update"
        first_session.commit()

        stale_copy.summary = "stale concurrent update"
        with pytest.raises(StaleDataError):
            stale_session.commit()
        stale_session.rollback()
    finally:
        first_session.close()
        stale_session.close()


def get_project(client, headers, project_id):
    response = client.get(f"/projects/{project_id}/workspace", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_default_project_contract_is_compact_and_workspace_is_explicit(client, auth_headers):
    headers = auth_headers("business")
    openapi = client.get("/openapi.json").json()
    create_fields = set(openapi["components"]["schemas"]["ProjectCreate"]["properties"])
    assert create_fields == {"title", "category", "budget_amount", "summary", "data_scope"}
    summary_fields = set(openapi["components"]["schemas"]["ProjectSummaryRead"]["properties"])
    assert summary_fields == {
        "id",
        "title",
        "department",
        "vendor_name",
        "budget_amount",
        "currency",
        "current_stage",
        "risk_level",
        "status",
        "updated_at",
    }
    rejected_legacy_shape = client.post(
        "/projects",
        headers=headers,
        json={
            "title": "Legacy shape",
            "category": "software",
            "budget_amount": 1,
            "summary": "This request still tries to mix a supplier into the business application.",
            "data_scope": "none",
            "vendor_name": "Should be created during procurement",
        },
    )
    assert rejected_legacy_shape.status_code == 422

    response = client.post(
        "/projects",
        headers=headers,
        json={
            "title": "Compact project",
            "category": "software",
            "budget_amount": 100000,
            "summary": "Purchase a workflow tool for the service team.",
            "data_scope": "internal",
        },
    )
    assert response.status_code == 200, response.text
    overview = response.json()
    assert "tasks" not in overview
    assert "vendors" not in overview
    assert "decisions" not in overview
    assert set(overview) == {
        "id",
        "title",
        "current_stage",
        "status",
        "risk_level",
        "current_owner_role",
        "budget_amount",
        "currency",
        "summary",
        "data_scope",
        "selected_vendor_name",
        "blockers",
        "allowed_actions",
        "updated_at",
    }

    workspace = client.get(f"/projects/{overview['id']}/workspace", headers=headers)
    assert workspace.status_code == 200
    assert {"tasks", "vendors", "artifacts", "risks"}.issubset(workspace.json())


def complete_current_stage(client, headers, project):
    project_id = project["id"]
    current_stage = project["current_stage"]
    for task in project["tasks"]:
        if task["stage"] != current_stage or task["status"] == "done":
            continue
        response = client.patch(
            f"/projects/{project_id}/tasks/{task['id']}",
            headers=headers,
            json={"status": "done"},
        )
        assert response.status_code == 200, response.text
    for artifact in project["artifacts"]:
        if artifact["stage"] != current_stage or artifact["status"] in {"provided", "approved"}:
            continue
        response = client.patch(
            f"/projects/{project_id}/artifacts/{artifact['id']}",
            headers=headers,
            json={"status": "provided"},
        )
        assert response.status_code == 200, response.text
    return get_project(client, headers, project_id)


def upload_legal_contract_bundle(client, headers, project):
    project_id = project["id"]
    contract_text = {
        "our_procurement_contract": (
            "Our Contract\nLiability cap is 12 months. Audit rights are retained. "
            "Security incidents must be reported within 24 hours."
        ),
        "counterparty_redline_contract": (
            "Counterparty Redline\nLiability cap is limited to 3 months. Audit rights are removed. "
            "Security incident notice has no fixed deadline."
        ),
    }
    for artifact in project["artifacts"]:
        if artifact["artifact_type"] not in contract_text:
            continue
        response = client.post(
            f"/projects/{project_id}/artifacts/{artifact['id']}/upload",
            headers=headers,
            files={
                "file": (
                    f"{artifact['artifact_type']}.pdf",
                    make_pdf_bytes(contract_text[artifact["artifact_type"]]),
                    "application/pdf",
                )
            },
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        task = client.get(
            f"/projects/{project_id}/artifacts/{artifact['id']}/upload-tasks/{payload['indexing_task_id']}",
            headers=headers,
        )
        assert task.status_code == 200, task.text
        assert task.json()["status"] == "indexed"
    return get_project(client, headers, project_id)


def reach_procurement_stage(client, auth_headers):
    business_headers = auth_headers("business")
    manager_headers = auth_headers("manager")
    procurement_headers = auth_headers("procurement")

    project = create_project(client, business_headers)
    project_id = project["id"]

    response = client.post(f"/projects/{project_id}/submit", headers=business_headers, json={"reason": ""})
    assert response.status_code == 200, response.text

    project = response.json()
    assert project["current_stage"] == "manager_review"
    assert project["blocker_summary"] == []
    response = client.post(
        f"/projects/{project_id}/manager-decision",
        headers=manager_headers,
        json={"decision": "approve", "reason": "审批通过"},
    )
    assert response.status_code == 200, response.text
    project = response.json()
    assert project["current_stage"] == "procurement_sourcing"
    vendor = client.post(
        f"/projects/{project_id}/vendors",
        headers=procurement_headers,
        json={
            "vendor_name": "AlphaDesk",
            "source_platform": "官网",
            "source_url": "https://example.com/alpha-desk",
            "contact_email": "security@alpha-desk.example.com",
            "profile_summary": "Customer support SaaS candidate.",
            "procurement_notes": "Primary candidate for customer support and ticket collaboration.",
            "handles_company_data": True,
            "requires_system_integration": True,
            "data_processing_description": "DPA covers processing purpose, scope, deletion and privacy obligations.",
            "integration_description": "API data flow, least privilege and mainland China hosting region are documented.",
            "security_compliance_description": "Security questionnaire, ISO27001, encryption and 24-hour incident notification are provided.",
            "quoted_amount": 1200000,
        },
    )
    assert vendor.status_code == 200, vendor.text
    project = get_project(client, procurement_headers, project_id)
    return project, business_headers, manager_headers, procurement_headers


def test_vendor_selection_requires_current_review_or_explicit_override(client, auth_headers):
    project, _business_headers, _manager_headers, procurement_headers = reach_procurement_stage(client, auth_headers)
    project_id = project["id"]
    vendor_id = project["vendors"][0]["id"]

    blocked = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/select",
        headers=procurement_headers,
        json={"reason": "尚未执行审查。"},
    )
    assert blocked.status_code == 400, blocked.text
    assert "最新输入" in blocked.text

    overridden = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/select",
        headers=procurement_headers,
        json={"reason": "紧急采购，由采购负责人承担风险。", "override_review": True},
    )
    assert overridden.status_code == 200, overridden.text
    assert overridden.json()["current_stage"] == "legal_review"
    assert any(
        item["decision_type"] == "procurement_review_override"
        for item in overridden.json()["decisions"]
    )


def test_procurement_review_becomes_stale_when_policy_version_changes(client, auth_headers):
    project, _business_headers, _manager_headers, procurement_headers = reach_procurement_stage(client, auth_headers)
    project_id = project["id"]
    vendor_id = project["vendors"][0]["id"]

    review = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/review",
        headers=procurement_headers,
        json={"top_k": 5},
    )
    assert review.status_code == 200, review.text

    admin_headers = auth_headers("admin")
    updated_policy = client.post(
        "/knowledge/upload",
        headers=admin_headers,
        files={
            "file": (
                "采购核心-供应商准入办法.md",
                "# 供应商准入办法\n\n新版本增加持续监控与年度复核要求。".encode(),
                "text/markdown",
            )
        },
        data={"allowed_roles": "employee,procurement,admin", "tags": "sample"},
    )
    assert updated_policy.status_code == 200, updated_policy.text
    task = client.get(f"/knowledge/tasks/{updated_policy.json()['task_id']}", headers=admin_headers)
    assert task.status_code == 200, task.text
    assert task.json()["status"] == "indexed"

    stale = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/select",
        headers=procurement_headers,
        json={"reason": "尝试沿用旧制度版本的结论。"},
    )
    assert stale.status_code == 400, stale.text
    assert "最新输入" in stale.text


def test_procurement_precheck_persists_an_honest_deterministic_trace(client, auth_headers):
    project, _business_headers, _manager_headers, procurement_headers = reach_procurement_stage(
        client,
        auth_headers,
    )
    project_id = project["id"]
    incomplete_vendor = client.post(
        f"/projects/{project_id}/vendors",
        headers=procurement_headers,
        json={"vendor_name": "Incomplete Vendor"},
    )
    assert incomplete_vendor.status_code == 200, incomplete_vendor.text
    vendor_id = incomplete_vendor.json()["id"]

    review = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/review",
        headers=procurement_headers,
        json={"top_k": 5},
    )
    assert review.status_code == 200, review.text
    payload = review.json()["review"]
    assert payload["next_action"] == "collect_info"
    assert payload["trace_id"]
    assert payload["debug_summary"]["execution_mode"] == {
        "kind": "deterministic_business_gate",
        "source": "procurement_material_precheck",
        "agent_workflow_executed": False,
    }

    trace = client.get(
        f"/trace/{payload['trace_id']}",
        headers=auth_headers("admin"),
    )
    assert trace.status_code == 200, trace.text
    trace_payload = trace.json()
    assert trace_payload["final_answer"] == payload["answer"]
    with client.app.state.container.session_factory() as db:
        persisted_trace = db.get(TraceRecord, payload["trace_id"])
        agent_review = db.scalar(
            select(AgentReview).where(
                AgentReview.project_id == project_id,
                AgentReview.subject_id == vendor_id,
            )
        )
    assert persisted_trace is not None
    assert agent_review is not None
    assert agent_review.trace_id == persisted_trace.trace_id
    assert [step["node_name"] for step in trace_payload["steps"]] == ["确定性业务门禁"]


def test_withdraw_and_manager_return_keep_project_history(client, auth_headers):
    business_headers = auth_headers("business")
    manager_headers = auth_headers("manager")
    project = create_project(client, business_headers, summary="")
    project_id = project["id"]
    assert project["current_stage"] == "business_draft"
    assert project["draft_editable"] is True
    assert project["vendors"] == []
    assert project["application_form_ready"] is False
    assert any(item["key"] == "summary" and item["checked"] is False for item in project["application_checks"])

    update_response = client.patch(
        f"/projects/{project_id}",
        headers=business_headers,
        json={
            "title": "AlphaDesk SaaS Procurement Updated",
            "budget_amount": 1500000,
            "summary": "Updated summary for draft editing.",
        },
    )
    assert update_response.status_code == 200, update_response.text
    updated_project = update_response.json()
    assert updated_project["title"] == "AlphaDesk SaaS Procurement Updated"
    assert updated_project["budget_amount"] == 1500000
    assert updated_project["summary"] == "Updated summary for draft editing."
    assert updated_project["application_form_ready"] is True
    assert all(item["checked"] for item in updated_project["application_checks"])
    current_task = next(
        task
        for task in updated_project["tasks"]
        if task["stage"] == "business_draft" and task["title"] == "填写并确认采购申请表"
    )
    current_artifact = next(
        artifact
        for artifact in updated_project["artifacts"]
        if artifact["stage"] == "business_draft" and artifact["artifact_type"] == "procurement_application_form"
    )
    assert current_task["status"] == "done"
    assert current_artifact["status"] == "provided"

    blocked_submit = client.post(f"/projects/{project_id}/submit", headers=business_headers, json={"reason": ""})
    assert blocked_submit.status_code == 200, blocked_submit.text
    project = blocked_submit.json()
    assert project["current_stage"] == "manager_review"

    withdrawn = client.post(
        f"/projects/{project_id}/withdraw",
        headers=business_headers,
        json={"reason": "发现申请信息填写错误"},
    )
    assert withdrawn.status_code == 200, withdrawn.text
    project = withdrawn.json()
    assert project["current_stage"] == "business_draft"
    assert project["id"] == project_id

    resubmitted = client.post(f"/projects/{project_id}/submit", headers=business_headers, json={"reason": ""})
    assert resubmitted.status_code == 200, resubmitted.text
    returned = client.post(
        f"/projects/{project_id}/manager-decision",
        headers=manager_headers,
        json={"decision": "return", "reason": "预算依据不足"},
    )
    assert returned.status_code == 200, returned.text
    project = returned.json()
    assert project["current_stage"] == "business_draft"

    timeline = client.get(f"/projects/{project_id}/timeline", headers=business_headers)
    assert timeline.status_code == 200, timeline.text
    items = timeline.json()
    assert any(item["kind"] == "stage" and "withdraw" in item["title"] for item in items)
    assert any(item["kind"] == "decision" and "manager_review" in item["title"] for item in items)


def test_multi_vendor_review_and_legal_return_to_procurement(client, auth_headers):
    project, _business_headers, _manager_headers, procurement_headers = reach_procurement_stage(client, auth_headers)
    legal_headers = auth_headers("legal")
    admin_headers = auth_headers("admin")
    project_id = project["id"]

    create_vendor_response = client.post(
        f"/projects/{project_id}/vendors",
        headers=procurement_headers,
        json={
            "vendor_name": "ServiceNova",
            "source_platform": "企查查",
            "source_url": "https://example.com/service-nova",
            "contact_email": "security@service-nova.example.com",
            "profile_summary": "候选供应商二",
            "procurement_notes": "作为备选方案；提供企业 SaaS 服务，不处理公司数据，也不接入内部系统。",
            "security_compliance_description": "已提供基础安全控制和事件响应说明。",
            "quoted_amount": 500000,
        },
    )
    assert create_vendor_response.status_code == 200, create_vendor_response.text

    project = get_project(client, procurement_headers, project_id)
    assert len(project["vendors"]) >= 2
    vendor_id = project["vendors"][1]["id"]

    review_response = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/review",
        headers=procurement_headers,
        json={
            "focus_points": "重点判断供应商准入材料是否完整。",
            "top_k": 5,
        },
    )
    assert review_response.status_code == 200, review_response.text
    review_payload = review_response.json()
    assert review_payload["vendor"]["ai_review_trace_id"]
    assert review_payload["project"]["current_stage"] == "procurement_sourcing"
    assert review_payload["assessment"]["review_kind"] == "procurement_agent_review"
    assert review_payload["assessment"]["check_items"]
    assert review_payload["vendor"]["structured_review"]["review_kind"] == "procurement_agent_review"
    assert review_payload["review"]["debug_summary"]["investigation_plan"]
    assert any(
        call.get("canonical_tool_name") == "search_knowledge"
        for call in review_payload["review"]["tool_calls"]
    ), review_payload["review"]["tool_calls"]
    assert review_payload["review"]["debug_summary"]["supplier_dossier"]["vendor_name"] == "ServiceNova"
    procurement_trace = client.get(
        f"/trace/{review_payload['review']['trace_id']}",
        headers=admin_headers,
    )
    assert procurement_trace.status_code == 200, procurement_trace.text
    procurement_trace_payload = procurement_trace.json()
    assert procurement_trace_payload["final_answer"] == review_payload["review"]["answer"]
    assert procurement_trace_payload["next_action"] == review_payload["review"]["next_action"]
    assert procurement_trace_payload["debug_summary"]["response_enrichment"]["source"] == (
        "procurement_project_review"
    )
    assert procurement_trace_payload["steps"][-1]["node_name"] == "项目响应同步"
    procurement_session = client.get(
        f"/chat/sessions/{review_payload['review']['session_id']}",
        headers=procurement_headers,
    )
    assert procurement_session.status_code == 200, procurement_session.text
    procurement_message = next(
        item
        for item in reversed(procurement_session.json()["messages"])
        if item["trace_id"] == review_payload["review"]["trace_id"] and item["role"] == "assistant"
    )
    assert procurement_message["content"] == review_payload["review"]["answer"]
    assert procurement_message["citations"] == review_payload["review"]["citations"]

    project = complete_current_stage(client, procurement_headers, get_project(client, procurement_headers, project_id))
    select_response = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/select",
        headers=procurement_headers,
        json={"reason": "综合比选后最优"},
    )
    assert select_response.status_code == 200, select_response.text
    project = select_response.json()
    assert project["current_stage"] == "legal_review"
    assert project["selected_vendor_id"] == vendor_id
    assert project["stages"][-1]["action"] == "select_vendor"
    assert project["legal_handoff"]["our_contract_status"] == "missing"
    assert project["legal_handoff"]["counterparty_contract_status"] == "missing"

    blocked_legal_review = client.post(
        f"/projects/{project_id}/legal/review",
        headers=legal_headers,
        json={"top_k": 5},
    )
    assert blocked_legal_review.status_code == 400
    assert "我方采购合同" in blocked_legal_review.text

    project = get_project(client, legal_headers, project_id)
    legal_artifacts = [artifact for artifact in project["artifacts"] if artifact["stage"] == "legal_review"]
    our_contract = next(
        artifact for artifact in legal_artifacts if artifact["artifact_type"] == "our_procurement_contract"
    )
    redline_contract = next(
        artifact for artifact in legal_artifacts if artifact["artifact_type"] == "counterparty_redline_contract"
    )
    markdown_upload = client.post(
        f"/projects/{project_id}/artifacts/{our_contract['id']}/upload",
        headers=legal_headers,
        files={
            "file": ("our-procurement-contract.md", b"# Our Contract\n\nLiability cap is 12 months.\n", "text/markdown")
        },
    )
    assert markdown_upload.status_code == 400
    assert ".pdf" in markdown_upload.text

    first_upload = client.post(
        f"/projects/{project_id}/artifacts/{our_contract['id']}/upload",
        headers=legal_headers,
        files={
            "file": (
                "our-procurement-contract.pdf",
                make_pdf_bytes("Our Contract\nLiability cap is 12 months."),
                "application/pdf",
            )
        },
    )
    assert first_upload.status_code == 200, first_upload.text
    first_upload_payload = first_upload.json()
    assert first_upload_payload["status"] in {"uploaded", "provided"}
    assert first_upload_payload["document_id"]
    assert first_upload_payload["indexing_task_id"]
    first_task = client.get(
        f"/projects/{project_id}/artifacts/{our_contract['id']}/upload-tasks/{first_upload_payload['indexing_task_id']}",
        headers=legal_headers,
    )
    assert first_task.status_code == 200, first_task.text
    assert first_task.json()["status"] == "indexed"
    assert "our-procurement-contract.pdf" in first_upload_payload["notes"]
    project = get_project(client, legal_headers, project_id)
    our_contract = next(artifact for artifact in project["artifacts"] if artifact["id"] == our_contract["id"])
    assert our_contract["status"] == "provided"
    preview_response = client.get(
        f"/projects/{project_id}/artifacts/{our_contract['id']}/preview",
        headers=legal_headers,
    )
    assert preview_response.status_code == 200, preview_response.text
    assert "Liability cap is 12 months" in preview_response.json()["text_content"]

    blocked_legal_review = client.post(
        f"/projects/{project_id}/legal/review",
        headers=legal_headers,
        json={"top_k": 5},
    )
    assert blocked_legal_review.status_code == 400
    assert "对方修改后的采购合同" in blocked_legal_review.text

    second_upload = client.post(
        f"/projects/{project_id}/artifacts/{redline_contract['id']}/upload",
        headers=legal_headers,
        files={
            "file": (
                "counterparty-redline-contract.pdf",
                make_pdf_bytes(
                    "Counterparty Redline\nLiability cap is limited to 3 months and audit rights are removed."
                ),
                "application/pdf",
            )
        },
    )
    assert second_upload.status_code == 200, second_upload.text
    second_upload_payload = second_upload.json()
    assert second_upload_payload["status"] in {"uploaded", "provided"}
    assert second_upload_payload["document_id"]
    assert second_upload_payload["indexing_task_id"]
    second_task = client.get(
        f"/projects/{project_id}/artifacts/{redline_contract['id']}/upload-tasks/{second_upload_payload['indexing_task_id']}",
        headers=legal_headers,
    )
    assert second_task.status_code == 200, second_task.text
    assert second_task.json()["status"] == "indexed"
    assert "counterparty-redline-contract.pdf" in second_upload_payload["notes"]
    project = get_project(client, legal_headers, project_id)
    redline_contract = next(artifact for artifact in project["artifacts"] if artifact["id"] == redline_contract["id"])
    assert redline_contract["status"] == "provided"
    redline_preview = client.get(
        f"/projects/{project_id}/artifacts/{redline_contract['id']}/preview",
        headers=legal_headers,
    )
    assert redline_preview.status_code == 200, redline_preview.text
    assert "audit rights are removed" in redline_preview.json()["text_content"]

    refreshed_project = get_project(client, legal_headers, project_id)
    refreshed_our_contract = next(
        artifact for artifact in refreshed_project["artifacts"] if artifact["id"] == our_contract["id"]
    )
    refreshed_redline_contract = next(
        artifact for artifact in refreshed_project["artifacts"] if artifact["id"] == redline_contract["id"]
    )
    assert refreshed_our_contract["document_id"]
    assert refreshed_redline_contract["document_id"]

    for artifact in refreshed_project["artifacts"]:
        if artifact["stage"] != "legal_review" or artifact["id"] in {our_contract["id"], redline_contract["id"]}:
            continue
        response = client.patch(
            f"/projects/{project_id}/artifacts/{artifact['id']}",
            headers=legal_headers,
            json={"status": "provided"},
        )
        assert response.status_code == 200, response.text

    legal_review = client.post(
        f"/projects/{project_id}/legal/review",
        headers=legal_headers,
        json={"top_k": 5},
    )
    assert legal_review.status_code == 200, legal_review.text
    legal_payload = legal_review.json()
    assert legal_payload["review"]["trace_id"]
    assert legal_payload["assessment"]["review_kind"] == "legal_contract_review"
    assert legal_payload["assessment"]["risk_level"] in {"low", "medium", "high"}
    assert legal_payload["assessment"]["decision_suggestion"] in {"approve", "return"}
    assert "clause_gaps" in legal_payload["assessment"]
    assert "evidence" in legal_payload["assessment"]
    assert legal_payload["project"]["latest_legal_review"]["review_kind"] == "legal_contract_review"
    legal_trace = client.get(
        f"/trace/{legal_payload['review']['trace_id']}",
        headers=admin_headers,
    )
    assert legal_trace.status_code == 200, legal_trace.text
    legal_trace_payload = legal_trace.json()
    assert legal_trace_payload["final_answer"] == legal_payload["review"]["answer"]
    assert legal_trace_payload["next_action"] == legal_payload["review"]["next_action"]
    assert legal_trace_payload["debug_summary"]["response_enrichment"]["source"] == (
        "legal_project_review"
    )
    assert legal_trace_payload["steps"][-1]["node_name"] == "项目响应同步"
    legal_session = client.get(
        f"/chat/sessions/{legal_payload['review']['session_id']}",
        headers=legal_headers,
    )
    assert legal_session.status_code == 200, legal_session.text
    legal_message = next(
        item
        for item in reversed(legal_session.json()["messages"])
        if item["trace_id"] == legal_payload["review"]["trace_id"] and item["role"] == "assistant"
    )
    assert legal_message["content"] == legal_payload["review"]["answer"]
    assert legal_message["citations"] == legal_payload["review"]["citations"]

    returned = client.post(
        f"/projects/{project_id}/legal-decision",
        headers=legal_headers,
        json={"decision": "return", "reason": "合同核心条款被弱化"},
    )
    assert returned.status_code == 200, returned.text

    project = get_project(client, procurement_headers, project_id)
    assert project["current_stage"] == "procurement_sourcing"
    assert project["selected_vendor_id"] == ""
    assert project["stages"][-1]["action"] == "return_to_procurement"
    rejected_vendor = next(vendor for vendor in project["vendors"] if vendor["id"] == vendor_id)
    assert rejected_vendor["status"] == "legal_rejected"


def test_legal_workspace_read_does_not_repair_or_commit_missing_artifacts(client, auth_headers):
    project, _business_headers, _manager_headers, procurement_headers = reach_procurement_stage(client, auth_headers)
    legal_headers = auth_headers("legal")
    project_id = project["id"]

    create_vendor_response = client.post(
        f"/projects/{project_id}/vendors",
        headers=procurement_headers,
        json={
            "vendor_name": "晨帆协作软件有限公司",
            "source_platform": "官网",
            "source_url": "https://example.com/morning-sail",
            "profile_summary": "团队协作软件服务商。",
            "procurement_notes": "用于验证查询路径不会修复或提交缺失合同卡片。",
        },
    )
    assert create_vendor_response.status_code == 200, create_vendor_response.text

    project = get_project(client, procurement_headers, project_id)
    vendor_id = project["vendors"][-1]["id"]

    review_response = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/review",
        headers=procurement_headers,
        json={"query": "请完成一轮供应商审查。", "top_k": 5},
    )
    assert review_response.status_code == 200, review_response.text

    select_response = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/select",
        headers=procurement_headers,
        json={"reason": "仅测试严格只读查询，显式覆盖采购结论。", "override_review": True},
    )
    assert select_response.status_code == 200, select_response.text

    with client.app.state.container.session_factory() as db:
        from app.models.entities import ProcurementStage, ProjectArtifact

        db.execute(
            delete(ProjectArtifact).where(
                ProjectArtifact.project_id == project_id,
                ProjectArtifact.stage == ProcurementStage.legal_review.value,
                ProjectArtifact.artifact_type.in_(["our_procurement_contract", "counterparty_redline_contract"]),
            )
        )
        db.commit()

    project_after_read = get_project(client, legal_headers, project_id)
    legal_artifacts = [
        artifact
        for artifact in project_after_read["artifacts"]
        if artifact["stage"] == "legal_review"
    ]
    artifact_types = {artifact["artifact_type"] for artifact in legal_artifacts}
    assert "our_procurement_contract" not in artifact_types
    assert "counterparty_redline_contract" not in artifact_types

    with client.app.state.container.session_factory() as db:
        remaining = list(
            db.scalars(
                select(ProjectArtifact).where(
                    ProjectArtifact.project_id == project_id,
                    ProjectArtifact.stage == ProcurementStage.legal_review.value,
                    ProjectArtifact.artifact_type.in_(
                        ["our_procurement_contract", "counterparty_redline_contract"]
                    ),
                )
            )
        )
    assert remaining == []


def test_procurement_material_upload_can_extract_vendor_draft(client, auth_headers):
    project, _business_headers, _manager_headers, procurement_headers = reach_procurement_stage(client, auth_headers)
    project_id = project["id"]

    extract_response = client.post(
        f"/projects/{project_id}/supplier-materials/extract",
        headers=procurement_headers,
        files=[
            (
                "files",
                (
                    "vendor_profile.md",
                    "# 供应商名称：DataBridge Cloud\n\nDataBridge Cloud 提供客服数据分析、工单协同与报表能力，适合 SaaS 交付。\n官网：https://vendors.example.com/databridge\n",
                    "text/markdown",
                ),
            ),
            (
                "files",
                (
                    "vendor_quote.txt",
                    "本次报价覆盖 120 个坐席和报表模块，支持客户数据处理与接口对接。建议采购先完成准入审查。",
                    "text/plain",
                ),
            ),
        ],
    )
    assert extract_response.status_code == 200, extract_response.text
    payload = extract_response.json()
    assert payload["vendor_draft"]["vendor_name"] == "DataBridge Cloud"
    assert payload["vendor_draft"]["source_url"] == "https://vendors.example.com/databridge"
    assert payload["vendor_draft"]["profile_summary"]
    assert len(payload["extracted_materials"]) == 2


def test_legal_approval_requires_current_agent_review(client, auth_headers):
    project, _business_headers, _manager_headers, procurement_headers = reach_procurement_stage(client, auth_headers)
    legal_headers = auth_headers("legal")
    project_id = project["id"]
    vendor_id = project["vendors"][0]["id"]

    select_response = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/select",
        headers=procurement_headers,
        json={"reason": "验证法务新鲜度门禁。", "override_review": True},
    )
    assert select_response.status_code == 200, select_response.text

    # A status-only update cannot substitute for uploaded/indexed contracts or
    # an Agent review tied to their current versions.
    project = complete_current_stage(client, legal_headers, select_response.json())
    legal_approve = client.post(
        f"/projects/{project_id}/legal-decision",
        headers=legal_headers,
        json={"decision": "approve", "reason": "条款可接受"},
    )
    assert legal_approve.status_code == 400, legal_approve.text
    assert "法务 Agent 审查" in legal_approve.text


def test_signing_cancel_flow_preserves_latest_legal_review(client, auth_headers):
    project, _business_headers, _manager_headers, procurement_headers = reach_procurement_stage(client, auth_headers)
    legal_headers = auth_headers("legal")
    admin_headers = auth_headers("admin")
    project_id = project["id"]
    vendor_id = project["vendors"][0]["id"]

    procurement_review = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/review",
        headers=procurement_headers,
        json={"top_k": 5},
    )
    assert procurement_review.status_code == 200, procurement_review.text
    select_response = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/select",
        headers=procurement_headers,
        json={"reason": "进入法务"},
    )
    assert select_response.status_code == 200, select_response.text

    project = upload_legal_contract_bundle(client, legal_headers, select_response.json())
    legal_review = client.post(
        f"/projects/{project_id}/legal/review",
        headers=legal_headers,
        json={"top_k": 5},
    )
    assert legal_review.status_code == 200, legal_review.text
    assert legal_review.json()["assessment"]["review_kind"] == "legal_contract_review"
    assert legal_review.json()["assessment"]["risk_level"] in {"low", "medium", "high"}
    assert legal_review.json()["assessment"]["decision_suggestion"] in {"approve", "return"}

    legal_approve = client.post(
        f"/projects/{project_id}/legal-decision",
        headers=legal_headers,
        json={"decision": "approve", "reason": "条款可接受"},
    )
    assert legal_approve.status_code == 200, legal_approve.text
    project = complete_current_stage(client, admin_headers, legal_approve.json())
    assert project["latest_legal_review"]["review_kind"] == "legal_contract_review"
    assert project["latest_legal_review"]["decision_suggestion"] in {"approve", "return"}
    assert project["current_stage"] == "signing"
    assert project["selected_vendor_id"] == vendor_id

    cancel_response = client.post(
        f"/projects/{project_id}/cancel",
        headers=admin_headers,
        json={"reason": "项目预算冻结，取消"},
    )
    assert cancel_response.status_code == 200, cancel_response.text
    cancelled_project = cancel_response.json()
    assert cancelled_project["status"] == "cancelled"
    assert cancelled_project["allowed_actions"] == []


def test_signing_completion_records_the_canonical_action(client, auth_headers):
    project, _business_headers, _manager_headers, procurement_headers = reach_procurement_stage(client, auth_headers)
    legal_headers = auth_headers("legal")
    admin_headers = auth_headers("admin")
    project_id = project["id"]
    vendor_id = project["vendors"][0]["id"]

    procurement_review = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/review",
        headers=procurement_headers,
        json={"top_k": 5},
    )
    assert procurement_review.status_code == 200, procurement_review.text
    selected = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/select",
        headers=procurement_headers,
        json={"reason": "进入法务"},
    )
    assert selected.status_code == 200, selected.text

    project = upload_legal_contract_bundle(client, legal_headers, selected.json())
    legal_review = client.post(
        f"/projects/{project_id}/legal/review",
        headers=legal_headers,
        json={"top_k": 5},
    )
    assert legal_review.status_code == 200, legal_review.text
    legal_approve = client.post(
        f"/projects/{project_id}/legal-decision",
        headers=legal_headers,
        json={"decision": "approve", "reason": "条款可接受"},
    )
    assert legal_approve.status_code == 200, legal_approve.text

    project = complete_current_stage(client, admin_headers, legal_approve.json())
    signed = client.post(
        f"/projects/{project_id}/sign",
        headers=admin_headers,
        json={"reason": "签署归档完成"},
    )
    assert signed.status_code == 200, signed.text
    completed = signed.json()
    assert completed["current_stage"] == "completed"
    assert completed["stages"][-1]["action"] == "sign"


def test_legal_review_becomes_stale_after_contract_reupload(client, auth_headers):
    project, _business_headers, _manager_headers, procurement_headers = reach_procurement_stage(client, auth_headers)
    legal_headers = auth_headers("legal")
    project_id = project["id"]
    vendor_id = project["vendors"][0]["id"]

    procurement_review = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/review",
        headers=procurement_headers,
        json={"top_k": 5},
    )
    assert procurement_review.status_code == 200, procurement_review.text
    selected = client.post(
        f"/projects/{project_id}/vendors/{vendor_id}/select",
        headers=procurement_headers,
        json={"reason": "进入法务审查。"},
    )
    assert selected.status_code == 200, selected.text

    project = upload_legal_contract_bundle(client, legal_headers, selected.json())
    legal_review = client.post(
        f"/projects/{project_id}/legal/review",
        headers=legal_headers,
        json={"top_k": 5},
    )
    assert legal_review.status_code == 200, legal_review.text

    redline = next(
        artifact
        for artifact in project["artifacts"]
        if artifact["artifact_type"] == "counterparty_redline_contract"
    )
    replacement = client.post(
        f"/projects/{project_id}/artifacts/{redline['id']}/upload",
        headers=legal_headers,
        files={
            "file": (
                "counterparty_redline_contract.pdf",
                make_pdf_bytes(
                    "Counterparty Redline v2\nLiability is now capped at one month and all audit rights are removed."
                ),
                "application/pdf",
            )
        },
    )
    assert replacement.status_code == 200, replacement.text
    task = client.get(
        f"/projects/{project_id}/artifacts/{redline['id']}/upload-tasks/{replacement.json()['indexing_task_id']}",
        headers=legal_headers,
    )
    assert task.status_code == 200, task.text
    assert task.json()["status"] == "indexed"

    stale_approval = client.post(
        f"/projects/{project_id}/legal-decision",
        headers=legal_headers,
        json={"decision": "approve", "reason": "尝试沿用旧合同审查。"},
    )
    assert stale_approval.status_code == 400, stale_approval.text
    assert "合同版本" in stale_approval.text
