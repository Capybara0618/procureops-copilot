from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session

from app.models.entities import (
    ProcurementProject,
    ProcurementStage,
    ProjectArchiveSnapshot,
    ProjectArtifact,
    ProjectDecision,
    ProjectRisk,
    ProjectStageRecord,
    ProjectTask,
    VendorCandidate,
)
from app.repositories.project_repository import ProjectRepository
from app.schemas.auth import UserProfileRead
from app.schemas.project import (
    LegalHandoffRead,
    ProcurementMaterialSessionRead,
    ProjectArchiveSnapshotRead,
    ProjectArtifactRead,
    ProjectDecisionRead,
    ProjectDetailRead,
    ProjectRiskRead,
    ProjectStageRecordRead,
    ProjectSummaryRead,
    ProjectTaskRead,
    StructuredReviewRead,
    VendorCandidateRead,
)
from app.schemas.project_core import ProjectOverviewRead
from app.schemas.project_stage import (
    ProjectStageContextRead,
    ProjectStageDefinitionRead,
    ProjectStageReadinessRead,
)
from app.services.project_stages import (
    PUBLIC_STAGE_DEFINITIONS,
    allowed_actions_for,
    get_stage_definition,
    stage_progress_index,
)
from app.services.project_transitions import canonicalize_project_action
from app.services.project_workflow import ProjectWorkflowService


LegalHandoffBuilder = Callable[
    [ProcurementProject, list[VendorCandidate], list[ProjectArtifact]],
    LegalHandoffRead | None,
]
LatestLegalReviewReader = Callable[[list[ProjectDecision]], StructuredReviewRead | None]
ProcurementSessionReader = Callable[[str], ProcurementMaterialSessionRead | None]
VendorSerializer = Callable[[VendorCandidate], VendorCandidateRead]
DecisionSerializer = Callable[[ProjectDecision], ProjectDecisionRead]


