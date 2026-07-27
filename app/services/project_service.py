from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from app.models.entities import (
    ProcurementProject,
    ProcurementStage,
    ProjectArtifact,
)
from app.repositories.project_repository import ProjectRepository
from app.schemas.auth import UserProfileRead
from app.schemas.chat import QueryResponse
from app.schemas.project import (
    ProcurementAgentExtractResult,
    ProcurementAgentRunResult,
    ProcurementAgentReviewRequest,
    ProcurementAgentReviewResult,
    ProjectArtifactCreate,
    ProjectArtifactPreviewRead,
    ProjectArtifactRead,
    ProjectArtifactUpdate,
    ProjectCancelRequest,
    ProjectCreate,
    ProjectDetailRead,
    ProjectFinalApproveRequest,
    ProjectFinalReturnRequest,
    ProjectLegalDecisionRequest,
    ProjectLegalReviewRequest,
    ProjectLegalReviewResult,
    ProjectManagerDecisionRequest,
    ProjectRiskRead,
    ProjectSignRequest,
    ProjectSubmitRequest,
    ProjectSummaryRead,
    ProjectTaskCreate,
    ProjectTaskRead,
    ProjectTaskUpdate,
    ProjectTimelineEvent,
    ProjectUpdate,
    ProjectWithdrawRequest,
    StructuredReviewRead,
    VendorCandidateCreate,
    VendorCandidateRead,
    VendorReviewRequest,
    VendorReviewResult,
    VendorSelectRequest,
)
from app.schemas.project_core import ProjectOverviewRead
from app.schemas.project_stage import (
    ProjectStageContextRead,
    ProjectStageDefinitionRead,
)
from app.services.agent.service import ProcureOpsAgentService
from app.services.project_commands import ProjectCommandService
from app.services.project_domain import (
    ProcurementAgentVendorDraft,
)
from app.services.project_query import ProjectQueryService
from app.services.project_workflow import ProjectWorkflowService


from app.services.project_legal_service import LegalReviewService
from app.services.project_procurement_service import ProcurementReviewService
from app.services.project_workspace import ProjectWorkspaceService


