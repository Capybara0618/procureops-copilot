from __future__ import annotations

from collections import defaultdict

from sqlalchemy.orm import Session

from app.models.entities import ProcurementProject, ProcurementStage
from app.schemas.evaluation import (
    ProcurementBenchmarkCaseResult,
    ProcurementBenchmarkRead,
    ProcurementBenchmarkRequest,
)
from app.services.evaluation.procurement_review_cases import (
    PROCUREMENT_REVIEW_EVAL_CASES,
    ProcurementReviewEvalCase,
)
from app.services.project_service import ProcurementAgentVendorDraft, ProjectService


class ProcurementBenchmarkService:
    def __init__(self, project_service: ProjectService) -> None:
        self.project_service = project_service

    def run(self, db: Session, request: ProcurementBenchmarkRequest) -> ProcurementBenchmarkRead:
        selected = self._select_cases(request)
        results = [self._run_case(db, case, top_k=request.top_k) for case in selected]
        passed_count = sum(1 for result in results if result.passed)
        scenario_groups: dict[str, list[ProcurementBenchmarkCaseResult]] = defaultdict(list)
        for result in results:
            scenario_groups[result.scenario_type].append(result)
        scenario_metrics = {scenario: self._aggregate(group) for scenario, group in sorted(scenario_groups.items())}
        return ProcurementBenchmarkRead(
            status="completed",
            case_count=len(results),
            passed_count=passed_count,
            metrics=self._aggregate(results),
            scenario_metrics=scenario_metrics,
            failure_examples=[result for result in results if not result.passed][:20],
        )

    def _select_cases(self, request: ProcurementBenchmarkRequest) -> list[ProcurementReviewEvalCase]:
        case_ids = set(request.case_ids)
        scenario_types = set(request.scenario_types)
        selected = [
            case
            for case in PROCUREMENT_REVIEW_EVAL_CASES
            if (not case_ids or case.case_id in case_ids)
            and (not scenario_types or case.scenario_type in scenario_types)
        ]
        return selected[: request.max_cases]

    def _run_case(
        self,
        db: Session,
        case: ProcurementReviewEvalCase,
        *,
        top_k: int,
    ) -> ProcurementBenchmarkCaseResult:
        project = ProcurementProject(
            id=f"benchmark-{case.case_id}",
            title=case.project.title,
            requester_name="Benchmark",
            department=case.project.department,
            category=case.project.category,
            budget_amount=case.project.budget_amount,
            currency=case.project.currency,
            summary=" ".join(
                part.strip()
                for part in (case.project.summary, case.project.business_value)
                if part.strip()
            ),
            data_scope=case.project.data_scope,
            current_stage=ProcurementStage.procurement_sourcing.value,
            current_owner_role="procurement",
        )
        vendor = case.vendor
        draft = ProcurementAgentVendorDraft(
            vendor_name=vendor.vendor_name,
            source_platform=vendor.source_platform,
            source_url=vendor.source_url,
            contact_name=vendor.contact_name,
            contact_email=vendor.contact_email,
            contact_phone=vendor.contact_phone,
            profile_summary=vendor.profile_summary,
            procurement_notes=vendor.procurement_notes,
            handles_company_data=vendor.handles_company_data,
            requires_system_integration=vendor.requires_system_integration,
            quoted_amount=vendor.quoted_amount,
        )
        assessment, review = self.project_service.run_procurement_benchmark_review(
            db,
            project=project,
            draft=draft,
            focus_points=vendor.focus_points,
            top_k=top_k,
        )
        actual_tags = set(assessment.analysis_tags)
        actual_missing = set(assessment.missing_materials)
        expected = case.expected
        required_tags = set(expected.required_analysis_tags)
        required_missing = set(expected.required_missing_materials)
        forbidden_tag_violations = sorted(actual_tags.intersection(expected.forbidden_analysis_tags))
        forbidden_missing_violations = sorted(actual_missing.intersection(expected.forbidden_missing_materials))
        required_tag_recall = self._set_recall(required_tags, actual_tags)
        required_missing_recall = self._set_recall(required_missing, actual_missing)
        cited_titles = sorted({citation.document_title for citation in review.citations})
        citation_match = not expected.acceptable_titles or bool(
            set(cited_titles).intersection(expected.acceptable_titles)
        )
        passed = (
            required_tag_recall == 1.0
            and not forbidden_tag_violations
            and required_missing_recall == 1.0
            and not forbidden_missing_violations
            and citation_match
        )
        return ProcurementBenchmarkCaseResult(
            case_id=case.case_id,
            scenario_type=case.scenario_type,
            passed=passed,
            required_tag_recall=required_tag_recall,
            forbidden_tag_violations=forbidden_tag_violations,
            required_missing_recall=required_missing_recall,
            forbidden_missing_violations=forbidden_missing_violations,
            citation_match=citation_match,
            actual_tags=sorted(actual_tags),
            actual_missing_materials=sorted(actual_missing),
            cited_titles=cited_titles,
            trace_id=review.trace_id,
        )

    @staticmethod
    def _set_recall(required: set[str], actual: set[str]) -> float:
        if not required:
            return 1.0
        return round(len(required.intersection(actual)) / len(required), 4)

    @staticmethod
    def _aggregate(results: list[ProcurementBenchmarkCaseResult]) -> dict[str, float]:
        denominator = max(len(results), 1)
        return {
            "pass_rate": round(sum(result.passed for result in results) / denominator, 4),
            "required_tag_recall": round(sum(result.required_tag_recall for result in results) / denominator, 4),
            "required_missing_recall": round(
                sum(result.required_missing_recall for result in results) / denominator,
                4,
            ),
            "citation_match_rate": round(sum(result.citation_match for result in results) / denominator, 4),
            "forbidden_tag_violation_rate": round(
                sum(bool(result.forbidden_tag_violations) for result in results) / denominator,
                4,
            ),
            "forbidden_missing_violation_rate": round(
                sum(bool(result.forbidden_missing_violations) for result in results) / denominator,
                4,
            ),
        }
