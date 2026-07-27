from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class Citation(BaseModel):
    document_id: str
    document_title: str
    document_version: int = 1
    authority_level: str = "internal_policy"
    location: str
    snippet: str
    score: float
    score_breakdown: dict[str, float] = Field(default_factory=dict)


class ToolCallRead(BaseModel):
    tool_name: str
    canonical_tool_name: str = ""
    tool_type: str = ""
    domain: str = ""
    purpose: str = ""
    status: str = "success"
    input_summary: str = ""
    output_summary: str = ""
    input_args: dict[str, object] = Field(default_factory=dict)
    output: dict[str, object] = Field(default_factory=dict)


class TraceStepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    node_name: str
    input_summary: str
    output_summary: str
    latency_ms: float
    success: bool
    created_at: datetime
