from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.models.entities import (
    ProcurementProject,
    ProcurementStage,
    ProjectArtifact,
    ProjectTask,
    VendorCandidate,
)
from app.repositories.project_repository import ProjectRepository
from app.schemas.project import RequirementCheckRead
from app.services.project_application import ProjectApplicationPolicy
from app.services.project_stages import STAGE_BLUEPRINTS, get_stage_definition
from app.services.project_transitions import require_project_transition


LegalMaterialBlockerCollector = Callable[[list[ProjectArtifact], str], list[str]]
LegalHandoffSynchronizer = Callable[[Session, ProcurementProject, VendorCandidate], None]


class ProjectWorkflowService:
    """Owns deterministic stage transitions, defaults and readiness gates."""

    def __init__(
        self,
        *,
        repository: ProjectRepository,
        collect_legal_material_blockers: LegalMaterialBlockerCollector,
        sync_legal_review_handoff_state: LegalHandoffSynchronizer,
    ) -> None:
        self.repository = repository
        self.collect_legal_material_blockers = collect_legal_material_blockers
        self.sync_legal_review_handoff_state = sync_legal_review_handoff_state

    def require_project(self, db: Session, project_id: str) -> ProcurementProject:
        project = self.repository.get_project(db, project_id)
        if project is None:
            raise ValueError("Procurement project not found.")
        return project

    def require_vendor(self, db: Session, project_id: str, vendor_id: str) -> VendorCandidate:
        vendor = self.repository.get_vendor_candidate(db, vendor_id)
        if vendor is None or vendor.project_id != project_id:
            raise ValueError("Vendor candidate not found.")
        return vendor

    def require_selected_vendor(self, db: Session, project: ProcurementProject) -> VendorCandidate:
        if not project.selected_vendor_id:
            raise ValueError("No selected vendor for this project.")
        return self.require_vendor(db, project.id, project.selected_vendor_id)

    def require_stage(self, project: ProcurementProject, stage: str) -> None:
        if project.current_stage != stage:
            raise ValueError(f"Project must be in '{stage}' stage.")

    def move_project_to_stage(
        self,
        db: Session,
        *,
        project: ProcurementProject,
        target_stage: str,
        action: str,
        actor_role: str,
        reason: str,
    ) -> None:
        previous_stage = project.current_stage
        require_project_transition(
            source_stage=previous_stage,
            action=action,
            target_stage=target_stage,
            actor_role=actor_role,
        )
        active_record = self.repository.get_active_stage_record(db, project.id)
        if active_record is not None:
            active_record.status = "completed"
            active_record.ended_at = datetime.now(UTC).replace(tzinfo=None)

        owner_role = get_stage_definition(target_stage).owner_role
        project.current_stage = target_stage
        project.current_owner_role = owner_role
        project.status = "completed" if target_stage == ProcurementStage.completed.value else "active"
        record = self.repository.create_stage_record(
            db,
            project_id=project.id,
            stage=target_stage,
            from_stage=previous_stage,
            to_stage=target_stage,
            action=action,
            actor_role=actor_role,
            reason=reason,
            status="completed" if target_stage == ProcurementStage.completed.value else "active",
            owner_role=owner_role,
        )
        if target_stage == ProcurementStage.completed.value:
            record.ended_at = datetime.now(UTC).replace(tzinfo=None)

        self.ensure_stage_defaults(db, project, target_stage)
        if target_stage == ProcurementStage.legal_review.value and project.selected_vendor_id:
            selected_vendor = self.require_selected_vendor(db, project)
            self.sync_legal_review_handoff_state(db, project, selected_vendor)
        self.refresh_active_stage_blocking_reason(db, project)

    def ensure_stage_defaults(self, db: Session, project: ProcurementProject, stage: str) -> None:
        blueprint = STAGE_BLUEPRINTS.get(stage)
        if blueprint is None:
            return
        self.normalize_optional_approval_stage_requirements(db, project, stage)
        if stage in {ProcurementStage.manager_review.value, ProcurementStage.final_approval.value}:
            return

        existing_tasks = {(task.stage, task.title) for task in self.repository.list_tasks(db, project.id)}
        existing_artifacts = {
            (artifact.stage, artifact.title, artifact.linked_vendor_id)
            for artifact in self.repository.list_artifacts(db, project.id)
        }
        linked_vendor_id = project.selected_vendor_id if stage == ProcurementStage.legal_review.value else ""
        for task_type, title, assignee_role in blueprint.required_tasks:
            if (stage, title) not in existing_tasks:
                self.repository.create_task(
                    db,
                    project_id=project.id,
                    stage=stage,
                    task_type=task_type,
                    title=title,
                    details="",
                    assignee_role=assignee_role,
                    required=True,
                )
        for artifact_type, title, direction in blueprint.required_artifacts:
            if (stage, title, linked_vendor_id) not in existing_artifacts:
                self.repository.create_artifact(
                    db,
                    project_id=project.id,
                    stage=stage,
                    artifact_type=artifact_type,
                    title=title,
                    required=True,
                    document_id="",
                    linked_vendor_id=linked_vendor_id,
                    direction=direction,
                    version_no=1,
                    status="missing",
                    notes="系统内置流转材料。",
                )

    def normalize_optional_approval_stage_requirements(
        self,
        db: Session,
        project: ProcurementProject,
        stage: str,
    ) -> None:
        if stage not in {ProcurementStage.manager_review.value, ProcurementStage.final_approval.value}:
            return
        for task in self.repository.list_tasks(db, project.id):
            if task.stage == stage and task.required:
                task.required = False
        for artifact in self.repository.list_artifacts(db, project.id):
            if artifact.stage == stage and artifact.required:
                artifact.required = False

    def build_application_checks(self, project: ProcurementProject) -> list[RequirementCheckRead]:
        return ProjectApplicationPolicy.checks(project)

    def application_form_ready(self, project: ProcurementProject) -> bool:
        return ProjectApplicationPolicy.ready(project)

    def application_form_summary(self, project: ProcurementProject) -> str:
        return ProjectApplicationPolicy.summary(project)

    def sync_business_draft_form_state(self, db: Session, project: ProcurementProject) -> None:
        if project.current_stage != ProcurementStage.business_draft.value:
            return
        self.ensure_stage_defaults(db, project, ProcurementStage.business_draft.value)
        form_ready = self.application_form_ready(project)
        summary = self.application_form_summary(project)
        for task in self.repository.list_tasks(db, project.id):
            if task.stage != ProcurementStage.business_draft.value or not task.required:
                continue
            task.details = (
                "The system-maintained procurement application form is updated automatically as business fields change."
            )
            task.status = "done" if form_ready else "pending"
        for artifact in self.repository.list_artifacts(db, project.id):
            if (
                artifact.stage != ProcurementStage.business_draft.value
                or artifact.artifact_type != "procurement_application_form"
            ):
                continue
            artifact.direction = "internal"
            artifact.version_no = 1
            artifact.notes = summary
            artifact.status = "provided" if form_ready else "missing"

    def ensure_stage_ready_to_leave(
        self,
        db: Session,
        project: ProcurementProject,
        stage: str,
    ) -> None:
        blockers = self.collect_blockers(
            project,
            self.repository.list_tasks(db, project.id),
            self.repository.list_artifacts(db, project.id),
            self.repository.list_vendor_candidates(db, project.id),
            stage,
        )
        if blockers:
            raise ValueError("Current stage still has unresolved blockers.")

    def collect_blockers(
        self,
        project: ProcurementProject,
        tasks: list[ProjectTask],
        artifacts: list[ProjectArtifact],
        vendors: list[VendorCandidate],
        current_stage: str,
    ) -> list[str]:
        del vendors
        if project.status in {"cancelled", "completed"}:
            return []
        blockers: list[str] = []
        if current_stage == ProcurementStage.business_draft.value:
            for item in self.build_application_checks(project):
                if not item.checked:
                    blockers.append(f"采购申请未完成：{item.label}")
            return blockers
        for task in tasks:
            if task.stage == current_stage and task.required and task.status != "done":
                blockers.append(f"Task pending: {task.title}")
        if current_stage != ProcurementStage.legal_review.value:
            for artifact in artifacts:
                if artifact.stage != current_stage or not artifact.required:
                    continue
                if artifact.status not in {"provided", "approved"}:
                    blockers.append(f"Artifact missing: {artifact.title}")
        if current_stage == ProcurementStage.procurement_sourcing.value and not project.selected_vendor_id:
            blockers.append("Target vendor has not been selected.")
        if current_stage == ProcurementStage.legal_review.value:
            if not project.selected_vendor_id:
                blockers.append("No selected vendor is attached to legal review.")
            blockers.extend(self.collect_legal_material_blockers(artifacts, project.selected_vendor_id))
        if current_stage == ProcurementStage.final_approval.value and not project.selected_vendor_id:
            blockers.append("Final approval requires a selected vendor.")
        return blockers

    def has_stage_artifact(
        self,
        artifacts: list[ProjectArtifact],
        stage: str,
        artifact_type: str | tuple[str, ...],
        linked_vendor_id: str,
    ) -> bool:
        artifact_types = {artifact_type} if isinstance(artifact_type, str) else set(artifact_type)
        for artifact in artifacts:
            if artifact.stage != stage or artifact.artifact_type not in artifact_types:
                continue
            if linked_vendor_id and artifact.linked_vendor_id not in {"", linked_vendor_id}:
                continue
            if artifact.status in {"provided", "approved"}:
                return True
        return False

    def refresh_active_stage_blocking_reason(self, db: Session, project: ProcurementProject) -> None:
        active_record = self.repository.get_active_stage_record(db, project.id)
        if active_record is None:
            return
        self.normalize_optional_approval_stage_requirements(db, project, project.current_stage)
        self.sync_business_draft_form_state(db, project)
        blockers = self.collect_blockers(
            project,
            self.repository.list_tasks(db, project.id),
            self.repository.list_artifacts(db, project.id),
            self.repository.list_vendor_candidates(db, project.id),
            project.current_stage,
        )
        active_record.blocking_reason = " | ".join(blockers[:5]) if blockers else ""
