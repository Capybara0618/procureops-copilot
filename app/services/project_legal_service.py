from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.models.entities import (
    ProcurementProject,
    ProcurementStage,
    VendorCandidate,
)
from app.repositories.project_repository import ProjectRepository
from app.schemas.auth import UserProfileRead
from app.schemas.chat import QueryRequest
from app.schemas.project import (
    ProjectDecisionRead,
    ProjectDetailRead,
    ProjectLegalReviewRequest,
    ProjectLegalReviewResult,
    ProjectRiskRead,
    StructuredReviewRead,
)
from app.services.agent.service import ProcureOpsAgentService
from app.services.project_legal import LegalAnalysisMixin
from app.services.project_query import ProjectQueryService
from app.services.review_fingerprints import legal_review_fingerprint


from app.services.project_review_support import ProjectReviewSupport


class LegalReviewService(LegalAnalysisMixin, ProjectReviewSupport):
    LEGAL_OUR_CONTRACT_ARTIFACT_TYPES = ("our_procurement_contract",)
    LEGAL_COUNTERPARTY_CONTRACT_ARTIFACT_TYPES = ("counterparty_redline_contract",)
    LEGAL_DEFAULT_REVIEW_QUERY = (
        "请对比我方采购合同与对方修改后的采购合同，聚焦责任限制、赔偿或违约责任、解约条件、保密义务、"
        "争议解决与适用法律等核心红线，输出结构化结论、问题条款、建议动作，并给出引用依据。"
    )
    LEGAL_CONCERN_DESCRIPTIONS = {
        "责任上限": "整体赔付范围被明显压缩",
        "赔偿责任": "违约或侵权后的赔付责任被明显缩小",
        "审计权": "我方对供应商的核查与监督能力被削弱",
        "数据处理": "数据使用、存放或传输边界被放宽",
        "保密义务": "保密信息对外共享限制被放松",
        "安全事件通知": "安全事件通报时限从固定要求变成模糊表述",
        "分包限制": "供应商可自行引入第三方或子处理方",
        "便利终止": "我方提前退出合同的权利被压缩",
        "付款条款": "付款安排前置或预付款比例偏高",
        "服务水平": "量化服务承诺被改成尽力而为",
        "争议解决与适用法律": "适用法律或争议解决地点偏向境外",
    }

    def __init__(
        self,
        *,
        repository: ProjectRepository,
        agent_service: ProcureOpsAgentService,
    ) -> None:
        ProjectReviewSupport.__init__(self, repository=repository)
        self.agent_service = agent_service
        self.query: ProjectQueryService | None = None

    def bind_query(self, query: ProjectQueryService) -> None:
        self.query = query

    def get_project_detail(self, db: Session, project_id: str) -> ProjectDetailRead:
        if self.query is None:
            raise RuntimeError("LegalReviewService query port has not been bound.")
        return self.query.get_project_detail(db, project_id)

    def collect_material_blockers(
        self,
        artifacts,
        linked_vendor_id: str,
    ) -> list[str]:
        return self._collect_legal_material_blockers(artifacts, linked_vendor_id)

    def sync_handoff_state(
        self,
        db: Session,
        project: ProcurementProject,
        vendor: VendorCandidate,
    ) -> None:
        self._sync_legal_review_handoff_state(db, project, vendor)

    def build_handoff(self, *args, **kwargs):
        return self._build_legal_handoff(*args, **kwargs)

    def latest_review(self, decisions: list) -> StructuredReviewRead | None:
        return self._latest_legal_review(decisions)

    def serialize_decision(self, decision) -> ProjectDecisionRead:
        return self._serialize_decision(decision)

    def legal_review(
        self,
        db: Session,
        project_id: str,
        payload: ProjectLegalReviewRequest,
        *,
        current_user: UserProfileRead,
    ) -> ProjectLegalReviewResult:
        project = self._require_project(db, project_id)
        self.workflow.require_stage(project, ProcurementStage.legal_review.value)
        selected_vendor = self._require_selected_vendor(db, project)
        self._ensure_legal_review_materials_ready(db, project, selected_vendor)
        contract_comparison = self._build_uploaded_legal_contract_comparison(
            db, project=project, vendor=selected_vendor
        )
        retrieval_context = self._build_default_legal_review_context(
            db,
            project,
            selected_vendor,
            contract_comparison=contract_comparison,
        )
        query = self._render_legal_review_query(retrieval_context)
        if payload.focus_points.strip():
            query = f"{query}\n人工关注点：{payload.focus_points.strip()[:500]}"
        review = self.agent_service.query(
            db,
            QueryRequest(
                query=query,
                session_id=None,
                user_role=current_user.role,
                top_k=payload.top_k,
                task_mode="legal_contract_review",
                retrieval_context=retrieval_context,
            ),
            current_user=current_user,
        )
        self._require_review_trace(db, review)
        review = self._attach_legal_contract_comparison(
            db,
            project=project,
            vendor=selected_vendor,
            review=review,
            contract_comparison=contract_comparison,
        )
        structured_review = self._build_legal_structured_review(project, selected_vendor, review)
        review = self._merge_legal_tool_trace(
            db,
            review=review,
            project=project,
            vendor=selected_vendor,
            structured_review=structured_review,
        )
        review = self.agent_service.synchronize_enriched_response(
            db,
            review,
            source="legal_project_review",
        )
        self._mark_legal_review_completed(db, project, structured_review)
        input_fingerprint = legal_review_fingerprint(
            db,
            project=project,
            vendor=selected_vendor,
            artifacts=self.repository.list_artifacts(db, project.id),
            our_contract_types=self.LEGAL_OUR_CONTRACT_ARTIFACT_TYPES,
            counterparty_contract_types=self.LEGAL_COUNTERPARTY_CONTRACT_ARTIFACT_TYPES,
        )
        self.repository.create_agent_review(
            db,
            project_id=project.id,
            subject_id=selected_vendor.id,
            domain="legal",
            input_fingerprint=input_fingerprint,
            recommendation=structured_review.decision_suggestion or "manual_review",
            status="completed",
            trace_id=review.trace_id,
            result_json=json.dumps(structured_review.model_dump(), ensure_ascii=False),
        )
        self.repository.create_decision(
            db,
            project_id=project.id,
            stage=project.current_stage,
            subject_type="vendor",
            subject_id=selected_vendor.id,
            decision_type="legal_ai_review",
            decision_by="system",
            ai_recommendation=self._derive_ai_recommendation(review.next_action, review.debug_summary),
            manual_decision="",
            decision_summary=review.answer,
            structured_summary_json=json.dumps(structured_review.model_dump(), ensure_ascii=False),
            reason="",
            trace_id=review.trace_id,
        )
        self.repository.clear_stage_risks(db, project.id, project.current_stage, linked_vendor_id=selected_vendor.id)
        risks = self._materialize_risks(db, project, review, linked_vendor_id=selected_vendor.id)
        project.risk_level = structured_review.risk_level or self._derive_risk_level(risks, review.next_action)
        self.workflow.refresh_active_stage_blocking_reason(db, project)
        db.commit()
        return ProjectLegalReviewResult(
            project=self.get_project_detail(db, project.id),
            review=review,
            assessment=structured_review,
            risks=[ProjectRiskRead.model_validate(risk) for risk in risks],
        )
