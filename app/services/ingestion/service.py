from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import hashlib
from queue import Queue
import re
from threading import Lock
from pathlib import Path
import uuid

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import BASE_DIR, Settings
from app.core.security import expand_role_scope, normalize_roles
from app.models.entities import DocumentVersion, IndexingTaskStatus, ProjectArtifact
from app.repositories.document_repository import DocumentRepository
from app.schemas.knowledge import (
    DeleteKnowledgeSourcesResponse,
    IndexingTaskRead,
    KnowledgeSourceRead,
    KnowledgeUploadResponse,
    ProcurementBaselineRebuildResponse,
    ReindexResponse,
)
from app.services.ingestion.chunking import semantic_chunk_sections
from app.services.ingestion.connectors import DocumentParser
from app.services.retrieval.embeddings import EmbeddingService


class IngestionService:
    _INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1F]+')
    ALLOWED_UPLOAD_SUFFIXES = {".md", ".markdown", ".csv", ".pdf", ".docx", ".txt"}

    def __init__(
        self,
        *,
        settings: Settings,
        repository: DocumentRepository,
        parser: DocumentParser,
        embedding_service: EmbeddingService,
        session_factory: sessionmaker,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.parser = parser
        self.embedding_service = embedding_service
        self.session_factory = session_factory
        self._task_event_lock = Lock()
        self._task_event_history: dict[str, deque[dict[str, object]]] = {}
        self._task_subscribers: dict[str, list[Queue[dict[str, object]]]] = {}

    def submit_ingestion(
        self,
        db: Session,
        *,
        name: str,
        data: bytes,
        allowed_roles: str | list[str] | None = None,
        tags: str | None = None,
        source_path: str = "",
        remote_url: str | None = None,
    ) -> KnowledgeUploadResponse:
        source_type = self.parser.detect_source_type(name, remote_url)
        sha256 = hashlib.sha256(data if data else (remote_url or name).encode("utf-8")).hexdigest()
        role_scope = expand_role_scope(allowed_roles)
        document, document_version, duplicate = self.repository.create_or_update_document_stub(
            db,
            title=Path(name).name,
            source_type=source_type,
            source_path=source_path or remote_url or "",
            sha256=sha256,
            allowed_roles=",".join(role_scope),
            tags=tags or "",
            status=IndexingTaskStatus.uploaded.value,
        )
        task = self.repository.create_indexing_task(
            db,
            document_id=document.id,
            document_version_id=document_version.id,
            source_name=Path(name).name,
            source_type=source_type,
            source_path=source_path or "",
            remote_url=remote_url or "",
            sha256=sha256,
            allowed_roles=",".join(role_scope),
            tags=tags or "",
            status=IndexingTaskStatus.indexed.value if duplicate else IndexingTaskStatus.uploaded.value,
            duplicate=duplicate,
        )
        self._publish_task_event(
            task.id,
            event="task_submitted",
            message="文档已加入索引队列。",
            task=self._to_task_payload(task),
        )
        return KnowledgeUploadResponse(
            task_id=task.id,
            source=self._to_source_read(document),
            chunk_count=task.chunk_count,
            duplicate=duplicate,
        )

    def run_indexing_task(self, task_id: str, *, raise_on_failure: bool = False) -> None:
        db = self.session_factory()
        try:
            task = self.repository.get_indexing_task(db, task_id)
            if task is None or task.duplicate:
                return

            self.repository.update_indexing_task(db, task_id=task_id, status=IndexingTaskStatus.indexing.value)
            document = self.repository.get_document(db, task.document_id)
            document_version = db.get(DocumentVersion, task.document_version_id) if task.document_version_id else None
            if document is not None and (document_version is None or document.version == document_version.version):
                document.status = IndexingTaskStatus.indexing.value
                document.parse_status = IndexingTaskStatus.indexing.value
            db.commit()
            refreshed_task = self.repository.get_indexing_task(db, task_id)
            self._publish_task_event(
                task_id,
                event="task_progress",
                stage="indexing",
                message="开始解析文档。",
                task=self._to_task_payload(refreshed_task),
            )

            final_source_path = task.source_path or task.remote_url
            if task.remote_url:
                if not self.settings.allow_remote_ingestion:
                    raise ValueError("Remote URL ingestion is disabled by configuration.")
                data = b""
                source_type, sections = self.parser.parse_bytes(
                    name=task.source_name, data=data, remote_url=task.remote_url
                )
            else:
                source_type, sections, final_source_path = self._parse_local_task_source(task_id=task_id, task=task)
            self._publish_task_event(
                task_id,
                event="task_progress",
                stage="parsed",
                message=f"解析完成，共提取 {len(sections)} 个段落。",
                task=self._to_task_payload(refreshed_task),
                progress={"current": len(sections), "total": len(sections), "unit": "sections"},
            )

            chunks = semantic_chunk_sections(sections)
            self._publish_task_event(
                task_id,
                event="task_progress",
                stage="chunked",
                message=f"切分完成，共生成 {len(chunks)} 个片段。",
                task=self._to_task_payload(refreshed_task),
                progress={"current": len(chunks), "total": len(chunks), "unit": "chunks"},
            )

            progress_interval = max(len(chunks) // 4, 1)
            for index, chunk in enumerate(chunks, start=1):
                passage = "\n".join(
                    part
                    for part in (
                        task.source_name,
                        str(chunk.get("heading", "")),
                        str(chunk["content"]),
                    )
                    if part.strip()
                )
                chunk["embedding"] = self.embedding_service.embed_passage(passage)
                if index == 1 or index == len(chunks) or index % progress_interval == 0:
                    self._publish_task_event(
                        task_id,
                        event="task_progress",
                        stage="embedding",
                        message=f"正在生成向量：{index}/{len(chunks)}。",
                        task=self._to_task_payload(refreshed_task),
                        progress={"current": index, "total": len(chunks), "unit": "chunks"},
                    )

            self.repository.finalize_document_index(
                db,
                document_id=task.document_id,
                document_version_id=task.document_version_id,
                chunks=chunks,
                source_type=source_type,
                source_path=final_source_path,
                allowed_roles=task.allowed_roles,
                tags=task.tags,
            )
            self.repository.update_indexing_task(
                db,
                task_id=task_id,
                status=IndexingTaskStatus.indexed.value,
                chunk_count=len(chunks),
                last_error="",
            )
            db.commit()
            finalized_task = self.repository.get_indexing_task(db, task_id)
            self._publish_task_event(
                task_id,
                event="task_completed",
                stage="indexed",
                message=f"索引完成，共写入 {len(chunks)} 个片段。",
                task=self._to_task_payload(finalized_task),
                progress={"current": len(chunks), "total": len(chunks), "unit": "chunks"},
            )
        except Exception as exc:
            task = self.repository.get_indexing_task(db, task_id)
            if task is not None:
                self.repository.update_indexing_task(
                    db,
                    task_id=task_id,
                    status=IndexingTaskStatus.failed.value,
                    last_error=str(exc),
                )
                if task.document_id:
                    self.repository.mark_document_failed(
                        db,
                        document_id=task.document_id,
                        document_version_id=task.document_version_id,
                        error=str(exc),
                    )
                db.commit()
                failed_task = self.repository.get_indexing_task(db, task_id)
                self._publish_task_event(
                    task_id,
                    event="task_failed",
                    stage="failed",
                    message=f"索引失败：{exc}",
                    task=self._to_task_payload(failed_task),
                )
            if raise_on_failure:
                raise
        finally:
            db.close()

    def run_project_artifact_indexing_task(
        self,
        task_id: str,
        project_id: str,
        artifact_id: str,
        *,
        raise_on_failure: bool = False,
    ) -> None:
        indexing_error: Exception | None = None
        try:
            self.run_indexing_task(task_id, raise_on_failure=raise_on_failure)
        except Exception as exc:
            indexing_error = exc
        db = self.session_factory()
        try:
            task = self.repository.get_indexing_task(db, task_id)
            artifact = db.get(ProjectArtifact, artifact_id)
            if task is None or artifact is None or artifact.project_id != project_id:
                return
            if artifact.document_id and artifact.document_id != task.document_id:
                return
            if task.status == IndexingTaskStatus.indexed.value:
                artifact.status = "provided"
                artifact.document_id = task.document_id
                artifact.notes = self._build_project_artifact_note(artifact, task.source_name, completed=True)
                db.commit()
                self._publish_task_event(
                    task_id,
                    event="artifact_ready",
                    stage="indexed",
                    message="合同 OCR/索引完成，可以开始法务审查。",
                    task=self._to_task_payload(task),
                    progress={"current": task.chunk_count, "total": task.chunk_count, "unit": "chunks"},
                )
            elif task.status == IndexingTaskStatus.failed.value:
                artifact.status = "uploaded"
                artifact.notes = self._build_project_artifact_note(
                    artifact, task.source_name, completed=False, error=task.last_error
                )
                db.commit()
                self._publish_task_event(
                    task_id,
                    event="artifact_failed",
                    stage="failed",
                    message="合同 OCR/索引失败，请重新上传清晰的 PDF。",
                    task=self._to_task_payload(task),
                )
        finally:
            db.close()
        if indexing_error is not None:
            raise indexing_error

    def persist_upload(self, name: str, data: bytes) -> str:
        digest = hashlib.sha256(data).hexdigest()
        upload_dir = self.settings.storage_dir / digest[:2] / digest[2:4]
        upload_dir.mkdir(parents=True, exist_ok=True)
        safe_name = self._sanitize_filename(name)
        target = upload_dir / f"{uuid.uuid4().hex}_{safe_name}"
        temporary = target.with_suffix(f"{target.suffix}.part")
        temporary.write_bytes(data)
        temporary.replace(target)
        return str(target)

    def validate_upload(self, name: str, data: bytes, *, allowed_suffixes: set[str] | None = None) -> None:
        if not data:
            raise ValueError("Uploaded file is empty.")
        if len(data) > self.settings.max_upload_bytes:
            limit_mb = round(self.settings.max_upload_bytes / (1024 * 1024), 1)
            raise ValueError(f"Uploaded file exceeds the {limit_mb} MB limit.")
        suffix = Path(name or "").suffix.lower()
        allowed = allowed_suffixes or self.ALLOWED_UPLOAD_SUFFIXES
        if suffix not in allowed:
            raise ValueError(f"Unsupported file type: {suffix or 'missing extension'}.")

    def list_sources(self, db: Session) -> list[KnowledgeSourceRead]:
        return [self._to_source_read(document) for document in self.repository.list_documents(db)]

    def get_task(self, db: Session, task_id: str) -> IndexingTaskRead | None:
        task = self.repository.get_indexing_task(db, task_id)
        if task is None:
            return None
        return IndexingTaskRead.model_validate(task)

    def subscribe_task_events(self, task_id: str) -> Queue[dict[str, object]]:
        subscriber: Queue[dict[str, object]] = Queue()
        with self._task_event_lock:
            self._task_subscribers.setdefault(task_id, []).append(subscriber)
            history = list(self._task_event_history.get(task_id, ()))
        for payload in history:
            subscriber.put(payload)
        return subscriber

    def unsubscribe_task_events(self, task_id: str, subscriber: Queue[dict[str, object]]) -> None:
        with self._task_event_lock:
            subscribers = self._task_subscribers.get(task_id, [])
            remaining = [item for item in subscribers if item is not subscriber]
            if remaining:
                self._task_subscribers[task_id] = remaining
            else:
                self._task_subscribers.pop(task_id, None)

    def reindex(self, db: Session, document_ids: list[str]) -> ReindexResponse:
        documents = (
            self.repository.get_documents(db, document_ids) if document_ids else self.repository.list_documents(db)
        )
        task_ids: list[str] = []
        for document in documents:
            document_version = self.repository.get_current_document_version(db, document)
            if document_version is None:
                continue
            task = self.repository.create_indexing_task(
                db,
                document_id=document.id,
                document_version_id=document_version.id,
                source_name=document.title,
                source_type=document.source_type,
                source_path=document.source_path if not document.source_path.startswith("http") else "",
                remote_url=document.source_path if document.source_path.startswith("http") else "",
                sha256=document.sha256,
                allowed_roles=document.allowed_roles,
                tags=document.tags,
                status=IndexingTaskStatus.uploaded.value,
                duplicate=False,
            )
            document.status = IndexingTaskStatus.uploaded.value
            document.parse_status = IndexingTaskStatus.uploaded.value
            document.last_error = ""
            task_ids.append(task.id)
        db.flush()
        return ReindexResponse(reindexed=len(task_ids), failed=0, skipped=0, task_ids=task_ids)

    def delete_sources(self, db: Session, document_ids: list[str]) -> DeleteKnowledgeSourcesResponse:
        documents = self.repository.get_documents(db, document_ids)
        protected: list[str] = []
        removable_ids: list[str] = []

        for document in documents:
            tag_set = {tag.strip() for tag in (document.tags or "").split(",") if tag.strip()}
            if "project_artifact" in tag_set:
                protected.append(document.title)
                continue
            removable_ids.append(document.id)
            self._delete_local_source_file(document.source_path)

        deleted = self.repository.delete_documents(db, removable_ids)
        db.flush()
        return DeleteKnowledgeSourcesResponse(
            deleted=deleted,
            skipped=max(len(document_ids) - deleted, 0),
            protected_titles=protected,
        )

    def rebuild_procurement_baseline(self, db: Session) -> ProcurementBaselineRebuildResponse:
        baseline_files = sorted((BASE_DIR / "data").glob("procurement_cn_*"))
        if not baseline_files:
            raise ValueError("No procurement baseline files found under data directory.")

        existing_documents = self.repository.list_documents(db)
        removed_documents = self.repository.delete_documents(db, [document.id for document in existing_documents])

        task_ids: list[str] = []
        retained_titles: list[str] = []
        for path in baseline_files:
            response = self.submit_ingestion(
                db,
                name=path.name,
                data=path.read_bytes(),
                allowed_roles="employee",
                tags="baseline,procurement",
                source_path=str(path),
            )
            task_ids.append(response.task_id)
            retained_titles.append(path.name)

        return ProcurementBaselineRebuildResponse(
            removed_documents=removed_documents,
            uploaded_documents=len(retained_titles),
            task_ids=task_ids,
            retained_titles=retained_titles,
        )

    def _to_source_read(self, document) -> KnowledgeSourceRead:
        return KnowledgeSourceRead(
            id=document.id,
            title=document.title,
            source_type=document.source_type,
            allowed_roles=normalize_roles(document.allowed_roles.split(",")),
            tags=[tag for tag in document.tags.split(",") if tag],
            parse_status=document.parse_status,
            status=document.status,
            version=document.version,
            last_error=document.last_error or "",
            updated_at=document.updated_at,
        )

    @classmethod
    def _sanitize_filename(cls, name: str) -> str:
        original = Path(name or "upload.bin").name.strip()
        suffix = Path(original).suffix or ".bin"
        stem = Path(original).stem or "upload"
        stem = cls._INVALID_FILENAME_CHARS.sub("_", stem).strip(" .")
        suffix = cls._INVALID_FILENAME_CHARS.sub("_", suffix).strip(" .")
        if not suffix.startswith("."):
            suffix = f".{suffix}" if suffix else ".bin"
        if not stem:
            stem = "upload"
        return f"{stem}{suffix}"

    def _delete_local_source_file(self, source_path: str) -> None:
        normalized = (source_path or "").strip()
        if not normalized or normalized.startswith("http"):
            return
        try:
            path = Path(normalized).resolve()
        except OSError:
            return
        storage_root = self.settings.storage_dir.resolve()
        data_root = (BASE_DIR / "data").resolve()
        if not path.exists() or not path.is_file():
            return
        if storage_root in path.parents or data_root in path.parents:
            try:
                path.unlink()
            except OSError:
                return

    def _parse_local_task_source(self, *, task_id: str, task) -> tuple[str, list, str]:
        path = Path(task.source_path)
        data = path.read_bytes()
        tag_set = {tag.strip() for tag in (task.tags or "").split(",") if tag.strip()}
        if task.source_type == "pdf" and "source_pdf" in tag_set:
            self._publish_task_event(
                task_id,
                event="task_progress",
                stage="ocr",
                message="正在解析 PDF；如页面没有可复制文本，将自动启用中文 OCR。",
                task=self._to_task_payload(task),
                progress={"current": 1, "total": 4, "unit": "stage"},
            )
            source_type, markdown_text = self.parser.parse_bytes_to_markdown(name=task.source_name, data=data)
            if source_type != "pdf" or not markdown_text.strip():
                raise ValueError("Uploaded PDF could not be parsed into usable Markdown text.")
            markdown_path = path.with_name(f"{path.stem}_parsed.md")
            markdown_path.write_text(markdown_text, encoding="utf-8")
            markdown_name = f"{path.stem}_parsed.md"
            parsed_type, sections = self.parser.parse_bytes(name=markdown_name, data=markdown_text.encode("utf-8"))
            return parsed_type, sections, str(markdown_path)

        source_type, sections = self.parser.parse_bytes(name=task.source_name, data=data, remote_url=None)
        return source_type, sections, str(path)

    @staticmethod
    def _build_project_artifact_note(
        artifact: ProjectArtifact, source_name: str, *, completed: bool, error: str = ""
    ) -> str:
        if completed:
            if artifact.artifact_type == "our_procurement_contract":
                return f"已上传 PDF：{source_name}，并完成 OCR/Markdown 解析和索引，可作为法务对比基准。"
            if artifact.artifact_type == "counterparty_redline_contract":
                return f"已上传 PDF：{source_name}，并完成 OCR/Markdown 解析和索引，可用于红线对比。"
            return f"已上传 PDF：{source_name}，并完成 OCR/Markdown 解析和索引。"
        suffix = f"失败原因：{error}" if error else "请重新上传清晰的 PDF。"
        return f"已上传 PDF：{source_name}，后台 OCR/索引未完成。{suffix}"

    def _publish_task_event(
        self,
        task_id: str,
        *,
        event: str,
        message: str,
        task: dict[str, object] | None = None,
        stage: str = "",
        progress: dict[str, object] | None = None,
    ) -> None:
        payload = {
            "event": event,
            "message": message,
            "stage": stage,
            "task": task or {},
            "progress": progress or {},
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        with self._task_event_lock:
            history = self._task_event_history.setdefault(task_id, deque(maxlen=24))
            history.append(payload)
            for subscriber in list(self._task_subscribers.get(task_id, [])):
                subscriber.put(payload)

    @staticmethod
    def _to_task_payload(task) -> dict[str, object]:
        if task is None:
            return {}
        return IndexingTaskRead.model_validate(task).model_dump(mode="json")
