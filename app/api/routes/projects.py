from __future__ import annotations

import asyncio
import json
from pathlib import Path
from queue import Empty, Queue

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_current_user,
    get_db,
    get_ingestion_service,
    get_project_service,
    get_task_dispatcher,
)
from app.schemas.auth import UserProfileRead
from app.schemas.knowledge import IndexingTaskRead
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
    VendorCandidateCreate,
    VendorCandidateRead,
    VendorReviewRequest,
    VendorReviewResult,
    VendorSelectRequest,
)
from app.schemas.project_core import ProjectOverviewRead
from app.schemas.project_stage import ProjectStageContextRead, ProjectStageDefinitionRead
from app.services.ingestion.service import IngestionService
from app.services.project_service import ProjectService
from app.services.task_queue import TaskDispatcher


router = APIRouter(prefix="/projects", tags=["projects"])
LEGAL_CONTRACT_UPLOAD_SUFFIXES = {".pdf"}


def _format_sse(event: str, payload: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _require_project_artifact_task(
    db: Session,
    *,
    project_service: ProjectService,
    ingestion_service: IngestionService,
    project_id: str,
    artifact_id: str,
    task_id: str,
    current_user: UserProfileRead,
) -> IndexingTaskRead:
    project_service.get_project_detail_for_user(db, project_id, current_user)
    artifact = project_service.repository.get_artifact(db, artifact_id)
    if artifact is None or artifact.project_id != project_id:
        raise HTTPException(status_code=404, detail="Project artifact not found.")
    task = ingestion_service.get_task(db, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Indexing task not found.")
    if artifact.document_id and task.document_id != artifact.document_id:
        raise HTTPException(status_code=404, detail="Indexing task not found for this artifact.")
    return task


@router.get("", response_model=list[ProjectSummaryRead])
def list_projects(
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> list[ProjectSummaryRead]:
    return project_service.list_projects_for_user(db, current_user)


@router.get("/stages", response_model=list[ProjectStageDefinitionRead])
def list_project_stages(
    project_service: ProjectService = Depends(get_project_service),
    _current_user: UserProfileRead = Depends(get_current_user),
) -> list[ProjectStageDefinitionRead]:
    """Canonical public workflow; legacy compatibility stages are intentionally hidden."""
    return project_service.get_stage_catalog()


@router.post("", response_model=ProjectOverviewRead)
def create_project(
    payload: ProjectCreate,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectOverviewRead:
    try:
        project_service.assert_can_create_project(current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    detail = project_service.create_project(
        db,
        payload,
        created_by_user_id=current_user.id,
        requester_name=current_user.display_name,
        department=current_user.department,
    )
    return project_service.get_project_overview_for_user(db, detail.id, current_user)


@router.post("/demo", response_model=ProjectOverviewRead)
def create_demo_project(
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectOverviewRead:
    try:
        project_service.assert_can_create_demo_project(current_user)
        detail = project_service.create_demo_project(db, created_by_user_id=current_user.id)
        return project_service.get_project_overview_for_user(db, detail.id, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/{project_id}", response_model=ProjectOverviewRead)
def get_project(
    project_id: str,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectOverviewRead:
    try:
        return project_service.get_project_overview_for_user(db, project_id, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{project_id}/workspace", response_model=ProjectDetailRead)
def get_project_workspace(
    project_id: str,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectDetailRead:
    """Role workspace with tasks, artifacts, vendors, risks and decisions."""
    try:
        return project_service.get_project_detail_for_user(db, project_id, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{project_id}/stage-context", response_model=ProjectStageContextRead)
def get_project_stage_context(
    project_id: str,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectStageContextRead:
    """Current owner, boundaries, readiness and next gate for one project."""
    try:
        return project_service.get_project_stage_context_for_user(db, project_id, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/{project_id}", response_model=ProjectDetailRead)
def update_project(
    project_id: str,
    payload: ProjectUpdate,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectDetailRead:
    try:
        project_service.assert_can_manage_stage(db, project_id, current_user, "update")
        detail = project_service.update_project(db, project_id, payload)
        return project_service.get_project_detail_for_user(db, detail.id, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/submit", response_model=ProjectDetailRead)
def submit_project(
    project_id: str,
    payload: ProjectSubmitRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectDetailRead:
    try:
        project_service.assert_can_manage_stage(db, project_id, current_user, "submit")
        detail = project_service.submit_project(
            db,
            project_id,
            payload.model_copy(update={"actor_role": current_user.role}),
        )
        return project_service.get_project_detail_for_user(db, detail.id, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/withdraw", response_model=ProjectDetailRead)
def withdraw_project(
    project_id: str,
    payload: ProjectWithdrawRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectDetailRead:
    try:
        project_service.assert_can_manage_stage(db, project_id, current_user, "withdraw")
        detail = project_service.withdraw_project(
            db,
            project_id,
            payload.model_copy(update={"actor_role": current_user.role}),
        )
        return project_service.get_project_detail_for_user(db, detail.id, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/manager-decision", response_model=ProjectDetailRead)
def manager_decision(
    project_id: str,
    payload: ProjectManagerDecisionRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectDetailRead:
    try:
        project_service.assert_can_manage_stage(
            db,
            project_id,
            current_user,
            "manager_approve" if payload.decision == "approve" else "manager_return",
        )
        detail = project_service.manager_decision(
            db,
            project_id,
            payload.model_copy(update={"actor_role": current_user.role}),
        )
        return project_service.get_project_detail_for_user(db, detail.id, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/tasks", response_model=ProjectTaskRead)
def create_task(
    project_id: str,
    payload: ProjectTaskCreate,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectTaskRead:
    try:
        project_service.assert_can_work_on_current_stage(db, project_id, current_user)
        return project_service.create_task(db, project_id, payload)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/{project_id}/tasks/{task_id}", response_model=ProjectTaskRead)
def update_task(
    project_id: str,
    task_id: str,
    payload: ProjectTaskUpdate,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectTaskRead:
    try:
        project_service.assert_can_work_on_current_stage(db, project_id, current_user)
        return project_service.update_task(db, project_id, task_id, payload)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{project_id}/artifacts/{artifact_id}/upload", response_model=ProjectArtifactRead)
async def upload_project_artifact(
    project_id: str,
    artifact_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    ingestion_service: IngestionService = Depends(get_ingestion_service),
    task_dispatcher: TaskDispatcher = Depends(get_task_dispatcher),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectArtifactRead:
    try:
        project_service.assert_can_work_on_current_stage(db, project_id, current_user)
        project_service.get_project_detail_for_user(db, project_id, current_user)
        artifact = project_service.repository.get_artifact(db, artifact_id)
        if artifact is None or artifact.project_id != project_id:
            raise ValueError("Project artifact not found.")

        original_name = Path(file.filename or "contract.bin").name
        suffix = Path(original_name).suffix.lower()
        if suffix not in LEGAL_CONTRACT_UPLOAD_SUFFIXES:
            raise ValueError("Legal contract upload currently supports only .pdf files.")
        file_bytes = await file.read()
        ingestion_service.validate_upload(original_name, file_bytes, allowed_suffixes=LEGAL_CONTRACT_UPLOAD_SUFFIXES)

        stored_name = f"{project_id}_{artifact_id}_{original_name}"
        stored_path = ingestion_service.persist_upload(stored_name, file_bytes)
        source = ingestion_service.submit_ingestion(
            db,
            name=f"[{project_id[:8]}] {artifact.title}.pdf",
            data=file_bytes,
            allowed_roles="manager,procurement,legal,admin",
            tags=f"project_artifact,{project_id},{artifact.artifact_type},legal_contract,source_pdf",
            source_path=stored_path,
        )
        db.commit()

        if artifact.artifact_type == "our_procurement_contract":
            artifact_note = f"已上传 PDF：{original_name}，后台正在进行中文 OCR/Markdown 解析和索引。"
        elif artifact.artifact_type == "counterparty_redline_contract":
            artifact_note = (
                f"已上传 PDF：{original_name}，后台正在进行中文 OCR/Markdown 解析和索引，完成后可与我方合同对比。"
            )
        else:
            artifact_note = f"已上传 PDF：{original_name}，后台正在进行中文 OCR/Markdown 解析和索引。"

        upload_status = "provided" if source.duplicate else "uploaded"
        artifact_read = project_service.update_artifact(
            db,
            project_id,
            artifact_id,
            ProjectArtifactUpdate(
                status=upload_status,
                document_id=source.source.id,
                notes=artifact_note,
            ),
        )
        if not source.duplicate:
            try:
                task_dispatcher.enqueue_project_artifact(
                    source.task_id,
                    project_id,
                    artifact_id,
                )
            except Exception as exc:
                raise HTTPException(
                    status_code=503,
                    detail=f"Indexing queue is unavailable: {type(exc).__name__}",
                ) from exc
        return artifact_read.model_copy(
            update={
                "indexing_task_id": source.task_id,
                "indexing_status": "indexed" if source.duplicate else "uploaded",
                "indexing_duplicate": source.duplicate,
            }
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{project_id}/artifacts/{artifact_id}/upload-tasks/{task_id}", response_model=IndexingTaskRead)
def get_project_artifact_upload_task(
    project_id: str,
    artifact_id: str,
    task_id: str,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    ingestion_service: IngestionService = Depends(get_ingestion_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> IndexingTaskRead:
    return _require_project_artifact_task(
        db,
        project_service=project_service,
        ingestion_service=ingestion_service,
        project_id=project_id,
        artifact_id=artifact_id,
        task_id=task_id,
        current_user=current_user,
    )


@router.get("/{project_id}/artifacts/{artifact_id}/upload-tasks/{task_id}/stream")
async def stream_project_artifact_upload_task(
    project_id: str,
    artifact_id: str,
    task_id: str,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    ingestion_service: IngestionService = Depends(get_ingestion_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> StreamingResponse:
    task = _require_project_artifact_task(
        db,
        project_service=project_service,
        ingestion_service=ingestion_service,
        project_id=project_id,
        artifact_id=artifact_id,
        task_id=task_id,
        current_user=current_user,
    )

    async def event_generator():
        subscriber: Queue[dict[str, object]] = ingestion_service.subscribe_task_events(task_id)
        last_status = task.status
        try:
            yield _format_sse(
                "task",
                {
                    "event": "task_snapshot",
                    "message": "已连接合同解析任务进度。",
                    "stage": task.status,
                    "task": task.model_dump(mode="json"),
                    "progress": {},
                },
            )
            while True:
                try:
                    payload = await asyncio.to_thread(subscriber.get, True, 1.0)
                except Empty:
                    db.expire_all()
                    refreshed = ingestion_service.get_task(db, task_id)
                    if refreshed is not None and refreshed.status != last_status:
                        last_status = refreshed.status
                        yield _format_sse(
                            "task",
                            {
                                "event": "task_snapshot",
                                "message": "Task state refreshed from durable storage.",
                                "stage": refreshed.status,
                                "task": refreshed.model_dump(mode="json"),
                                "progress": {},
                            },
                        )
                        if refreshed.status in {"indexed", "failed"}:
                            break
                        continue
                    yield ": ping\n\n"
                    continue
                yield _format_sse("task", payload)
                if payload.get("event") in {"artifact_ready", "artifact_failed"}:
                    break
        finally:
            ingestion_service.unsubscribe_task_events(task_id, subscriber)

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(event_generator(), media_type="text/event-stream", headers=headers)


@router.get("/{project_id}/artifacts/{artifact_id}/preview", response_model=ProjectArtifactPreviewRead)
def get_project_artifact_preview(
    project_id: str,
    artifact_id: str,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectArtifactPreviewRead:
    try:
        project_service.get_project_detail_for_user(db, project_id, current_user)
        return project_service.get_artifact_preview(db, project_id, artifact_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/vendors", response_model=VendorCandidateRead)
def create_vendor(
    project_id: str,
    payload: VendorCandidateCreate,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> VendorCandidateRead:
    try:
        project_service.assert_can_manage_stage(db, project_id, current_user, "add_vendor")
        return project_service.create_vendor_candidate(db, project_id, payload)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/procurement-agent-review", response_model=ProcurementAgentReviewResult)
def procurement_agent_review(
    project_id: str,
    payload: ProcurementAgentReviewRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProcurementAgentReviewResult:
    try:
        project_service.assert_can_manage_stage(db, project_id, current_user, "review_vendor")
        return project_service.procurement_agent_review(
            db,
            project_id,
            payload.model_copy(update={"user_role": current_user.role}),
            current_user=current_user,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/procurement-agent-extract", response_model=ProcurementAgentExtractResult)
async def procurement_agent_extract(
    project_id: str,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    ingestion_service: IngestionService = Depends(get_ingestion_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProcurementAgentExtractResult:
    try:
        project_service.assert_can_manage_stage(db, project_id, current_user, "add_vendor")
        uploaded_files = []
        for item in files:
            if item.filename:
                content = await item.read()
                ingestion_service.validate_upload(item.filename, content)
                uploaded_files.append((item.filename, content))
        return project_service.extract_procurement_vendor_materials(
            db,
            project_id,
            uploaded_files=uploaded_files,
            current_user=current_user,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/procurement-agent-run", response_model=ProcurementAgentRunResult)
async def procurement_agent_run(
    project_id: str,
    files: list[UploadFile] = File(...),
    focus_points: str = Form(""),
    top_k: int = Form(6),
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    ingestion_service: IngestionService = Depends(get_ingestion_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProcurementAgentRunResult:
    try:
        project_service.assert_can_manage_stage(db, project_id, current_user, "review_vendor")
        uploaded_files = []
        for item in files:
            if item.filename:
                content = await item.read()
                ingestion_service.validate_upload(item.filename, content)
                uploaded_files.append((item.filename, content))
        return project_service.procurement_agent_run_from_materials(
            db,
            project_id,
            uploaded_files=uploaded_files,
            focus_points=focus_points,
            top_k=top_k,
            current_user=current_user,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/vendors/{vendor_id}/review", response_model=VendorReviewResult)
def review_vendor(
    project_id: str,
    vendor_id: str,
    payload: VendorReviewRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> VendorReviewResult:
    try:
        project_service.assert_can_manage_stage(db, project_id, current_user, "review_vendor")
        return project_service.review_vendor(
            db,
            project_id,
            vendor_id,
            payload.model_copy(update={"user_role": current_user.role}),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/vendors/{vendor_id}/select", response_model=ProjectDetailRead)
def select_vendor(
    project_id: str,
    vendor_id: str,
    payload: VendorSelectRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectDetailRead:
    try:
        project_service.assert_can_manage_stage(db, project_id, current_user, "select_vendor")
        detail = project_service.select_vendor(
            db,
            project_id,
            vendor_id,
            payload.model_copy(update={"actor_role": current_user.role}),
        )
        return project_service.get_project_detail_for_user(db, detail.id, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/artifacts", response_model=ProjectArtifactRead)
def create_artifact(
    project_id: str,
    payload: ProjectArtifactCreate,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectArtifactRead:
    try:
        project_service.assert_can_work_on_current_stage(db, project_id, current_user)
        return project_service.create_artifact(db, project_id, payload)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/{project_id}/artifacts/{artifact_id}", response_model=ProjectArtifactRead)
def update_artifact(
    project_id: str,
    artifact_id: str,
    payload: ProjectArtifactUpdate,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectArtifactRead:
    try:
        project_service.assert_can_work_on_current_stage(db, project_id, current_user)
        return project_service.update_artifact(db, project_id, artifact_id, payload)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{project_id}/legal/review", response_model=ProjectLegalReviewResult)
def legal_review(
    project_id: str,
    payload: ProjectLegalReviewRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectLegalReviewResult:
    try:
        project_service.assert_can_manage_stage(db, project_id, current_user, "review_legal")
        return project_service.legal_review(
            db,
            project_id,
            payload.model_copy(update={"user_role": current_user.role}),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/legal-decision", response_model=ProjectDetailRead)
def legal_decision(
    project_id: str,
    payload: ProjectLegalDecisionRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectDetailRead:
    try:
        project_service.assert_can_manage_stage(
            db,
            project_id,
            current_user,
            "legal_approve" if payload.decision == "approve" else "return_to_procurement",
        )
        detail = project_service.legal_decision(
            db,
            project_id,
            payload.model_copy(update={"actor_role": current_user.role}),
        )
        return project_service.get_project_detail_for_user(db, detail.id, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/return-to-procurement", response_model=ProjectDetailRead)
def return_to_procurement(
    project_id: str,
    payload: ProjectWithdrawRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectDetailRead:
    try:
        project_service.assert_can_manage_stage(db, project_id, current_user, "return_to_procurement")
        detail = project_service.legal_decision(
            db,
            project_id,
            ProjectLegalDecisionRequest(decision="return", actor_role=current_user.role, reason=payload.reason),
        )
        return project_service.get_project_detail_for_user(db, detail.id, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/final-approve", response_model=ProjectDetailRead)
def final_approve(
    project_id: str,
    payload: ProjectFinalApproveRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectDetailRead:
    try:
        project_service.assert_can_manage_stage(db, project_id, current_user, "final_approve")
        detail = project_service.final_approve(
            db,
            project_id,
            payload.model_copy(update={"actor_role": current_user.role}),
        )
        return project_service.get_project_detail_for_user(db, detail.id, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/final-return", response_model=ProjectDetailRead)
def final_return(
    project_id: str,
    payload: ProjectFinalReturnRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectDetailRead:
    try:
        project_service.assert_can_manage_stage(
            db,
            project_id,
            current_user,
            "final_return_legal" if payload.target_stage == "legal_review" else "final_return_procurement",
        )
        detail = project_service.final_return(
            db,
            project_id,
            payload.model_copy(update={"actor_role": current_user.role}),
        )
        return project_service.get_project_detail_for_user(db, detail.id, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/cancel", response_model=ProjectDetailRead)
def cancel_project(
    project_id: str,
    payload: ProjectCancelRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectDetailRead:
    try:
        project_service.assert_can_manage_stage(db, project_id, current_user, "cancel")
        detail = project_service.cancel_project(
            db,
            project_id,
            payload.model_copy(update={"actor_role": current_user.role}),
        )
        return project_service.get_project_detail_for_user(db, detail.id, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}/sign", response_model=ProjectDetailRead)
def sign_project(
    project_id: str,
    payload: ProjectSignRequest,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> ProjectDetailRead:
    try:
        project_service.assert_can_manage_stage(db, project_id, current_user, "sign")
        detail = project_service.sign_project(
            db,
            project_id,
            payload.model_copy(update={"actor_role": current_user.role}),
        )
        return project_service.get_project_detail_for_user(db, detail.id, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{project_id}/timeline", response_model=list[ProjectTimelineEvent])
def get_timeline(
    project_id: str,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> list[ProjectTimelineEvent]:
    try:
        project_service.assert_can_view_project(db, project_id, current_user)
        return project_service.get_timeline(db, project_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{project_id}/risks", response_model=list[ProjectRiskRead])
def list_risks(
    project_id: str,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
    current_user: UserProfileRead = Depends(get_current_user),
) -> list[ProjectRiskRead]:
    try:
        project_service.assert_can_view_project(db, project_id, current_user)
        return project_service.list_risks(db, project_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
