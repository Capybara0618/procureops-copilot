from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


DataScope = Literal["none", "internal", "customer_data", "sensitive_data"]


class ProjectCreate(BaseModel):
    """The five fields a business user actually owns."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=255)
    category: str = Field(default="software", min_length=1, max_length=120)
    budget_amount: float = Field(default=0.0, ge=0)
    summary: str = ""
    data_scope: DataScope = "none"


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=255)
    category: str | None = Field(default=None, min_length=1, max_length=120)
    budget_amount: float | None = Field(default=None, ge=0)
    summary: str | None = None
    data_scope: DataScope | None = None


CORE_PROJECT_FIELDS = ("title", "category", "budget_amount", "summary", "data_scope")


class ProjectOverviewRead(BaseModel):
    """Compact default response; operational collections live in /workspace."""

    id: str
    title: str
    current_stage: str
    status: str
    risk_level: str
    current_owner_role: str
    budget_amount: float
    currency: str
    summary: str
    data_scope: str
    selected_vendor_name: str = ""
    blockers: list[str] = Field(default_factory=list)
    allowed_actions: list[str] = Field(default_factory=list)
    updated_at: datetime
