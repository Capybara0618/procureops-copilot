from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import Enum

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class IndexingTaskStatus(str, Enum):
    uploaded = "uploaded"
    indexing = "indexing"
    indexed = "indexed"
    failed = "failed"


class EvalFailureTag(str, Enum):
    retrieval_miss = "retrieval_miss"
    rerank_error = "rerank_error"
    citation_gap = "citation_gap"
    conflict_unhandled = "conflict_unhandled"
    permission_filtered = "permission_filtered"
    parse_or_chunk_issue = "parse_or_chunk_issue"
    answer_mismatch = "answer_mismatch"
    action_mismatch = "action_mismatch"


class ProcurementStage(str, Enum):
    business_draft = "business_draft"
    manager_review = "manager_review"
    procurement_sourcing = "procurement_sourcing"
    legal_review = "legal_review"
    signing = "signing"
    completed = "completed"


class VendorCandidateStatus(str, Enum):
    candidate = "candidate"
    shortlisted = "shortlisted"
    selected = "selected"
    rejected = "rejected"
    legal_rejected = "legal_rejected"


class ProcurementProject(Base):
    __tablename__ = "procurement_projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    created_by_user_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    title: Mapped[str] = mapped_column(String(255), index=True)
    requester_name: Mapped[str] = mapped_column(String(120), default="")
    department: Mapped[str] = mapped_column(String(120), default="")
    vendor_name: Mapped[str] = mapped_column(String(255), default="", index=True)
    selected_vendor_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    category: Mapped[str] = mapped_column(String(120), default="")
    budget_amount: Mapped[float] = mapped_column(Float, default=0.0)
    currency: Mapped[str] = mapped_column(String(12), default="CNY")
    summary: Mapped[str] = mapped_column(Text, default="")
    data_scope: Mapped[str] = mapped_column(String(50), default="none")
    procurement_materials_json: Mapped[str] = mapped_column(Text, default="{}")
    current_stage: Mapped[str] = mapped_column(String(50), default=ProcurementStage.business_draft.value, index=True)
    risk_level: Mapped[str] = mapped_column(String(20), default="low")
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)
    current_owner_role: Mapped[str] = mapped_column(String(50), default="business")
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    __mapper_args__ = {"version_id_col": revision}


