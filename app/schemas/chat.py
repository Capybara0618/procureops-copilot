from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import Citation, ToolCallRead

TaskMode = Literal["auto", "procurement_fit_review", "legal_contract_review"]
ResolvedTaskMode = Literal["procurement_fit_review", "legal_contract_review"]


class RetrievalContext(BaseModel):
    review_node: str = ""
    project: dict[str, object] = Field(default_factory=dict)
    supplier: dict[str, object] = Field(default_factory=dict)
    business_context: list[str] = Field(default_factory=list)
    risk_signals: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    missing_materials: list[str] = Field(default_factory=list)
    focus_terms: list[str] = Field(default_factory=list)
    focus_points: str = ""
    clause_differences: list[str] = Field(default_factory=list)
    clause_descriptions: list[str] = Field(default_factory=list)
    contract_snippets: list[str] = Field(default_factory=list)
    document_hints: list[str] = Field(default_factory=list)
    source_type_hints: list[str] = Field(default_factory=list)
    query_variants: list[str] = Field(default_factory=list)


class QueryRequest(BaseModel):
    query: str
    session_id: str | None = None
    user_role: str = "manager"
    top_k: int = Field(default=5, ge=1, le=10)
    task_mode: TaskMode = "auto"
    tool_sequence: list[str] = Field(default_factory=list)
    retrieval_context: RetrievalContext | None = None


class QueryResponse(BaseModel):
    session_id: str
    answer: str
    citations: list[Citation]
    confidence: float
    trace_id: str
    next_action: str
    intent: str
    task_mode: ResolvedTaskMode
    tool_calls: list[ToolCallRead] = Field(default_factory=list)
    debug_summary: dict[str, object] = Field(default_factory=dict)


class ChatMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    role: str
    content: str
    trace_id: str
    citations: list[Citation] = Field(default_factory=list)
    created_at: datetime


class SessionRead(BaseModel):
    id: str
    messages: list[ChatMessageRead]


class FeedbackCreate(BaseModel):
    session_id: str
    trace_id: str
    rating: int = Field(ge=-1, le=1)
    corrected_answer: str = ""
    comment: str = ""
    include_in_eval: bool = False


class FeedbackRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    session_id: str
    trace_id: str
    rating: int
    corrected_answer: str
    comment: str
    include_in_eval: bool
    created_at: datetime
