from __future__ import annotations

from dataclasses import dataclass

from app.models.entities import ProcurementStage


@dataclass(frozen=True)
class ProjectTransition:
    """One legal state change in the deterministic procurement workflow."""

    source: ProcurementStage
    action: str
    target: ProcurementStage
    actor_roles: tuple[str, ...]


PROJECT_TRANSITIONS: tuple[ProjectTransition, ...] = (
    ProjectTransition(
        ProcurementStage.business_draft,
        "submit",
        ProcurementStage.manager_review,
        ("business",),
    ),
    ProjectTransition(
        ProcurementStage.manager_review,
        "withdraw",
        ProcurementStage.business_draft,
        ("business",),
    ),
    ProjectTransition(
        ProcurementStage.manager_review,
        "manager_approve",
        ProcurementStage.procurement_sourcing,
        ("manager",),
    ),
    ProjectTransition(
        ProcurementStage.manager_review,
        "manager_return",
        ProcurementStage.business_draft,
        ("manager",),
    ),
    ProjectTransition(
        ProcurementStage.procurement_sourcing,
        "vendor_select",
        ProcurementStage.legal_review,
        ("procurement",),
    ),
    ProjectTransition(
        ProcurementStage.legal_review,
        "legal_approve",
        ProcurementStage.signing,
        ("legal",),
    ),
    ProjectTransition(
        ProcurementStage.legal_review,
        "legal_return",
        ProcurementStage.procurement_sourcing,
        ("legal",),
    ),
    ProjectTransition(
        ProcurementStage.final_approval,
        "final_approve",
        ProcurementStage.signing,
        ("manager",),
    ),
    ProjectTransition(
        ProcurementStage.final_approval,
        "final_return",
        ProcurementStage.legal_review,
        ("manager",),
    ),
    ProjectTransition(
        ProcurementStage.final_approval,
        "final_return",
        ProcurementStage.procurement_sourcing,
        ("manager",),
    ),
    ProjectTransition(
        ProcurementStage.final_approval,
        "legacy_final_approval_to_signing",
        ProcurementStage.signing,
        ("admin",),
    ),
    ProjectTransition(
        ProcurementStage.signing,
        "sign_complete",
        ProcurementStage.completed,
        ("admin",),
    ),
)


def _index_transitions() -> dict[tuple[str, str], tuple[ProjectTransition, ...]]:
    grouped: dict[tuple[str, str], list[ProjectTransition]] = {}
    for transition in PROJECT_TRANSITIONS:
        key = (transition.source.value, transition.action)
        grouped.setdefault(key, []).append(transition)
    return {key: tuple(values) for key, values in grouped.items()}


TRANSITIONS_BY_SOURCE_ACTION = _index_transitions()


def require_project_transition(
    *,
    source_stage: str,
    action: str,
    target_stage: str,
    actor_role: str,
) -> ProjectTransition:
    candidates = TRANSITIONS_BY_SOURCE_ACTION.get((source_stage, action), ())
    if not candidates:
        raise ValueError(f"Action '{action}' is not valid from stage '{source_stage}'.")

    target_match = next(
        (candidate for candidate in candidates if candidate.target.value == target_stage),
        None,
    )
    if target_match is None:
        allowed_targets = ", ".join(candidate.target.value for candidate in candidates)
        raise ValueError(f"Action '{action}' from stage '{source_stage}' must target one of: {allowed_targets}.")
    if actor_role not in target_match.actor_roles:
        allowed_roles = ", ".join(target_match.actor_roles)
        raise PermissionError(
            f"Role '{actor_role}' cannot perform '{action}' from '{source_stage}'; allowed roles: {allowed_roles}."
        )
    return target_match