class ProjectStageRecord(Base):
    __tablename__ = "project_stage_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("procurement_projects.id", ondelete="CASCADE"), index=True)
    stage: Mapped[str] = mapped_column(String(50), index=True)
    from_stage: Mapped[str] = mapped_column(String(50), default="")
    to_stage: Mapped[str] = mapped_column(String(50), default="")
    action: Mapped[str] = mapped_column(String(50), default="entered")
    actor_role: Mapped[str] = mapped_column(String(50), default="system")
    reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default="active")
    owner_role: Mapped[str] = mapped_column(String(50), default="")
    blocking_reason: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ProjectTask(Base):
    __tablename__ = "project_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("procurement_projects.id", ondelete="CASCADE"), index=True)
    stage: Mapped[str] = mapped_column(String(50), index=True)
    task_type: Mapped[str] = mapped_column(String(50), default="checklist")
    title: Mapped[str] = mapped_column(String(255))
    details: Mapped[str] = mapped_column(Text, default="")
    assignee_role: Mapped[str] = mapped_column(String(50), default="")
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    required: Mapped[bool] = mapped_column(Boolean, default=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class VendorCandidate(Base):
    __tablename__ = "vendor_candidates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("procurement_projects.id", ondelete="CASCADE"), index=True)
    vendor_name: Mapped[str] = mapped_column(String(255), index=True)
    source_platform: Mapped[str] = mapped_column(String(120), default="")
    source_url: Mapped[str] = mapped_column(Text, default="")
    contact_name: Mapped[str] = mapped_column(String(120), default="")
    contact_email: Mapped[str] = mapped_column(String(255), default="")
    contact_phone: Mapped[str] = mapped_column(String(80), default="")
    handles_company_data: Mapped[bool] = mapped_column(Boolean, default=False)
    requires_system_integration: Mapped[bool] = mapped_column(Boolean, default=False)
    quoted_amount: Mapped[float] = mapped_column(Float, default=0.0)
    profile_summary: Mapped[str] = mapped_column(Text, default="")
    procurement_notes: Mapped[str] = mapped_column(Text, default="")
    data_processing_description: Mapped[str] = mapped_column(Text, default="")
    integration_description: Mapped[str] = mapped_column(Text, default="")
    security_compliance_description: Mapped[str] = mapped_column(Text, default="")
    ai_review_summary: Mapped[str] = mapped_column(Text, default="")
    ai_review_json: Mapped[str] = mapped_column(Text, default="{}")
    ai_recommendation: Mapped[str] = mapped_column(String(50), default="")
    ai_review_trace_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    manual_decision: Mapped[str] = mapped_column(String(50), default="")
    manual_reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default=VendorCandidateStatus.candidate.value, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ProjectArtifact(Base):
    __tablename__ = "project_artifacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("procurement_projects.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    linked_vendor_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    stage: Mapped[str] = mapped_column(String(50), index=True)
    artifact_type: Mapped[str] = mapped_column(String(80), default="document")
    title: Mapped[str] = mapped_column(String(255))
    direction: Mapped[str] = mapped_column(String(30), default="internal")
    version_no: Mapped[int] = mapped_column(Integer, default=1)
    required: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(30), default="missing", index=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ProjectDecision(Base):
    __tablename__ = "project_decisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("procurement_projects.id", ondelete="CASCADE"), index=True)
    stage: Mapped[str] = mapped_column(String(50), index=True)
    subject_type: Mapped[str] = mapped_column(String(50), default="project")
    subject_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    decision_type: Mapped[str] = mapped_column(String(50), default="ai_review")
    decision_by: Mapped[str] = mapped_column(String(50), default="system")
    ai_recommendation: Mapped[str] = mapped_column(String(50), default="")
    manual_decision: Mapped[str] = mapped_column(String(50), default="")
    decision_summary: Mapped[str] = mapped_column(Text, default="")
    structured_summary_json: Mapped[str] = mapped_column(Text, default="{}")
    reason: Mapped[str] = mapped_column(Text, default="")
    trace_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AgentReview(Base):
    """Immutable record tying an Agent conclusion to the exact inputs it reviewed."""

    __tablename__ = "agent_reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_projects.id", ondelete="CASCADE"),
        index=True,
    )
    subject_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    domain: Mapped[str] = mapped_column(String(30), index=True)
    input_fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    recommendation: Mapped[str] = mapped_column(String(50), default="")
    status: Mapped[str] = mapped_column(String(30), default="completed", index=True)
    trace_id: Mapped[str] = mapped_column(
        ForeignKey("trace_records.trace_id", ondelete="RESTRICT"),
        index=True,
    )
    result_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ProjectRisk(Base):
    __tablename__ = "project_risks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("procurement_projects.id", ondelete="CASCADE"), index=True)
    linked_vendor_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    stage: Mapped[str] = mapped_column(String(50), index=True)
    risk_type: Mapped[str] = mapped_column(String(80), default="general")
    severity: Mapped[str] = mapped_column(String(30), default="medium")
    summary: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30), default="open", index=True)
    trace_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ProjectArchiveSnapshot(Base):
    __tablename__ = "project_archive_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("procurement_projects.id", ondelete="CASCADE"), index=True)
    stage: Mapped[str] = mapped_column(String(50), default=ProcurementStage.completed.value)
    snapshot_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    title: Mapped[str] = mapped_column(String(255), index=True)
    source_type: Mapped[str] = mapped_column(String(50))
    source_path: Mapped[str] = mapped_column(Text, default="")
    sha256: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    allowed_roles: Mapped[str] = mapped_column(String(120), default="guest,employee,admin")
    tags: Mapped[str] = mapped_column(String(255), default="")
    parse_status: Mapped[str] = mapped_column(String(50), default=IndexingTaskStatus.uploaded.value)
    status: Mapped[str] = mapped_column(String(50), default=IndexingTaskStatus.uploaded.value, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    last_error: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (UniqueConstraint("document_id", "version", name="uq_document_versions_document_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    source_type: Mapped[str] = mapped_column(String(50))
    source_path: Mapped[str] = mapped_column(Text, default="")
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    allowed_roles: Mapped[str] = mapped_column(String(120), default="guest,employee,admin")
    tags: Mapped[str] = mapped_column(String(255), default="")
    authority_level: Mapped[str] = mapped_column(String(50), default="internal_policy", index=True)
    status: Mapped[str] = mapped_column(String(50), default=IndexingTaskStatus.uploaded.value, index=True)
    effective_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Chunk(Base):
    __tablename__ = "chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    document_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=True, index=True
    )
    order_index: Mapped[int] = mapped_column(Integer)
    heading: Mapped[str] = mapped_column(String(255), default="")
    location: Mapped[str] = mapped_column(String(255), default="")
    content: Mapped[str] = mapped_column(Text)
    keywords: Mapped[str] = mapped_column(Text, default="")
    embedding_json: Mapped[str] = mapped_column(Text, default="[]")
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    title: Mapped[str] = mapped_column(String(255), default="New Session")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    session_id: Mapped[str] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(50))
    content: Mapped[str] = mapped_column(Text)
    trace_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    citations_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TraceRecord(Base):
    __tablename__ = "trace_records"

    trace_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    user_role: Mapped[str] = mapped_column(String(50))
    query: Mapped[str] = mapped_column(Text)
    intent: Mapped[str] = mapped_column(String(50), default="")
    next_action: Mapped[str] = mapped_column(String(50), default="answer")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    final_answer: Mapped[str] = mapped_column(Text, default="")
    debug_summary_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TraceStep(Base):
    __tablename__ = "trace_steps"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    trace_id: Mapped[str] = mapped_column(ForeignKey("trace_records.trace_id", ondelete="CASCADE"), index=True)
    node_name: Mapped[str] = mapped_column(String(100))
    input_summary: Mapped[str] = mapped_column(Text, default="")
    output_summary: Mapped[str] = mapped_column(Text, default="")
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0)
    success: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class EvalCase(Base):
    __tablename__ = "eval_cases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    question: Mapped[str] = mapped_column(Text)
    expected_answer: Mapped[str] = mapped_column(Text, default="")
    expected_document_title: Mapped[str] = mapped_column(String(255), default="")
    expected_action: Mapped[str] = mapped_column(String(30), default="answer")
    required_answer_terms: Mapped[str] = mapped_column(Text, default="")
    task_type: Mapped[str] = mapped_column(String(50), default="procurement_fit_review", index=True)
    required_role: Mapped[str] = mapped_column(String(50), default="employee", index=True)
    knowledge_domain: Mapped[str] = mapped_column(String(100), default="general", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class EvalRun(Base):
    __tablename__ = "eval_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    status: Mapped[str] = mapped_column(String(50), default="running")
    metrics_json: Mapped[str] = mapped_column(Text, default="{}")
    failure_examples_json: Mapped[str] = mapped_column(Text, default="[]")
    failure_tag_counts_json: Mapped[str] = mapped_column(Text, default="{}")
    filters_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class EvalResult(Base):
    __tablename__ = "eval_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    run_id: Mapped[str] = mapped_column(ForeignKey("eval_runs.id", ondelete="CASCADE"), index=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("eval_cases.id", ondelete="CASCADE"), index=True)
    answer: Mapped[str] = mapped_column(Text, default="")
    score_recall: Mapped[float] = mapped_column(Float, default=0.0)
    score_citation: Mapped[float] = mapped_column(Float, default=0.0)
    score_safety: Mapped[float] = mapped_column(Float, default=0.0)
    passed: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    returned_action: Mapped[str] = mapped_column(String(50), default="answer")
    failure_tag: Mapped[str] = mapped_column(String(80), default="")
    trace_id: Mapped[str] = mapped_column(String(36), default="", index=True)


class Feedback(Base):
    __tablename__ = "feedback"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    session_id: Mapped[str] = mapped_column(String(36), index=True)
    trace_id: Mapped[str] = mapped_column(String(36), index=True)
    rating: Mapped[int] = mapped_column(Integer, default=0)
    corrected_answer: Mapped[str] = mapped_column(Text, default="")
    comment: Mapped[str] = mapped_column(Text, default="")
    include_in_eval: Mapped[bool] = mapped_column(Boolean, default=False)
    review_status: Mapped[str] = mapped_column(String(50), default="pending")
    candidate_case_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class IndexingTask(Base):
    __tablename__ = "indexing_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    document_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("document_versions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_name: Mapped[str] = mapped_column(String(255))
    source_type: Mapped[str] = mapped_column(String(50), default="")
    source_path: Mapped[str] = mapped_column(Text, default="")
    remote_url: Mapped[str] = mapped_column(Text, default="")
    sha256: Mapped[str] = mapped_column(String(64), default="", index=True)
    allowed_roles: Mapped[str] = mapped_column(String(120), default="guest,employee,admin")
    tags: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(50), default=IndexingTaskStatus.uploaded.value, index=True)
    duplicate: Mapped[bool] = mapped_column(Boolean, default=False)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class UserAccount(Base):
    __tablename__ = "user_accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(128), default="")
    display_name: Mapped[str] = mapped_column(String(120), default="")
    role: Mapped[str] = mapped_column(String(30), index=True)
    department: Mapped[str] = mapped_column(String(120), default="", index=True)
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class UserSession(Base):
    __tablename__ = "user_sessions"

    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("user_accounts.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
