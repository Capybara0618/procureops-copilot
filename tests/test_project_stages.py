from __future__ import annotations

from app.models.entities import ProcurementStage
from app.services.project_stages import (
    PUBLIC_STAGE_DEFINITIONS,
    PUBLIC_STAGE_ORDER,
    allowed_actions_for,
    get_stage_definition,
)


EXPECTED_PUBLIC_FLOW = (
    "business_draft",
    "manager_review",
    "procurement_sourcing",
    "legal_review",
    "signing",
    "completed",
)


def create_compact_project(client, headers) -> dict:
    response = client.post(
        "/projects",
        headers=headers,
        json={
            "title": "Stage boundary test",
            "category": "software",
            "budget_amount": 200000,
            "summary": "Purchase a support workflow platform for the service department.",
            "data_scope": "internal",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_stage_catalog_is_complete_linear_and_hides_legacy_stage():
    assert PUBLIC_STAGE_ORDER == EXPECTED_PUBLIC_FLOW
    assert tuple(definition.key for definition in PUBLIC_STAGE_DEFINITIONS) == EXPECTED_PUBLIC_FLOW

    for index, definition in enumerate(PUBLIC_STAGE_DEFINITIONS):
        assert definition.label
        assert definition.owner_role
        assert definition.purpose
        assert definition.inputs
        assert definition.activities
        assert definition.agent_responsibility
        assert definition.human_decision
        assert definition.exit_criteria
        assert definition.output
        expected_next = PUBLIC_STAGE_DEFINITIONS[index + 1].stage if index + 1 < len(PUBLIC_STAGE_DEFINITIONS) else None
        assert definition.next_stage == expected_next

    legacy = get_stage_definition(ProcurementStage.final_approval.value)
    assert legacy.legacy is True
    assert legacy.public is False
    assert legacy.stage.value not in PUBLIC_STAGE_ORDER


def test_stage_permissions_come_from_the_same_catalog():
    assert allowed_actions_for("business_draft", "business") == ["update", "submit", "cancel"]
    assert allowed_actions_for("business_draft", "manager") == []
    assert allowed_actions_for("manager_review", "business") == ["withdraw"]
    assert allowed_actions_for("manager_review", "manager") == [
        "manager_approve",
        "manager_return",
        "cancel",
    ]
    assert allowed_actions_for("procurement_sourcing", "procurement") == [
        "add_vendor",
        "review_vendor",
        "select_vendor",
        "cancel",
    ]
    assert allowed_actions_for("legal_review", "legal") == [
        "review_legal",
        "legal_approve",
        "return_to_procurement",
        "cancel",
    ]
    assert allowed_actions_for("signing", "admin") == ["sign", "cancel"]
    assert allowed_actions_for("completed", "admin") == []


def test_stage_catalog_and_project_context_are_explicit_api_contracts(client, auth_headers):
    business_headers = auth_headers("business")
    manager_headers = auth_headers("manager")

    catalog_response = client.get("/projects/stages", headers=business_headers)
    assert catalog_response.status_code == 200
    catalog = catalog_response.json()
    assert [item["key"] for item in catalog] == list(EXPECTED_PUBLIC_FLOW)
    assert "final_approval" not in {item["key"] for item in catalog}
    assert set(catalog[0]) == {
        "key",
        "label",
        "owner_role",
        "purpose",
        "inputs",
        "activities",
        "agent_responsibility",
        "human_decision",
        "exit_criteria",
        "output",
        "next_stage",
        "legacy",
        "terminal",
    }

    project = create_compact_project(client, business_headers)
    context_response = client.get(
        f"/projects/{project['id']}/stage-context",
        headers=business_headers,
    )
    assert context_response.status_code == 200, context_response.text
    context = context_response.json()
    assert context["current"]["key"] == "business_draft"
    assert context["current"]["owner_role"] == "business"
    assert context["progress_index"] == 0
    assert context["allowed_actions"] == ["update", "submit", "cancel"]
    assert context["readiness"]["ready_to_advance"] is True

    submitted = client.post(
        f"/projects/{project['id']}/submit",
        headers=business_headers,
        json={"reason": ""},
    )
    assert submitted.status_code == 200, submitted.text

    manager_context_response = client.get(
        f"/projects/{project['id']}/stage-context",
        headers=manager_headers,
    )
    assert manager_context_response.status_code == 200, manager_context_response.text
    manager_context = manager_context_response.json()
    assert manager_context["current"]["key"] == "manager_review"
    assert manager_context["current"]["owner_role"] == "manager"
    assert manager_context["progress_index"] == 1
    assert manager_context["allowed_actions"] == [
        "manager_approve",
        "manager_return",
        "cancel",
    ]
    assert manager_context["readiness"]["ready_to_advance"] is True


def test_stage_context_respects_project_visibility(client, auth_headers):
    project = create_compact_project(client, auth_headers("business"))
    response = client.get(
        f"/projects/{project['id']}/stage-context",
        headers=auth_headers("procurement"),
    )
    assert response.status_code == 403