class ProjectQueryService:
    """Builds role-safe project read models; it never performs workflow decisions."""

    def __init__(
        self,
        *,
        repository: ProjectRepository,
        workflow: ProjectWorkflowService,
        build_legal_handoff: LegalHandoffBuilder,
        latest_legal_review: LatestLegalReviewReader,
        read_procurement_session: ProcurementSessionReader,
        serialize_vendor: VendorSerializer,
        serialize_decision: DecisionSerializer,
    ) -> None:
        self.repository = repository
        self.workflow = workflow
        self.build_legal_handoff = build_legal_handoff
        self.latest_legal_review = latest_legal_review
        self.read_procurement_session = read_procurement_session
        self.serialize_vendor = serialize_vendor
        self.serialize_decision = serialize_decision

    def list_projects(self, db: Session) -> list[ProjectSummaryRead]:
        return [self.serialize_summary(project) for project in self.repository.list_projects(db)]

    def list_projects_for_user(
        self,
        db: Session,
        current_user: UserProfileRead,
    ) -> list[ProjectSummaryRead]:
        return [
            self.redact_summary_for_user(self.serialize_summary(project), current_user)
            for project in self.repository.list_projects(db)
            if self.can_view_project(db, current_user, project)
        ]

    def get_project_detail(self, db: Session, project_id: str) -> ProjectDetailRead:
        project = self.workflow.require_project(db, project_id)
        tasks = self.repository.list_tasks(db, project.id)
        vendors = self.repository.list_vendor_candidates(db, project.id)
        artifacts = self.repository.list_artifacts(db, project.id)
        risks = self.repository.list_risks(db, project.id)
        decisions = self.repository.list_decisions(db, project.id)
        stages = self.repository.list_stage_records(db, project.id)
        archives = self.repository.list_archive_snapshots(db, project.id)
        blockers = self.workflow.collect_blockers(
            project,
            tasks,
            artifacts,
            vendors,
            project.current_stage,
        )
        return self.serialize_detail(
            project,
            tasks,
            vendors,
            artifacts,
            risks,
            decisions,
            stages,
            archives,
            blockers,
        )

    def get_project_detail_for_user(
        self,
        db: Session,
        project_id: str,
        current_user: UserProfileRead,
    ) -> ProjectDetailRead:
        project = self.workflow.require_project(db, project_id)
        if not self.can_view_project(db, current_user, project):
            raise PermissionError("Project is not visible to the current account.")
        return self.redact_detail_for_user(self.get_project_detail(db, project_id), current_user)

    def get_project_overview_for_user(
        self,
        db: Session,
        project_id: str,
        current_user: UserProfileRead,
    ) -> ProjectOverviewRead:
        project = self.workflow.require_project(db, project_id)
        if not self.can_view_project(db, current_user, project):
            raise PermissionError("Project is not visible to the current account.")
        tasks = self.repository.list_tasks(db, project.id)
        artifacts = self.repository.list_artifacts(db, project.id)
        vendors = self.repository.list_vendor_candidates(db, project.id)
        blockers = self.workflow.collect_blockers(
            project,
            tasks,
            artifacts,
            vendors,
            project.current_stage,
        )
        selected_vendor = next(
            (
                vendor.vendor_name
                for vendor in vendors
                if vendor.id == project.selected_vendor_id
            ),
            "",
        )
        return ProjectOverviewRead(
            id=project.id,
            title=project.title,
            current_stage=project.current_stage,
            status=project.status,
            risk_level=project.risk_level,
            current_owner_role=project.current_owner_role,
            budget_amount=project.budget_amount,
            currency=project.currency,
            summary=project.summary,
            data_scope=project.data_scope,
            selected_vendor_name=selected_vendor,
            blockers=blockers,
            allowed_actions=self.allowed_actions(project, current_user.role),
            updated_at=project.updated_at,
        )

    def get_stage_catalog(self) -> list[ProjectStageDefinitionRead]:
        return [ProjectStageDefinitionRead.from_definition(definition) for definition in PUBLIC_STAGE_DEFINITIONS]

    def get_project_stage_context_for_user(
        self,
        db: Session,
        project_id: str,
        current_user: UserProfileRead,
    ) -> ProjectStageContextRead:
        project = self.workflow.require_project(db, project_id)
        if not self.can_view_project(db, current_user, project):
            raise PermissionError("Project is not visible to the current account.")
        definition = get_stage_definition(project.current_stage)
        tasks = self.repository.list_tasks(db, project.id)
        artifacts = self.repository.list_artifacts(db, project.id)
        vendors = self.repository.list_vendor_candidates(db, project.id)
        blockers = self.workflow.collect_blockers(
            project,
            tasks,
            artifacts,
            vendors,
            project.current_stage,
        )
        required_tasks = [
            task
            for task in tasks
            if task.stage == project.current_stage and task.required
        ]
        required_artifacts = [
            artifact
            for artifact in artifacts
            if artifact.stage == project.current_stage and artifact.required
        ]
        return ProjectStageContextRead(
            current=ProjectStageDefinitionRead.from_definition(definition),
            stages=self.get_stage_catalog(),
            progress_index=stage_progress_index(project.current_stage),
            blockers=blockers,
            allowed_actions=self.allowed_actions(project, current_user.role),
            readiness=ProjectStageReadinessRead(
                required_tasks=len(required_tasks),
                completed_tasks=sum(task.status == "done" for task in required_tasks),
                required_artifacts=len(required_artifacts),
                provided_artifacts=sum(artifact.status in {"provided", "approved"} for artifact in required_artifacts),
                ready_to_advance=definition.terminal
                or (project.status == "active" and not blockers),
            ),
        )

    def can_view_project(
        self,
        db: Session,
        current_user: UserProfileRead,
        project: ProcurementProject,
    ) -> bool:
        role = current_user.role
        if role == "admin":
            return True
        if role == "business":
            return project.created_by_user_id == current_user.id or project.department == current_user.department
        if role == "manager":
            return project.department == current_user.department
        if role == "procurement":
            return self.stage_index(project.current_stage) >= self.stage_index(
                ProcurementStage.procurement_sourcing.value
            )
        if role == "legal":
            if self.stage_index(project.current_stage) >= self.stage_index(ProcurementStage.legal_review.value):
                return True
            return any(
                record.stage == ProcurementStage.legal_review.value or record.owner_role == "legal"
                for record in self.repository.list_stage_records(db, project.id)
            )
        return False

    def stage_index(self, stage: str) -> int:
        try:
            return stage_progress_index(stage)
        except ValueError:
            return -1

    def allowed_actions(self, project: ProcurementProject, viewer_role: str) -> list[str]:
        if project.status == "cancelled":
            return []
        return allowed_actions_for(project.current_stage, viewer_role)

    def serialize_summary(self, project: ProcurementProject) -> ProjectSummaryRead:
        return ProjectSummaryRead(
            id=project.id,
            title=project.title,
            department=project.department,
            vendor_name=project.vendor_name,
            budget_amount=project.budget_amount,
            currency=project.currency,
            current_stage=project.current_stage,
            risk_level=project.risk_level,
            status=project.status,
            updated_at=project.updated_at,
        )

    def redact_summary_for_user(
        self,
        summary: ProjectSummaryRead,
        current_user: UserProfileRead,
    ) -> ProjectSummaryRead:
        del current_user
        return summary

    def redact_detail_for_user(
        self,
        detail: ProjectDetailRead,
        current_user: UserProfileRead,
    ) -> ProjectDetailRead:
        payload = detail.model_dump()
        payload["allowed_actions"] = self.allowed_actions(detail, current_user.role)
        if current_user.role == "admin":
            return ProjectDetailRead(**payload)

        payload["archives"] = []
        if current_user.role == "business":
            payload["vendors"] = []
            payload["artifacts"] = [
                artifact
                for artifact in payload["artifacts"]
                if artifact["stage"] in {"business_draft", "manager_review"}
            ]
            payload["risks"] = []
            payload["legal_handoff"] = None
            payload["decisions"] = [
                decision
                for decision in payload["decisions"]
                if decision["decision_type"]
                in {
                    "draft_update",
                    "submit",
                    "withdraw",
                    "manager_review",
                    "cancel",
                }
            ]
            payload["latest_legal_review"] = None
        elif current_user.role == "manager":
            payload["vendors"] = [
                vendor
                for vendor in payload["vendors"]
                if not detail.selected_vendor_id or vendor["id"] == detail.selected_vendor_id
            ]
            payload["artifacts"] = [
                artifact
                for artifact in payload["artifacts"]
                if artifact["artifact_type"]
                not in {
                    "our_procurement_contract",
                    "counterparty_redline_contract",
                }
            ]
            payload["legal_handoff"] = None
        elif current_user.role == "legal":
            payload["vendors"] = [
                vendor
                for vendor in payload["vendors"]
                if not detail.selected_vendor_id or vendor["id"] == detail.selected_vendor_id
            ]

        if current_user.role in {"business", "manager"}:
            for vendor in payload["vendors"]:
                vendor["procurement_notes"] = ""
                vendor["data_processing_description"] = ""
                vendor["integration_description"] = ""
                vendor["security_compliance_description"] = ""
                vendor["source_url"] = ""
                vendor["ai_review_trace_id"] = ""
            for risk in payload["risks"]:
                risk["trace_id"] = ""
            for decision in payload["decisions"]:
                decision["trace_id"] = ""
        if current_user.role != "admin":
            for vendor in payload["vendors"]:
                vendor["ai_review_trace_id"] = ""
            for risk in payload["risks"]:
                risk["trace_id"] = ""
            for decision in payload["decisions"]:
                decision["trace_id"] = ""
        return ProjectDetailRead.model_validate(payload)

    def serialize_detail(
        self,
        project: ProcurementProject,
        tasks: list[ProjectTask],
        vendors: list[VendorCandidate],
        artifacts: list[ProjectArtifact],
        risks: list[ProjectRisk],
        decisions: list[ProjectDecision],
        stages: list[ProjectStageRecord],
        archives: list[ProjectArchiveSnapshot],
        blockers: list[str],
    ) -> ProjectDetailRead:
        return ProjectDetailRead(
            id=project.id,
            revision=project.revision,
            title=project.title,
            requester_name=project.requester_name,
            department=project.department,
            vendor_name=project.vendor_name,
            selected_vendor_id=project.selected_vendor_id,
            category=project.category,
            budget_amount=project.budget_amount,
            currency=project.currency,
            summary=project.summary,
            data_scope=project.data_scope,
            current_stage=project.current_stage,
            risk_level=project.risk_level,
            status=project.status,
            current_owner_role=project.current_owner_role,
            draft_editable=project.current_stage == ProcurementStage.business_draft.value
            and project.status == "active",
            allowed_actions=self.allowed_actions(project, project.current_owner_role),
            application_form_ready=self.workflow.application_form_ready(project),
            application_form_summary=self.workflow.application_form_summary(project),
            application_checks=self.workflow.build_application_checks(project),
            procurement_material_session=self.read_procurement_session(project.procurement_materials_json),
            latest_legal_review=self.latest_legal_review(decisions),
            legal_handoff=self.build_legal_handoff(project, vendors, artifacts),
            blocker_summary=blockers,
            tasks=[ProjectTaskRead.model_validate(task) for task in tasks],
            vendors=[self.serialize_vendor(vendor) for vendor in vendors],
            artifacts=[ProjectArtifactRead.model_validate(artifact) for artifact in artifacts],
            risks=[ProjectRiskRead.model_validate(risk) for risk in risks],
            decisions=[self.serialize_decision(decision) for decision in decisions],
            stages=[self.serialize_stage_record(stage) for stage in stages],
            archives=[ProjectArchiveSnapshotRead.model_validate(archive) for archive in archives],
            created_at=project.created_at,
            updated_at=project.updated_at,
        )

    @staticmethod
    def serialize_stage_record(stage: ProjectStageRecord) -> ProjectStageRecordRead:
        record = ProjectStageRecordRead.model_validate(stage)
        canonical_action = canonicalize_project_action(record.action)
        if canonical_action == record.action:
            return record
        return record.model_copy(update={"action": canonical_action})
