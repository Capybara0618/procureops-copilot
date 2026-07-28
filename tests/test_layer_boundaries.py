from __future__ import annotations

import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def _python_files(directory: Path) -> list[Path]:
    return sorted(path for path in directory.rglob("*.py") if "__pycache__" not in path.parts)


def test_retrieval_and_ingestion_do_not_depend_on_agent_or_project_workflow():
    forbidden = ("app.services.agent", "app.services.project")
    for directory in (APP / "services/retrieval", APP / "services/ingestion"):
        for path in _python_files(directory):
            imports = _imports(path)
            assert not any(module.startswith(forbidden) for module in imports), path


def test_agent_runtime_does_not_depend_on_business_or_evaluation_layers():
    forbidden = ("app.services.project", "app.services.evaluation")
    for path in _python_files(APP / "services/agent"):
        imports = _imports(path)
        assert not any(module.startswith(forbidden) for module in imports), path


def test_production_layers_do_not_import_evaluation_code():
    production_directories = (
        APP / "repositories",
        APP / "services/agent",
        APP / "services/ingestion",
        APP / "services/retrieval",
    )
    for directory in production_directories:
        for path in _python_files(directory):
            imports = _imports(path)
            assert not any(module.startswith("app.services.evaluation") for module in imports), path
    for path in sorted((APP / "services").glob("project*.py")):
        imports = _imports(path)
        assert not any(module.startswith("app.services.evaluation") for module in imports), path


def test_business_command_path_cannot_import_agent_runtime():
    for filename in (
        "project_application.py",
        "project_commands.py",
        "project_query.py",
        "project_stages.py",
        "project_transitions.py",
        "project_workflow.py",
        "project_workspace.py",
    ):
        imports = _imports(APP / "services" / filename)
        assert not any(module.startswith("app.services.agent") for module in imports), filename
