from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from app.services.project_stages import StageDefinition


class ProjectStageDefinitionRead(BaseModel):
    key: str
    label: str
    owner_role: str
    purpose: str
    inputs: list[str]
    activities: list[str]
    agent_responsibility: str
    human_decision: str
    exit_criteria: list[str]
    output: str
    next_stage: str | None
    legacy: bool = False
    terminal: bool = False

    @classmethod
    def from_definition(cls, definition: StageDefinition) -> "ProjectStageDefinitionRead":
        return cls(
            key=definition.key,
            label=definition.label,
            owner_role=definition.owner_role,
            purpose=definition.purpose,
            inputs=list(definition.inputs),
            activities=list(definition.activities),
            agent_responsibility=definition.agent_responsibility,
            human_decision=definition.human_decision,
            exit_criteria=list(definition.exit_criteria),
            output=definition.output,
            next_stage=definition.next_stage.value if definition.next_stage else None,
            legacy=definition.legacy,
            terminal=definition.terminal,
        )


class ProjectStageReadinessRead(BaseModel):
    required_tasks: int = 0
    completed_tasks: int = 0
    required_artifacts: int = 0
    provided_artifacts: int = 0
    ready_to_advance: bool = False


class ProjectStageContextRead(BaseModel):
    current: ProjectStageDefinitionRead
    stages: list[ProjectStageDefinitionRead] = Field(default_factory=list)
    progress_index: int
    blockers: list[str] = Field(default_factory=list)
    allowed_actions: list[str] = Field(default_factory=list)
    readiness: ProjectStageReadinessRead
