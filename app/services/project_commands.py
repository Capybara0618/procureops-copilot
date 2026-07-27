from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.models.entities import (
    ProcurementProject,
    ProcurementStage,
    VendorCandidateStatus,
)
from app.repositories.project_repository import ProjectRepository
from app.schemas.project import (
    ProjectCancelRequest,
    ProjectCreate,
    ProjectDetailRead,
    ProjectFinalApproveRequest,
    ProjectFinalReturnRequest,
    ProjectLegalDecisionRequest,
    ProjectManagerDecisionRequest,
    ProjectSignRequest,
    ProjectSubmitRequest,
    ProjectUpdate,
    ProjectWithdrawRequest,
)
from app.services.project_application import ProjectApplicationPolicy
from app.services.project_query import ProjectQueryService
from app.services.project_stages import allowed_actions_for, get_stage_definition
from app.services.project_workflow import ProjectWorkflowService


class ProjectCommandService:
    """Executes deterministic project commands; model output cannot call this service."""

    def __init__(
        self,
        *,
        repository: ProjectRepository,
        workflow: ProjectWorkflowService,
        query: ProjectQueryService,
    ) -> None:
        self.repository = repository
        self.workflow = workflow
        self.query = query

    def create_project(
        self,
        db: Session,
        payload: ProjectCreate,
        *,
        created_by_user_id: str = "",
        requester_name: str = "",
        department: str = "",
    ) -> ProjectDetailRead:
        project = self.repository.create_project(
            db,
            created_by_user_id=created_by_user_id,
            title=payload.title,
            requester_name=requester_name,
            department=department,
            vendor_name="",
            category=payload.category,
            budget_amount=payload.budget_amount,
            currency="CNY",
            summary=payload.summary,
            business_value="",
            target_go_live_date="",
            data_scope=payload.data_scope,
        )
        self.repository.create_stage_record(
            db,
            project_id=project.id,
            stage=ProcurementStage.business_draft.value,
            from_stage="",
            to_stage=ProcurementStage.business_draft.value,
            action="create",
            actor_role="business",
            reason="",
            status="active",
            owner_role=get_stage_definition(ProcurementStage.business_draft.value).owner_role,
        )
        self.workflow.ensure_stage_defaults(db, project, ProcurementStage.business_draft.value)
        self.workflow.sync_business_draft_form_state(db, project)
        self.workflow.refresh_active_stage_blocking_reason(db, project)
        db.commit()
        return self.query.get_project_detail(db, project.id)

    def update_project(
        self,
        db: Session,
        project_id: str,
        payload: ProjectUpdate,
    ) -> ProjectDetailRead:
        project = self.workflow.require_project(db, project_id)
        if project.current_stage != ProcurementStage.business_draft.value or project.status != "active":
            raise ValueError("Project basic information can only be edited in active business draft stage.")
        for field_name in ProjectApplicationPolicy.editable_fields:
            value = getattr(payload, field_name)
            if value is not None:
                setattr(project, field_name, value)
        self._sync_business_input_vendor(db, project)
        self.workflow.sync_business_draft_form_state(db, project)
        self.record_manual_decision(
            db,
            project=project,
            subject_type="project",
            subject_id=project.id,
            decision_type="draft_update",
            decision_by="business",
            manual_decision="updated",
            summary="业务申请草稿已更新。",
            reason="",
        )
        self.workflow.refresh_active_stage_blocking_reason(db, project)
        db.commit()
        return self.query.get_project_detail(db, project.id)

    def _sync_business_input_vendor(self, db: Session, project: ProcurementProject) -> None:
        vendors = self.repository.list_vendor_candidates(db, project.id)
        business_input_vendor = next((vendor for vendor in vendors if vendor.source_platform == "business_input"), None)
        if project.vendor_name:
            if business_input_vendor is None:
                self.repository.create_vendor_candidate(
                    db,
                    project_id=project.id,
                    vendor_name=project.vendor_name,
                    source_platform="business_input",
                    source_url="",
                    contact_name="",
                    contact_email="",
                    contact_phone="",
                    profile_summary=project.summary,
                    procurement_notes="业务草稿更新时同步的初始候选供应商。",
                    handles_company_data=bool(project.data_scope and project.data_scope != "none"),
                    requires_system_integration=project.category in {"software", "customer-support-saas"},
                    quoted_amount=float(project.budget_amount or 0),
                )
            elif business_input_vendor.status in {
                VendorCandidateStatus.candidate.value,
                VendorCandidateStatus.shortlisted.value,
            }:
                business_input_vendor.vendor_name = project.vendor_name
                business_input_vendor.profile_summary = project.summary
        elif (
            business_input_vendor is not None and business_input_vendor.status == VendorCandidateStatus.candidate.value
        ):
            business_input_vendor.status = VendorCandidateStatus.rejected.value
            business_input_vendor.manual_decision = "removed_from_draft"
            business_input_vendor.manual_reason = "业务草稿中移除了初始候选供应商。"

    def submit_project(
        self,
        db: Session,
        project_id: str,
        payload: ProjectSubmitRequest,
    ) -> ProjectDetailRead:
        project = self.workflow.require_project(db, project_id)
        self.workflow.require_stage(project, ProcurementStage.business_draft.value)
        self.workflow.ensure_stage_ready_to_leave(db, project, ProcurementStage.business_draft.value)
        self.record_manual_decision(
            db,
            project=project,
            subject_type="project",
            subject_id=project.id,
            decision_type="submit",
            decision_by=payload.actor_role,
            manual_decision="submitted",
            summary="业务申请已提交，进入上级审批。",
            reason=payload.reason,
        )
        self.workflow.move_project_to_stage(
            db,
            project=project,
            target_stage=ProcurementStage.manager_review.value,
            action="submit",
            actor_role=payload.actor_role,
            reason=payload.reason,
        )
        db.commit()
        return self.query.get_project_detail(db, project.id)

    def withdraw_project(
        self,
        db: Session,
        project_id: str,
        payload: ProjectWithdrawRequest,
    ) -> ProjectDetailRead:
        project = self.workflow.require_project(db, project_id)
        if project.current_stage not in {
            ProcurementStage.business_draft.value,
            ProcurementStage.manager_review.value,
        }:
            raise ValueError("Project can only be withdrawn before manager approval.")
        self.record_manual_decision(
            db,
            project=project,
            subject_type="project",
            subject_id=project.id,
            decision_type="withdraw",
            decision_by=payload.actor_role,
            manual_decision="withdrawn",
            summary="业务申请已撤回到草稿。",
            reason=payload.reason,
        )
        if project.current_stage != ProcurementStage.business_draft.value:
            self.workflow.move_project_to_stage(
                db,
                project=project,
                target_stage=ProcurementStage.business_draft.value,
                action="withdraw",
                actor_role=payload.actor_role,
                reason=payload.reason,
            )
        else:
            self.workflow.refresh_active_stage_blocking_reason(db, project)
        db.commit()
        return self.query.get_project_detail(db, project.id)

    def manager_decision(
        self,
        db: Session,
        project_id: str,
        payload: ProjectManagerDecisionRequest,
    ) -> ProjectDetailRead:
        project = self.workflow.require_project(db, project_id)
        self.workflow.require_stage(project, ProcurementStage.manager_review.value)
        self.workflow.normalize_optional_approval_stage_requirements(
            db,
            project,
            ProcurementStage.manager_review.value,
        )
        if payload.decision == "approve":
            self.workflow.ensure_stage_ready_to_leave(
                db,
                project,
                ProcurementStage.manager_review.value,
            )
            manual_decision = "approved"
            summary = "上级审批通过，进入采购筛选。"
            target_stage = ProcurementStage.procurement_sourcing.value
            action = "manager_approve"
        else:
            if not payload.reason.strip():
                raise ValueError("Manager return reason is required.")
            manual_decision = "returned"
            summary = "上级审批退回草稿。"
            target_stage = ProcurementStage.business_draft.value
            action = "manager_return"
        self.record_manual_decision(
            db,
            project=project,
            subject_type="project",
            subject_id=project.id,
            decision_type="manager_review",
            decision_by=payload.actor_role,
            manual_decision=manual_decision,
            summary=summary,
            reason=payload.reason,
        )
        self.workflow.move_project_to_stage(
            db,
            project=project,
            target_stage=target_stage,
            action=action,
            actor_role=payload.actor_role,
            reason=payload.reason,
        )
        db.commit()
        return self.query.get_project_detail(db, project.id)

    def legal_decision(
        self,
        db: Session,
        project_id: str,
        payload: ProjectLegalDecisionRequest,
    ) -> ProjectDetailRead:
        project = self.workflow.require_project(db, project_id)
        self.workflow.require_stage(project, ProcurementStage.legal_review.value)
        selected_vendor = self.workflow.require_selected_vendor(db, project)
        if payload.decision == "approve":
            self.workflow.ensure_stage_ready_to_leave(
                db,
                project,
                ProcurementStage.legal_review.value,
            )
            selected_vendor.manual_decision = "approved"
            selected_vendor.manual_reason = payload.reason
            manual_decision = "approved"
            summary = "法务审查通过，提交签署。"
            target_stage = ProcurementStage.signing.value
            action = "legal_approve"
        else:
            if not payload.reason.strip():
                raise ValueError("Legal rejection reason is required.")
            selected_vendor.status = VendorCandidateStatus.legal_rejected.value
            selected_vendor.manual_decision = "legal_rejected"
            selected_vendor.manual_reason = payload.reason
            project.selected_vendor_id = ""
            project.vendor_name = ""
            manual_decision = "returned_to_procurement"
            summary = "法务审查未通过，退回采购重新筛选供应商。"
            target_stage = ProcurementStage.procurement_sourcing.value
            action = "legal_return"
        self.record_manual_decision(
            db,
            project=project,
            subject_type="vendor",
            subject_id=selected_vendor.id,
            decision_type="legal_review",
            decision_by=payload.actor_role,
            manual_decision=manual_decision,
            summary=summary,
            reason=payload.reason,
        )
        self.workflow.move_project_to_stage(
            db,
            project=project,
            target_stage=target_stage,
            action=action,
            actor_role=payload.actor_role,
            reason=payload.reason,
        )
        db.commit()
        return self.query.get_project_detail(db, project.id)

    def final_approve(
        self,
        db: Session,
        project_id: str,
        payload: ProjectFinalApproveRequest,
    ) -> ProjectDetailRead:
        project = self.workflow.require_project(db, project_id)
        self.workflow.require_stage(project, ProcurementStage.final_approval.value)
        self.workflow.normalize_optional_approval_stage_requirements(
            db,
            project,
            ProcurementStage.final_approval.value,
        )
        self.workflow.ensure_stage_ready_to_leave(
            db,
            project,
            ProcurementStage.final_approval.value,
        )
        self.record_manual_decision(
            db,
            project=project,
            subject_type="project",
            subject_id=project.id,
            decision_type="final_approval",
            decision_by=payload.actor_role,
            manual_decision="approved",
            summary="终审已通过，进入签署归档。",
            reason=payload.reason,
        )
        self.workflow.move_project_to_stage(
            db,
            project=project,
            target_stage=ProcurementStage.signing.value,
            action="final_approve",
            actor_role=payload.actor_role,
            reason=payload.reason,
        )
        db.commit()
        return self.query.get_project_detail(db, project.id)

    def final_return(
        self,
        db: Session,
        project_id: str,
        payload: ProjectFinalReturnRequest,
    ) -> ProjectDetailRead:
        project = self.workflow.require_project(db, project_id)
        self.workflow.require_stage(project, ProcurementStage.final_approval.value)
        selected_vendor = self.workflow.require_selected_vendor(db, project)
        self.record_manual_decision(
            db,
            project=project,
            subject_type="project",
            subject_id=project.id,
            decision_type="final_return",
            decision_by=payload.actor_role,
            manual_decision=f"returned_to_{payload.target_stage}",
            summary=f"终审退回到 {payload.target_stage}。",
            reason=payload.reason,
        )
        if payload.target_stage == ProcurementStage.procurement_sourcing.value:
            selected_vendor.status = VendorCandidateStatus.shortlisted.value
            selected_vendor.manual_decision = "returned_by_final_approval"
            selected_vendor.manual_reason = payload.reason
            project.selected_vendor_id = ""
            project.vendor_name = ""
        self.workflow.move_project_to_stage(
            db,
            project=project,
            target_stage=payload.target_stage,
            action="final_return",
            actor_role=payload.actor_role,
            reason=payload.reason,
        )
        db.commit()
        return self.query.get_project_detail(db, project.id)

    def cancel_project(
        self,
        db: Session,
        project_id: str,
        payload: ProjectCancelRequest,
    ) -> ProjectDetailRead:
        project = self.workflow.require_project(db, project_id)
        if project.status != "active" or project.current_stage == ProcurementStage.completed.value:
            raise ValueError("Only active unfinished projects can be cancelled.")
        if "cancel" not in allowed_actions_for(project.current_stage, payload.actor_role):
            raise PermissionError(
                f"Role '{payload.actor_role}' cannot cancel a project in stage '{project.current_stage}'."
            )
        active_record = self.repository.get_active_stage_record(db, project.id)
        if active_record is not None:
            active_record.status = "completed"
            active_record.ended_at = datetime.now(UTC).replace(tzinfo=None)
            active_record.blocking_reason = payload.reason
        project.status = "cancelled"
        self.repository.create_stage_record(
            db,
            project_id=project.id,
            stage=project.current_stage,
            from_stage=project.current_stage,
            to_stage=project.current_stage,
            action="cancel",
            actor_role=payload.actor_role,
            reason=payload.reason,
            status="completed",
            owner_role=project.current_owner_role,
        ).ended_at = datetime.now(UTC).replace(tzinfo=None)
        self.record_manual_decision(
            db,
            project=project,
            subject_type="project",
            subject_id=project.id,
            decision_type="cancel",
            decision_by=payload.actor_role,
            manual_decision="cancelled",
            summary="项目已取消。",
            reason=payload.reason,
        )
        db.commit()
        return self.query.get_project_detail(db, project.id)

    def sign_project(
        self,
        db: Session,
        project_id: str,
        payload: ProjectSignRequest,
    ) -> ProjectDetailRead:
        project = self.workflow.require_project(db, project_id)
        if project.current_stage == ProcurementStage.final_approval.value:
            self.workflow.ensure_stage_defaults(db, project, ProcurementStage.signing.value)
            self.workflow.move_project_to_stage(
                db,
                project=project,
                target_stage=ProcurementStage.signing.value,
                action="legacy_final_approval_to_signing",
                actor_role=payload.actor_role,
                reason=payload.reason or "历史最终审批项目转入签署阶段。",
            )
        self.workflow.require_stage(project, ProcurementStage.signing.value)
        self.workflow.ensure_stage_ready_to_leave(db, project, ProcurementStage.signing.value)
        self.record_manual_decision(
            db,
            project=project,
            subject_type="project",
            subject_id=project.id,
            decision_type="signing",
            decision_by=payload.actor_role,
            manual_decision="signed",
            summary="项目已完成签署并归档。",
            reason=payload.reason,
        )
        self.workflow.move_project_to_stage(
            db,
            project=project,
            target_stage=ProcurementStage.completed.value,
            action="sign_complete",
            actor_role=payload.actor_role,
            reason=payload.reason,
        )
        snapshot = self.query.get_project_detail(db, project.id)
        self.repository.create_archive_snapshot(
            db,
            project_id=project.id,
            stage=ProcurementStage.completed.value,
            snapshot_json=json.dumps(snapshot.model_dump(mode="json"), ensure_ascii=False),
        )
        db.commit()
        return self.query.get_project_detail(db, project.id)

    def record_manual_decision(
        self,
        db: Session,
        *,
        project: ProcurementProject,
        subject_type: str,
        subject_id: str,
        decision_type: str,
        decision_by: str,
        manual_decision: str,
        summary: str,
        reason: str,
    ) -> None:
        self.repository.create_decision(
            db,
            project_id=project.id,
            stage=project.current_stage,
            subject_type=subject_type,
            subject_id=subject_id,
            decision_type=decision_type,
            decision_by=decision_by,
            ai_recommendation="",
            manual_decision=manual_decision,
            decision_summary=summary,
            structured_summary_json="{}",
            reason=reason,
            trace_id="",
        )
