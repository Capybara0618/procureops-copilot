from __future__ import annotations

from types import SimpleNamespace

from app.schemas.evaluation import ProcurementBenchmarkRequest
from app.services.evaluation.procurement_benchmark import ProcurementBenchmarkService


class _FakeProjectService:
    def __init__(self) -> None:
        self.calls = 0

    def run_procurement_benchmark_review(self, db, **kwargs):
        self.calls += 1
        assessment = SimpleNamespace(analysis_tags=[], missing_materials=[])
        review = SimpleNamespace(citations=[], trace_id=f"trace-{self.calls}")
        return assessment, review


def test_procurement_benchmark_executes_all_one_hundred_cases():
    project_service = _FakeProjectService()
    service = ProcurementBenchmarkService(project_service)  # type: ignore[arg-type]

    result = service.run(None, ProcurementBenchmarkRequest(max_cases=100))  # type: ignore[arg-type]

    assert result.case_count == 100
    assert project_service.calls == 100
    assert set(result.scenario_metrics) == {
        "analysis_budget_attention",
        "analysis_capability_gap",
        "analysis_clean",
        "analysis_data_review",
        "analysis_source_identity",
    }
    assert 0.0 <= result.metrics["pass_rate"] <= 1.0


def test_procurement_benchmark_filters_scenario_and_case_limit():
    project_service = _FakeProjectService()
    service = ProcurementBenchmarkService(project_service)  # type: ignore[arg-type]

    result = service.run(
        None,  # type: ignore[arg-type]
        ProcurementBenchmarkRequest(scenario_types=["analysis_clean"], max_cases=3),
    )

    assert result.case_count == 3
    assert project_service.calls == 3
    assert set(result.scenario_metrics) == {"analysis_clean"}
