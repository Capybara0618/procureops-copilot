from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import (
    Chunk,
    Document,
    ProjectArtifact,
)
from app.repositories.project_repository import ProjectRepository
from app.schemas.project import (
    ProjectArtifactCreate,
    ProjectArtifactPreviewRead,
    ProjectArtifactRead,
    ProjectArtifactUpdate,
    ProjectRiskRead,
    ProjectTaskCreate,
    ProjectTaskRead,
    ProjectTaskUpdate,
    ProjectTimelineEvent,
)
from app.services.ingestion.connectors import DocumentParser
from app.services.project_workflow import ProjectWorkflowService


from app.services.project_review_support import ProjectReviewSupport


class ProjectWorkspaceService(ProjectReviewSupport):
    def __init__(
        self,
        *,
        repository: ProjectRepository,
        workflow: ProjectWorkflowService,
    ) -> None:
        super().__init__(repository=repository, workflow=workflow)
        self.document_parser = DocumentParser()

    def get_artifact(self, db: Session, project_id: str, artifact_id: str) -> ProjectArtifact | None:
        artifact = self.repository.get_artifact(db, artifact_id)
        if artifact is None or artifact.project_id != project_id:
            return None
        return artifact

    def create_task(self, db: Session, project_id: str, payload: ProjectTaskCreate) -> ProjectTaskRead:
        project = self._require_project(db, project_id)
        task = self.repository.create_task(
            db,
            project_id=project.id,
            stage=payload.stage,
            task_type=payload.task_type,
            title=payload.title,
            details=payload.details,
            assignee_role=payload.assignee_role,
            required=payload.required,
        )
        self.workflow.refresh_active_stage_blocking_reason(db, project)
        db.commit()
        return ProjectTaskRead.model_validate(task)

    def update_task(self, db: Session, project_id: str, task_id: str, payload: ProjectTaskUpdate) -> ProjectTaskRead:
        project = self._require_project(db, project_id)
        task = self.repository.get_task(db, task_id)
        if task is None or task.project_id != project_id:
            raise ValueError("Project task not found.")
        task.status = payload.status
        self.workflow.refresh_active_stage_blocking_reason(db, project)
        db.commit()
        db.refresh(task)
        return ProjectTaskRead.model_validate(task)

    def create_artifact(self, db: Session, project_id: str, payload: ProjectArtifactCreate) -> ProjectArtifactRead:
        project = self._require_project(db, project_id)
        artifact = self.repository.create_artifact(
            db,
            project_id=project.id,
            stage=payload.stage,
            artifact_type=payload.artifact_type,
            title=payload.title,
            required=payload.required,
            document_id=payload.document_id,
            linked_vendor_id=payload.linked_vendor_id,
            direction=payload.direction,
            version_no=payload.version_no,
            status=payload.status,
            notes=payload.notes,
        )
        self.workflow.refresh_active_stage_blocking_reason(db, project)
        db.commit()
        return ProjectArtifactRead.model_validate(artifact)

    def update_artifact(
        self, db: Session, project_id: str, artifact_id: str, payload: ProjectArtifactUpdate
    ) -> ProjectArtifactRead:
        project = self._require_project(db, project_id)
        artifact = self.repository.get_artifact(db, artifact_id)
        if artifact is None or artifact.project_id != project_id:
            raise ValueError("Project artifact not found.")
        artifact.status = payload.status
        if payload.notes is not None:
            artifact.notes = payload.notes
        if payload.direction is not None:
            artifact.direction = payload.direction
        if payload.version_no is not None:
            artifact.version_no = payload.version_no
        if payload.document_id:
            artifact.document_id = payload.document_id
        if payload.linked_vendor_id:
            artifact.linked_vendor_id = payload.linked_vendor_id
        self.workflow.refresh_active_stage_blocking_reason(db, project)
        db.commit()
        db.refresh(artifact)
        return ProjectArtifactRead.model_validate(artifact)

    def get_artifact_preview(self, db: Session, project_id: str, artifact_id: str) -> ProjectArtifactPreviewRead:
        project = self._require_project(db, project_id)
        artifact = self.repository.get_artifact(db, artifact_id)
        if artifact is None or artifact.project_id != project.id:
            raise ValueError("Project artifact not found.")
        if not artifact.document_id:
            raise ValueError("This artifact has not uploaded a contract file yet.")

        document = db.get(Document, artifact.document_id)
        if document is None:
            raise ValueError("Artifact document not found.")

        text_content = self._build_artifact_preview_text(db, document)
        return ProjectArtifactPreviewRead(
            artifact_id=artifact.id,
            document_id=artifact.document_id,
            title=artifact.title,
            source_title=document.title,
            text_content=text_content,
            content_excerpt=text_content[:400],
        )

    def _build_artifact_preview_text(self, db: Session, document: Document) -> str:
        source_path = (document.source_path or "").strip()
        if source_path:
            path = Path(source_path)
            if path.exists() and path.is_file():
                try:
                    source_name = path.name or document.title or "artifact.txt"
                    _, sections = self.document_parser.parse_bytes(name=source_name, data=path.read_bytes())
                    text = "\n\n".join(section.content.strip() for section in sections if section.content.strip())
                    if text:
                        return text[:12000]
                except Exception:
                    pass

        chunks = list(
            db.scalars(
                select(Chunk).where(Chunk.document_id == document.id).order_by(Chunk.order_index.asc()).limit(30)
            )
        )
        return "\n\n".join(chunk.content.strip() for chunk in chunks if chunk.content.strip())[:12000]

    def get_timeline(self, db: Session, project_id: str) -> list[ProjectTimelineEvent]:
        project = self._require_project(db, project_id)
        events: list[ProjectTimelineEvent] = []
        for stage in self.repository.list_stage_records(db, project.id):
            events.append(
                ProjectTimelineEvent(
                    kind="stage",
                    stage=stage.stage,
                    title=f"{stage.action}: {stage.to_stage or stage.stage}",
                    summary=stage.reason or stage.blocking_reason or f"Owner: {stage.owner_role}",
                    created_at=stage.started_at,
                )
            )
        for decision in self.repository.list_decisions(db, project.id):
            events.append(
                ProjectTimelineEvent(
                    kind="decision",
                    stage=decision.stage,
                    title=decision.decision_type,
                    summary=(decision.decision_summary or decision.reason)[:220],
                    created_at=decision.created_at,
                    trace_id=decision.trace_id,
                )
            )
        for risk in self.repository.list_risks(db, project.id):
            events.append(
                ProjectTimelineEvent(
                    kind="risk",
                    stage=risk.stage,
                    title=f"{risk.severity.title()} risk: {risk.risk_type}",
                    summary=risk.summary,
                    created_at=risk.created_at,
                    trace_id=risk.trace_id,
                )
            )
        for archive in self.repository.list_archive_snapshots(db, project.id):
            events.append(
                ProjectTimelineEvent(
                    kind="archive",
                    stage=archive.stage,
                    title="archive_snapshot",
                    summary="项目已生成归档快照。",
                    created_at=archive.created_at,
                )
            )
        events.sort(key=lambda item: item.created_at)
        return events

    def list_risks(self, db: Session, project_id: str) -> list[ProjectRiskRead]:
        self._require_project(db, project_id)
        return [ProjectRiskRead.model_validate(risk) for risk in self.repository.list_risks(db, project_id)]