class ProjectService:
    def __init__(
        self,
        *,
        repository: ProjectRepository,
        agent_service: ProcureOpsAgentService,
        storage_dir: Path | str | None = None,
    ) -> None:
        self.repository = repository
        base_storage_dir = Path(storage_dir) if storage_dir is not None else Path("data/uploads")
        self.legal = LegalReviewService(repository=repository, agent_service=agent_service)
        self.workflow = ProjectWorkflowService(
            repository=repository,
            collect_legal_material_blockers=self.legal.collect_material_blockers,
            sync_legal_review_handoff_state=self.legal.sync_handoff_state,
        )
        self.legal.bind_workflow(self.workflow)
        self.procurement = ProcurementReviewService(
            repository=repository,
            agent_service=agent_service,
            workflow=self.workflow,
            storage_dir=base_storage_dir,
        )
        self.query = ProjectQueryService(
            repository=repository,
            workflow=self.workflow,
            build_legal_handoff=self.legal.build_handoff,
            latest_legal_review=self.legal.latest_review,
            read_procurement_session=self.procurement.read_material_session,
            serialize_vendor=self.procurement.serialize_vendor,
            serialize_decision=self.legal.serialize_decision,
            sync_legal_review_handoff_state=self.legal.sync_handoff_state,
        )
        self.commands = ProjectCommandService(
            repository=repository,
            workflow=self.workflow,
            query=self.query,
        )
        self.procurement.bind_application_services(query=self.query, commands=self.commands)
        self.legal.bind_query(self.query)
        self.workspace = ProjectWorkspaceService(repository=repository, workflow=self.workflow)

    def _require_project(self, db: Session, project_id: str) -> ProcurementProject:
        return self.workflow.require_project(db, project_id)

    def create_project(
        self,
        db: Session,
        payload: ProjectCreate,
        *,
        created_by_user_id: str = "",
        requester_name: str = "",
        department: str = "",
    ) -> ProjectDetailRead:
        return self.commands.create_project(
            db, payload, created_by_user_id=created_by_user_id, requester_name=requester_name, department=department
        )

    def create_demo_project(self, db: Session, *, created_by_user_id: str = "") -> ProjectDetailRead:
        detail = self.create_project(
            db,
            ProjectCreate(
                title="AlphaDesk 客服 SaaS 采购项目",
                category="customer-support-saas",
                budget_amount=1200000,
                summary="客户服务部计划采购在线客服与工单协同 SaaS。供应商将处理客户聊天记录与工单附件，因此需要经过业务申请、上级审批、采购筛选、法务审查与签署归档。",
                data_scope="customer_data",
            ),
            created_by_user_id=created_by_user_id,
            requester_name="王悦",
            department="客户服务部",
        )
        project = self._require_project(db, detail.id)
        existing_names = {vendor.vendor_name for vendor in self.repository.list_vendor_candidates(db, project.id)}
        if "AlphaDesk" not in existing_names:
            self.repository.create_vendor_candidate(
                db,
                project_id=project.id,
                vendor_name="AlphaDesk",
                source_platform="demo",
                source_url="https://example.com/alpha-desk",
                contact_name="",
                contact_email="alpha@example.com",
                contact_phone="",
                profile_summary="演示项目的主要客服 SaaS 候选供应商。",
                procurement_notes="演示数据。",
                handles_company_data=True,
                requires_system_integration=True,
                quoted_amount=1200000,
            )
        if "ServiceNova" not in existing_names:
            self.repository.create_vendor_candidate(
                db,
                project_id=project.id,
                vendor_name="ServiceNova",
                source_platform="1688",
                source_url="https://example.com/service-nova",
                contact_name="",
                contact_email="servicenova@example.com",
                contact_phone="400-800-9000",
                profile_summary="备选 SaaS 供应商，价格更低但合同条款较弱。",
                procurement_notes="演示项目中附带的备选供应商。",
                handles_company_data=True,
                requires_system_integration=True,
                quoted_amount=980000,
            )
        db.commit()
        return self.get_project_detail(db, detail.id)

    def list_projects(self, db: Session) -> list[ProjectSummaryRead]:
        return self.query.list_projects(db)

    def list_projects_for_user(self, db: Session, current_user: UserProfileRead) -> list[ProjectSummaryRead]:
        return self.query.list_projects_for_user(db, current_user)

    def get_project_detail(self, db: Session, project_id: str) -> ProjectDetailRead:
        return self.query.get_project_detail(db, project_id)

    def get_project_detail_for_user(
        self, db: Session, project_id: str, current_user: UserProfileRead
    ) -> ProjectDetailRead:
        return self.query.get_project_detail_for_user(db, project_id, current_user)

    def get_project_overview_for_user(
        self,
        db: Session,
        project_id: str,
        current_user: UserProfileRead,
    ) -> ProjectOverviewRead:
        return self.query.get_project_overview_for_user(db, project_id, current_user)

    def get_stage_catalog(self) -> list[ProjectStageDefinitionRead]:
        return self.query.get_stage_catalog()

    def get_project_stage_context_for_user(
        self,
        db: Session,
        project_id: str,
        current_user: UserProfileRead,
    ) -> ProjectStageContextRead:
        return self.query.get_project_stage_context_for_user(db, project_id, current_user)

    def update_project(self, db: Session, project_id: str, payload: ProjectUpdate) -> ProjectDetailRead:
        return self.commands.update_project(db, project_id, payload)

    def submit_project(self, db: Session, project_id: str, payload: ProjectSubmitRequest) -> ProjectDetailRead:
        return self.commands.submit_project(db, project_id, payload)

    def withdraw_project(self, db: Session, project_id: str, payload: ProjectWithdrawRequest) -> ProjectDetailRead:
        return self.commands.withdraw_project(db, project_id, payload)

    def manager_decision(
        self, db: Session, project_id: str, payload: ProjectManagerDecisionRequest
    ) -> ProjectDetailRead:
        return self.commands.manager_decision(db, project_id, payload)

    def create_task(self, db: Session, project_id: str, payload: ProjectTaskCreate) -> ProjectTaskRead:
        return self.workspace.create_task(db, project_id, payload)

    def update_task(self, db: Session, project_id: str, task_id: str, payload: ProjectTaskUpdate) -> ProjectTaskRead:
        return self.workspace.update_task(db, project_id, task_id, payload)

    def create_vendor_candidate(
        self, db: Session, project_id: str, payload: VendorCandidateCreate
    ) -> VendorCandidateRead:
        return self.procurement.create_vendor_candidate(db, project_id, payload)

    def review_vendor(
        self, db: Session, project_id: str, vendor_id: str, payload: VendorReviewRequest
    ) -> VendorReviewResult:
        return self.procurement.review_vendor(db, project_id, vendor_id, payload)

    def extract_procurement_vendor_materials(
        self,
        db: Session,
        project_id: str,
        *,
        uploaded_files: list[tuple[str, bytes]],
        current_user: UserProfileRead,
    ) -> ProcurementAgentExtractResult:
        return self.procurement.extract_procurement_vendor_materials(
            db, project_id, uploaded_files=uploaded_files, current_user=current_user
        )

    def procurement_agent_run_from_materials(
        self,
        db: Session,
        project_id: str,
        *,
        uploaded_files: list[tuple[str, bytes]],
        focus_points: str,
        top_k: int,
        current_user: UserProfileRead,
    ) -> ProcurementAgentRunResult:
        return self.procurement.procurement_agent_run_from_materials(
            db,
            project_id,
            uploaded_files=uploaded_files,
            focus_points=focus_points,
            top_k=top_k,
            current_user=current_user,
        )

    def procurement_agent_review(
        self,
        db: Session,
        project_id: str,
        payload: ProcurementAgentReviewRequest,
        *,
        current_user: UserProfileRead,
    ) -> ProcurementAgentReviewResult:
        return self.procurement.procurement_agent_review(db, project_id, payload, current_user=current_user)

    def run_procurement_benchmark_review(
        self,
        db: Session,
        *,
        project: ProcurementProject,
        draft: ProcurementAgentVendorDraft,
        focus_points: str = "",
        top_k: int = 6,
    ) -> tuple[StructuredReviewRead, QueryResponse]:
        return self.procurement.run_procurement_benchmark_review(
            db, project=project, draft=draft, focus_points=focus_points, top_k=top_k
        )

    def select_vendor(
        self, db: Session, project_id: str, vendor_id: str, payload: VendorSelectRequest
    ) -> ProjectDetailRead:
        return self.procurement.select_vendor(db, project_id, vendor_id, payload)

    def create_artifact(self, db: Session, project_id: str, payload: ProjectArtifactCreate) -> ProjectArtifactRead:
        return self.workspace.create_artifact(db, project_id, payload)

    def get_artifact(self, db: Session, project_id: str, artifact_id: str) -> ProjectArtifact | None:
        return self.workspace.get_artifact(db, project_id, artifact_id)

    def update_artifact(
        self, db: Session, project_id: str, artifact_id: str, payload: ProjectArtifactUpdate
    ) -> ProjectArtifactRead:
        return self.workspace.update_artifact(db, project_id, artifact_id, payload)

    def get_artifact_preview(self, db: Session, project_id: str, artifact_id: str) -> ProjectArtifactPreviewRead:
        return self.workspace.get_artifact_preview(db, project_id, artifact_id)

    def legal_review(
        self, db: Session, project_id: str, payload: ProjectLegalReviewRequest
    ) -> ProjectLegalReviewResult:
        return self.legal.legal_review(db, project_id, payload)

    def legal_decision(self, db: Session, project_id: str, payload: ProjectLegalDecisionRequest) -> ProjectDetailRead:
        return self.commands.legal_decision(db, project_id, payload)

    def final_approve(self, db: Session, project_id: str, payload: ProjectFinalApproveRequest) -> ProjectDetailRead:
        return self.commands.final_approve(db, project_id, payload)

    def final_return(self, db: Session, project_id: str, payload: ProjectFinalReturnRequest) -> ProjectDetailRead:
        return self.commands.final_return(db, project_id, payload)

    def cancel_project(self, db: Session, project_id: str, payload: ProjectCancelRequest) -> ProjectDetailRead:
        return self.commands.cancel_project(db, project_id, payload)

    def sign_project(self, db: Session, project_id: str, payload: ProjectSignRequest) -> ProjectDetailRead:
        return self.commands.sign_project(db, project_id, payload)

    def get_timeline(self, db: Session, project_id: str) -> list[ProjectTimelineEvent]:
        return self.workspace.get_timeline(db, project_id)

    def list_risks(self, db: Session, project_id: str) -> list[ProjectRiskRead]:
        return self.workspace.list_risks(db, project_id)

    def assert_can_create_project(self, current_user: UserProfileRead) -> None:
        if current_user.role not in {"business", "admin"}:
            raise PermissionError("Only business or admin accounts can create projects.")

    def assert_can_create_demo_project(self, current_user: UserProfileRead) -> None:
        if current_user.role != "admin":
            raise PermissionError("Only admin accounts can create demo projects.")

    def assert_can_view_project(self, db: Session, project_id: str, current_user: UserProfileRead) -> None:
        project = self._require_project(db, project_id)
        if not self._can_view_project(db, current_user, project):
            raise PermissionError("Project is not visible to the current account.")

    def assert_can_manage_stage(self, db: Session, project_id: str, current_user: UserProfileRead, action: str) -> None:
        project = self._require_project(db, project_id)
        if not self._can_view_project(db, current_user, project):
            raise PermissionError("Project is not visible to the current account.")
        if action not in self._allowed_actions(project, current_user.role):
            raise PermissionError("Current account cannot perform this action at the current stage.")

    def assert_can_work_on_current_stage(self, db: Session, project_id: str, current_user: UserProfileRead) -> None:
        project = self._require_project(db, project_id)
        if not self._can_view_project(db, current_user, project):
            raise PermissionError("Project is not visible to the current account.")
        allowed_roles = {project.current_owner_role}
        if project.current_stage == ProcurementStage.final_approval.value:
            allowed_roles.add("admin")
        if project.current_stage == ProcurementStage.manager_review.value and current_user.role == "business":
            allowed_roles.add("business")
        if current_user.role not in allowed_roles:
            raise PermissionError("Current account cannot edit tasks or materials in this stage.")

    def _can_view_project(self, db: Session, current_user: UserProfileRead, project: ProcurementProject) -> bool:
        return self.query.can_view_project(db, current_user, project)

    def _allowed_actions(self, project: ProcurementProject, viewer_role: str) -> list[str]:
        return self.query.allowed_actions(project, viewer_role)
