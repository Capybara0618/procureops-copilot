from __future__ import annotations

import ast
from pathlib import Path

from app.services.project_commands import ProjectCommandService
from app.services.project_legal_service import LegalReviewService
from app.services.project_procurement_service import ProcurementReviewService
from app.services.project_query import ProjectQueryService
from app.services.project_workspace import ProjectWorkspaceService
from app.services.project_workflow import ProjectWorkflowService
from app.services.agent.types import (
    AgentEvidenceState,
    AgentExecutionState,
    AgentPlanningState,
    AgentRequestState,
    AgentResponseState,
    AgentState,
    AgentTraceState,
)


ROOT = Path(__file__).resolve().parents[1]


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def test_transition_table_has_no_database_repository_or_agent_dependency():
    modules = imported_modules(ROOT / "app/services/project_transitions.py")
    assert not any(module.startswith("sqlalchemy") for module in modules)
    assert not any("repositories" in module for module in modules)
    assert not any(".agent" in module for module in modules)


def test_query_and_command_services_do_not_import_agent_runtime():
    for filename in (
        "project_query.py",
        "project_commands.py",
        "project_workflow.py",
        "project_review_support.py",
        "project_workspace.py",
    ):
        modules = imported_modules(ROOT / f"app/services/{filename}")
        assert not any(".agent" in module for module in modules)


def test_agent_runtime_does_not_depend_on_project_commands():
    agent_sources = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "app/services/agent").glob("*.py"))
    assert "project_commands" not in agent_sources
    assert "ProjectCommandService" not in agent_sources


def test_llm_facade_separates_transport_observation_and_citation_policies():
    llm_modules = imported_modules(ROOT / "app/services/agent/llm.py")
    llm_source = (ROOT / "app/services/agent/llm.py").read_text(encoding="utf-8")

    assert "httpx" not in llm_modules
    assert "threading" not in llm_modules
    assert "httpx.Client" not in llm_source
    assert "OpenAICompatibleGateway" in llm_source
    assert "ObservationPolicy" in llm_source
    assert "CitationVerifier" in llm_source


def test_agent_state_is_partitioned_and_contains_no_duplicate_runtime_fields():
    contracts = (
        AgentRequestState,
        AgentPlanningState,
        AgentExecutionState,
        AgentEvidenceState,
        AgentResponseState,
        AgentTraceState,
    )
    contract_fields = [set(contract.__annotations__) for contract in contracts]
    all_fields = set().union(*contract_fields)

    assert all_fields == set(AgentState.__annotations__)
    assert sum(len(fields) for fields in contract_fields) == len(all_fields)
    assert {
        "iteration_count",
        "active_investigation_id",
        "tool_call_history",
        "compressed_context",
        "retrieval_debug",
    }.isdisjoint(all_fields)


def test_domain_policies_are_pure_and_retrieval_routing_has_no_database_dependency():
    agent_policy_modules = imported_modules(ROOT / "app/services/agent/domain_policy.py")
    retrieval_policy_modules = imported_modules(ROOT / "app/services/retrieval/domain_policy.py")
    routing_modules = imported_modules(ROOT / "app/services/retrieval/routing.py")

    for modules in (agent_policy_modules, retrieval_policy_modules, routing_modules):
        assert not any(module.startswith("sqlalchemy") for module in modules)
        assert not any("repositories" in module for module in modules)
    assert "httpx" not in agent_policy_modules
    assert "httpx" not in retrieval_policy_modules


def test_facade_composes_explicit_project_services(client):
    facade = client.app.state.container.project_service
    assert isinstance(facade.commands, ProjectCommandService)
    assert isinstance(facade.query, ProjectQueryService)
    assert isinstance(facade.workflow, ProjectWorkflowService)
    assert isinstance(facade.procurement, ProcurementReviewService)
    assert isinstance(facade.legal, LegalReviewService)
    assert isinstance(facade.workspace, ProjectWorkspaceService)


def test_project_facade_does_not_inherit_agent_analysis_mixins():
    tree = ast.parse((ROOT / "app/services/project_service.py").read_text(encoding="utf-8"))
    facade = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "ProjectService")
    assert facade.bases == []


def test_project_facade_contains_no_agent_analysis_implementation():
    source = (ROOT / "app/services/project_service.py").read_text(encoding="utf-8")
    forbidden_methods = {
        "_run_procurement_agent_review",
        "_build_vendor_structured_review",
        "_compare_uploaded_legal_contracts",
        "_build_legal_structured_review",
        "_materialize_risks",
    }
    tree = ast.parse(source)
    facade = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "ProjectService")
    facade_methods = {node.name for node in facade.body if isinstance(node, ast.FunctionDef)}
    assert facade_methods.isdisjoint(forbidden_methods)


def test_public_project_api_exposes_one_canonical_path_per_business_action(client):
    paths = client.app.openapi()["paths"]

    expected_paths = {
        "/projects/{project_id}/supplier-materials/extract",
        "/projects/{project_id}/vendors/{vendor_id}/review",
        "/projects/{project_id}/vendors/{vendor_id}/select",
        "/projects/{project_id}/legal/review",
        "/projects/{project_id}/legal-decision",
        "/projects/{project_id}/sign",
    }
    removed_compatibility_paths = {
        "/projects/{project_id}/tasks",
        "/projects/{project_id}/artifacts",
        "/projects/{project_id}/procurement-agent-review",
        "/projects/{project_id}/procurement-agent-run",
        "/projects/{project_id}/return-to-procurement",
        "/projects/{project_id}/final-approve",
        "/projects/{project_id}/final-return",
    }

    assert expected_paths <= paths.keys()
    assert removed_compatibility_paths.isdisjoint(paths)


def test_frontend_and_command_services_use_canonical_project_actions():
    source_paths = (
        ROOT / "app/api/routes/projects.py",
        ROOT / "app/services/project_commands.py",
        ROOT / "app/services/project_procurement_service.py",
        ROOT / "frontend/js/pages-projects.js",
    )
    sources = "\n".join(path.read_text(encoding="utf-8") for path in source_paths)

    for canonical_action in ("select_vendor", "return_to_procurement", "sign"):
        assert f'"{canonical_action}"' in sources
    for legacy_alias in ("vendor_select", "legal_return", "sign_complete"):
        assert f'"{legacy_alias}"' not in sources
