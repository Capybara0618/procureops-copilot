from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.models.entities import Chunk, Document, DocumentVersion, IndexingTask, IndexingTaskStatus


class DocumentRepository:
    def is_pgvector_enabled(self, db: Session) -> bool:
        if db.bind is None or db.bind.dialect.name != "postgresql":
            return False
        result = db.execute(
            text(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_name = 'chunks' AND column_name = 'embedding_vector'
                """
            )
        ).first()
        return result is not None

    def list_documents(self, db: Session) -> list[Document]:
        statement = select(Document).order_by(Document.updated_at.desc())
        return list(db.scalars(statement))

    def active_knowledge_fingerprint(self, db: Session) -> str:
        rows = db.execute(
            select(
                Document.id,
                Document.version,
                Document.sha256,
                Document.allowed_roles,
                Document.tags,
            )
            .where(Document.status == IndexingTaskStatus.indexed.value)
            .order_by(Document.id.asc())
        ).all()
        payload = json.dumps(
            [
                {
                    "document_id": document_id,
                    "version": version,
                    "sha256": sha256,
                    "allowed_roles": allowed_roles,
                    "tags": tags,
                }
                for document_id, version, sha256, allowed_roles, tags in rows
            ],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def get_documents(self, db: Session, document_ids: Iterable[str]) -> list[Document]:
        statement = select(Document).where(Document.id.in_(list(document_ids)))
        return list(db.scalars(statement))

    def get_document(self, db: Session, document_id: str) -> Document | None:
        return db.get(Document, document_id)

    def get_document_by_sha(self, db: Session, sha256: str) -> Document | None:
        statement = select(Document).where(Document.sha256 == sha256)
        return db.scalar(statement)

    def get_document_version_by_sha(self, db: Session, sha256: str) -> DocumentVersion | None:
        statement = (
            select(DocumentVersion).where(DocumentVersion.sha256 == sha256).order_by(DocumentVersion.created_at.desc())
        )
        return db.scalar(statement)

    def get_current_document_version(self, db: Session, document: Document) -> DocumentVersion | None:
        statement = select(DocumentVersion).where(
            DocumentVersion.document_id == document.id,
            DocumentVersion.version == document.version,
        )
        return db.scalar(statement)

    def get_document_by_title(self, db: Session, title: str) -> Document | None:
        statement = select(Document).where(Document.title == title).order_by(Document.updated_at.desc())
        return db.scalar(statement)

    def create_or_update_document_stub(
        self,
        db: Session,
        *,
        title: str,
        source_type: str,
        source_path: str,
        sha256: str,
        allowed_roles: str,
        tags: str,
        status: str,
    ) -> tuple[Document, DocumentVersion, bool]:
        existing_version = self.get_document_version_by_sha(db, sha256)
        if existing_version is not None and existing_version.status != IndexingTaskStatus.failed.value:
            existing_same_sha = self.get_document(db, existing_version.document_id)
            if existing_same_sha is None:
                raise ValueError(f"Document version {existing_version.id} has no parent document.")
            return existing_same_sha, existing_version, True

        document = self.get_document_by_title(db, title)
        if document is None:
            next_version = 1
            document = Document(
                title=title,
                source_type=source_type,
                source_path=source_path,
                sha256=sha256,
                allowed_roles=allowed_roles,
                tags=tags,
                parse_status=status,
                status=status,
                version=1,
                last_error="",
            )
            db.add(document)
            db.flush()
        else:
            latest_version = db.scalar(
                select(func.max(DocumentVersion.version)).where(DocumentVersion.document_id == document.id)
            )
            next_version = max(int(latest_version or 0), document.version) + 1

        version = DocumentVersion(
            document_id=document.id,
            version=next_version,
            source_type=source_type,
            source_path=source_path,
            sha256=sha256,
            allowed_roles=allowed_roles,
            tags=tags,
            authority_level="internal_policy",
            status=status,
        )
        db.add(version)
        db.flush()
        return document, version, False

    def finalize_document_index(
        self,
        db: Session,
        *,
        document_id: str,
        document_version_id: str | None,
        chunks: list[dict[str, object]],
        source_type: str,
        source_path: str,
        allowed_roles: str,
        tags: str,
    ) -> Document:
        document = self.get_document(db, document_id)
        if document is None:
            raise ValueError(f"Unknown document id: {document_id}")
        version = db.get(DocumentVersion, document_version_id) if document_version_id else None
        if version is None or version.document_id != document_id:
            raise ValueError(f"Unknown document version id: {document_version_id or 'missing'}")

        document.version = version.version
        document.sha256 = version.sha256
        document.source_type = source_type
        document.source_path = source_path
        document.allowed_roles = allowed_roles
        document.tags = tags
        document.status = IndexingTaskStatus.indexed.value
        document.parse_status = IndexingTaskStatus.indexed.value
        document.last_error = ""
        version.source_type = source_type
        version.source_path = source_path
        version.allowed_roles = allowed_roles
        version.tags = tags
        version.status = IndexingTaskStatus.indexed.value
        previous_versions = list(
            db.scalars(
                select(DocumentVersion).where(
                    DocumentVersion.document_id == document.id,
                    DocumentVersion.id != version.id,
                    DocumentVersion.status != "retired",
                )
            )
        )
        for previous in previous_versions:
            previous.status = "retired"
            previous.retired_at = datetime.now(UTC).replace(tzinfo=None)
        vector_enabled = self.is_pgvector_enabled(db)

        db.execute(delete(Chunk).where(Chunk.document_version_id == version.id))
        db.flush()

        for order_index, chunk in enumerate(chunks):
            chunk_row = Chunk(
                document_id=document.id,
                document_version_id=version.id,
                order_index=order_index,
                heading=str(chunk.get("heading", "")),
                location=str(chunk.get("location", "")),
                content=str(chunk["content"]),
                keywords=",".join(chunk.get("keywords", [])),
                embedding_json=json.dumps(chunk.get("embedding", [])),
                token_count=int(chunk.get("token_count", 0)),
                metadata_json=json.dumps(chunk.get("metadata", {})),
            )
            db.add(chunk_row)
            db.flush()
            if vector_enabled:
                self._sync_chunk_vector(db, chunk_id=chunk_row.id, embedding=chunk.get("embedding", []))
        return document

    def mark_document_failed(
        self,
        db: Session,
        *,
        document_id: str,
        document_version_id: str | None = None,
        error: str,
    ) -> None:
        document = self.get_document(db, document_id)
        if document is None:
            return
        version = db.get(DocumentVersion, document_version_id) if document_version_id else None
        if version is not None:
            version.status = IndexingTaskStatus.failed.value
        if version is None or document.version == version.version:
            document.status = IndexingTaskStatus.failed.value
            document.parse_status = IndexingTaskStatus.failed.value
            document.last_error = error[:2000]
        db.flush()

    def create_indexing_task(
        self,
        db: Session,
        *,
        document_id: str,
        document_version_id: str | None,
        source_name: str,
        source_type: str,
        source_path: str,
        remote_url: str,
        sha256: str,
        allowed_roles: str,
        tags: str,
        status: str,
        duplicate: bool,
        chunk_count: int = 0,
        last_error: str = "",
    ) -> IndexingTask:
        task = IndexingTask(
            document_id=document_id,
            document_version_id=document_version_id,
            source_name=source_name,
            source_type=source_type,
            source_path=source_path,
            remote_url=remote_url,
            sha256=sha256,
            allowed_roles=allowed_roles,
            tags=tags,
            status=status,
            duplicate=duplicate,
            chunk_count=chunk_count,
            last_error=last_error,
            completed_at=datetime.now(UTC).replace(tzinfo=None)
            if status in {IndexingTaskStatus.indexed.value, IndexingTaskStatus.failed.value}
            else None,
        )
        db.add(task)
        db.flush()
        return task

    def get_indexing_task(self, db: Session, task_id: str) -> IndexingTask | None:
        return db.get(IndexingTask, task_id)

    def update_indexing_task(
        self,
        db: Session,
        *,
        task_id: str,
        status: str,
        chunk_count: int | None = None,
        last_error: str | None = None,
        duplicate: bool | None = None,
    ) -> IndexingTask | None:
        task = self.get_indexing_task(db, task_id)
        if task is None:
            return None
        task.status = status
        if chunk_count is not None:
            task.chunk_count = chunk_count
        if last_error is not None:
            task.last_error = last_error[:2000]
        if duplicate is not None:
            task.duplicate = duplicate
        if status in {IndexingTaskStatus.indexed.value, IndexingTaskStatus.failed.value}:
            task.completed_at = datetime.now(UTC).replace(tzinfo=None)
        db.flush()
        return task

    def delete_documents(self, db: Session, document_ids: Iterable[str]) -> int:
        ids = [document_id for document_id in document_ids if document_id]
        if not ids:
            return 0
        db.execute(delete(Chunk).where(Chunk.document_id.in_(ids)))
        db.execute(delete(IndexingTask).where(IndexingTask.document_id.in_(ids)))
        result = db.execute(delete(Document).where(Document.id.in_(ids)))
        db.flush()
        return int(result.rowcount or 0)

    def fetch_chunks(self, db: Session) -> list[tuple[Chunk, Document, DocumentVersion]]:
        statement = (
            select(Chunk, Document, DocumentVersion)
            .join(Document, Chunk.document_id == Document.id)
            .join(DocumentVersion, Chunk.document_version_id == DocumentVersion.id)
            .where(Document.status == IndexingTaskStatus.indexed.value)
            .where(DocumentVersion.version == Document.version)
            .where(DocumentVersion.status == IndexingTaskStatus.indexed.value)
            .order_by(Document.updated_at.desc(), Chunk.order_index.asc())
        )
        return list(db.execute(statement).all())

    def fetch_vector_candidates(
        self,
        db: Session,
        *,
        embedding: list[float],
        user_role: str,
        candidate_limit: int,
        allowed_document_ids: list[str] | None = None,
    ) -> list[dict[str, object]]:
        if not self.is_pgvector_enabled(db) or not embedding:
            return []

        allowed_ids = [item for item in (allowed_document_ids or []) if item]
        document_filter = "AND d.id = ANY(CAST(:allowed_document_ids AS text[]))" if allowed_ids else ""

        rows = db.execute(
            text(
                """
                SELECT
                    c.id AS chunk_id,
                    c.document_id AS document_id,
                    d.title AS document_title,
                    d.tags AS document_tags,
                    d.source_type AS source_type,
                    v.version AS document_version,
                    v.authority_level AS authority_level,
                    c.location AS location,
                    c.content AS content,
                    c.heading AS heading,
                    1 - (c.embedding_vector <=> CAST(:embedding AS vector)) AS vector_score
                FROM chunks c
                JOIN documents d ON c.document_id = d.id
                JOIN document_versions v ON c.document_version_id = v.id
                WHERE d.status = :status
                  AND v.status = :status
                  AND v.version = d.version
                  AND c.embedding_vector IS NOT NULL
                  AND d.allowed_roles LIKE :role_pattern
                  {document_filter}
                ORDER BY c.embedding_vector <=> CAST(:embedding AS vector)
                LIMIT :candidate_limit
                """.replace("{document_filter}", document_filter)
            ),
            {
                "embedding": json.dumps(embedding),
                "status": IndexingTaskStatus.indexed.value,
                "role_pattern": f"%{user_role}%",
                "candidate_limit": candidate_limit,
                "allowed_document_ids": allowed_ids,
            },
        ).mappings()
        return [dict(row) for row in rows]

    def _sync_chunk_vector(self, db: Session, *, chunk_id: str, embedding: object) -> None:
        values = [float(value) for value in (embedding or [])]
        if not values:
            return
        db.execute(
            text("UPDATE chunks SET embedding_vector = CAST(:embedding AS vector) WHERE id = :chunk_id"),
            {"embedding": json.dumps(values), "chunk_id": chunk_id},
        )
