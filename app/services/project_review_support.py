from __future__ import annotations

import json
import re
import uuid

from sqlalchemy.orm import Session

from app.models.entities import (
    ProcurementProject,
    ProjectArtifact,
    ProjectRisk,
    VendorCandidate,
)
from app.repositories.project_repository import ProjectRepository
from app.schemas.common import ToolCallRead
from app.schemas.project import (
    ProjectDecisionRead,
    StructuredEvidenceRead,
    StructuredReviewRead,
    VendorCandidateRead,
)
from app.services.project_workflow import ProjectWorkflowService


class ProjectReviewSupport:
    def __init__(
        self,
        *,
        repository: ProjectRepository,
        workflow: ProjectWorkflowService | None = None,
    ) -> None:
        self.repository = repository
        self._workflow = workflow

    def bind_workflow(self, workflow: ProjectWorkflowService) -> None:
        self._workflow = workflow

    @property
    def workflow(self) -> ProjectWorkflowService:
        if self._workflow is None:
            raise RuntimeError("Project review workflow port has not been bound.")
        return self._workflow

    @staticmethod
    def _ensure_review_trace_id(review) -> None:
        if not review.trace_id:
            review.trace_id = uuid.uuid4().hex

    @staticmethod
    def _structured_review_from_json(raw_json: str) -> StructuredReviewRead | None:
        if not raw_json:
            return None
        try:
            payload = json.loads(raw_json)
        except (TypeError, json.JSONDecodeError):
            return None
        try:
            return StructuredReviewRead.model_validate(payload)
        except Exception:
            return None

    @staticmethod
    def _extract_risk_flags(review) -> list[str]:
        debug_summary = review.debug_summary or {}
        risk_flags = list(debug_summary.get("risk_flags", []))
        comparison_view = debug_summary.get("comparison_view")
        if isinstance(comparison_view, dict):
            risk_flags.extend(comparison_view.get("risk_flags", []))
        if not risk_flags and review.next_action != "answer":
            risk_flags.append("manual_follow_up_required")
        return list(dict.fromkeys(str(flag) for flag in risk_flags))

    @staticmethod
    def _build_evidence_items(review) -> list[StructuredEvidenceRead]:
        return [
            StructuredEvidenceRead(
                document_title=citation.document_title,
                location=citation.location,
                snippet=citation.snippet,
            )
            for citation in list(review.citations or [])[:4]
        ]

    @staticmethod
    def _vendor_open_questions(
        project: ProcurementProject,
        vendor: VendorCandidate,
        review,
    ) -> list[str]:
        questions: list[str] = []
        if not vendor.source_url:
            questions.append("补充供应商官网或第三方平台链接。")
        if not vendor.profile_summary:
            questions.append("补充供应商业务能力与准入资料摘要。")
        if project.data_scope != "none":
            questions.append("补充供应商数据处理、存储与安全事件响应说明。")
        if review.next_action != "answer":
            questions.append("当前证据不足，建议继续收集公开信息或准入材料。")
        return questions[:4]

    @staticmethod
    def _vendor_contact_summary(vendor: VendorCandidate) -> str:
        contact_bits = [
            f"Contact: {vendor.contact_name}" if (vendor.contact_name or "").strip() else "",
            f"Email: {vendor.contact_email}" if (vendor.contact_email or "").strip() else "",
            f"Phone: {vendor.contact_phone}" if (vendor.contact_phone or "").strip() else "",
            f"Public source: {vendor.source_url}" if (vendor.source_url or "").strip() else "",
        ]
        summary = "; ".join(item for item in contact_bits if item)
        return (
            summary
            or "No direct contact details were captured yet. "
            "Legal can use the public source as the initial contact path."
        )

    @staticmethod
    def _build_tool_call_read(
        *,
        tool_name: str,
        purpose: str,
        status: str,
        input_summary: str,
        output_summary: str,
    ) -> ToolCallRead:
        return ToolCallRead(
            tool_name=tool_name,
            purpose=purpose,
            status=status,
            input_summary=input_summary,
            output_summary=output_summary,
        )

    def _require_project(self, db: Session, project_id: str) -> ProcurementProject:
        return self.workflow.require_project(db, project_id)

    def _require_vendor(self, db: Session, project_id: str, vendor_id: str) -> VendorCandidate:
        return self.workflow.require_vendor(db, project_id, vendor_id)

    def _require_selected_vendor(self, db: Session, project: ProcurementProject) -> VendorCandidate:
        return self.workflow.require_selected_vendor(db, project)

    def _has_stage_artifact(
        self,
        artifacts: list[ProjectArtifact],
        stage: str,
        artifact_type: str | tuple[str, ...],
        linked_vendor_id: str,
    ) -> bool:
        return self.workflow.has_stage_artifact(artifacts, stage, artifact_type, linked_vendor_id)

    def _materialize_risks(
        self, db: Session, project: ProcurementProject, review, *, linked_vendor_id: str
    ) -> list[ProjectRisk]:
        debug_summary = review.debug_summary or {}
        risk_flags = list(debug_summary.get("risk_flags", []))
        comparison_view = debug_summary.get("comparison_view")
        if isinstance(comparison_view, dict):
            risk_flags.extend(comparison_view.get("risk_flags", []))
        if not risk_flags and review.next_action != "answer":
            risk_flags.append("manual_follow_up_required")
        risks: list[ProjectRisk] = []
        for flag in dict.fromkeys(risk_flags):
            risks.append(
                self.repository.create_risk(
                    db,
                    project_id=project.id,
                    linked_vendor_id=linked_vendor_id,
                    stage=project.current_stage,
                    risk_type=str(flag),
                    severity=self._risk_severity_from_flag(str(flag)),
                    summary=self._risk_summary_from_flag(str(flag)),
                    status="open",
                    trace_id=review.trace_id,
                )
            )
        return risks

    def _derive_ai_recommendation(self, next_action: str, debug_summary: dict[str, object]) -> str:
        risk_flags = list(debug_summary.get("risk_flags", []))
        comparison_view = debug_summary.get("comparison_view")
        if isinstance(comparison_view, dict):
            risk_flags.extend(comparison_view.get("risk_flags", []))
        if next_action != "answer":
            return "needs_follow_up"
        if risk_flags:
            return "review_with_risks"
        return "recommend_proceed"

    def _risk_summary_from_flag(self, flag: str) -> str:
        mapping = {
            "missing_audit_rights": "Supplier response appears to weaken or remove audit rights.",
            "missing_security_incident_notice": "Security incident notification terms appear insufficient or missing.",
            "missing_data_processing_terms": "Data processing protections require legal or privacy review.",
            "liability_cap_weakened": "Liability cap language appears weaker than the standard template.",
            "unknown_data_residency": "Data hosting or residency location is not clear for a data-related supplier.",
            "unclear_subprocessor_arrangements": "Subprocessor or outsourcing arrangements are mentioned but not clearly explained.",
            "manual_follow_up_required": "Evidence is not strong enough for automatic progression and needs manual review.",
        }
        if re.search(r"[\u4e00-\u9fff]", flag):
            return flag
        return mapping.get(flag, f"Review flagged risk: {flag.replace('_', ' ')}.")

    def _risk_severity_from_flag(self, flag: str) -> str:
        if re.search(r"(缺少|弱化|红线|责任上限|数据处理|审计权)", flag):
            return "high"
        if flag in {
            "missing_audit_rights",
            "missing_data_processing_terms",
            "liability_cap_weakened",
            "unknown_data_residency",
        }:
            return "high"
        if flag in {
            "missing_security_incident_notice",
            "manual_follow_up_required",
            "unclear_subprocessor_arrangements",
        }:
            return "medium"
        return "low"

    def _derive_risk_level(self, risks: list[ProjectRisk], next_action: str) -> str:
        severities = {risk.severity for risk in risks}
        if "high" in severities:
            return "high"
        if next_action != "answer" or "medium" in severities:
            return "medium"
        return "low"

    def _serialize_vendor(self, vendor: VendorCandidate) -> VendorCandidateRead:
        payload = VendorCandidateRead.model_validate(vendor).model_dump()
        payload["structured_review"] = self._structured_review_from_json(vendor.ai_review_json)
        return VendorCandidateRead(**payload)

    def _serialize_decision(self, decision) -> ProjectDecisionRead:
        payload = ProjectDecisionRead.model_validate(decision).model_dump()
        payload["structured_summary"] = self._structured_review_from_json(decision.structured_summary_json)
        return ProjectDecisionRead(**payload)
