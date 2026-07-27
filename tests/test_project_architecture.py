from __future__ import annotations

import ast
from pathlib import Path

from app.services.project_commands import ProjectCommandService
from app.services.project_legal_service import LegalReviewService
from app.services.project_procurement_service import ProcurementReviewService
from app.services.project_query import ProjectQueryService
from app.services.project_workspace import ProjectWorkspaceService
from app.services.project_workflow import ProjectWorkflowService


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
