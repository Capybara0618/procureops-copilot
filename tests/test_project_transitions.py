from __future__ import annotations

import pytest

from app.services.project_stages import allowed_actions_for
from app.services.project_transitions import PROJECT_TRANSITIONS, require_project_transition


def test_transition_table_has_no_duplicate_rules():
    identities = [(rule.source.value, rule.action, rule.target.value, rule.actor_roles) for rule in PROJECT_TRANSITIONS]
    assert len(identities) == len(set(identities))


@pytest.mark.parametrize(
    ("source", "action", "target", "actor"),
    [
        ("business_draft", "submit", "manager_review", "business"),
        ("manager_review", "withdraw", "business_draft", "business"),
        ("manager_review", "manager_approve", "procurement_sourcing", "manager"),
        ("manager_review", "manager_return", "business_draft", "manager"),
        ("procurement_sourcing", "select_vendor", "legal_review", "procurement"),
        ("legal_review", "legal_approve", "signing", "legal"),
        ("legal_review", "return_to_procurement", "procurement_sourcing", "legal"),
        ("signing", "sign", "completed", "admin"),
    ],
)
def test_every_declared_transition_is_explicitly_allowed(source, action, target, actor):
    transition = require_project_transition(
        source_stage=source,
        action=action,
        target_stage=target,
        actor_role=actor,
    )
    assert transition.source.value == source
    assert transition.target.value == target


def test_transition_actions_use_the_stage_catalog_contract():
    for transition in PROJECT_TRANSITIONS:
        for actor_role in transition.actor_roles:
            assert transition.action in allowed_actions_for(transition.source.value, actor_role)


@pytest.mark.parametrize(
    ("source", "legacy_action", "target", "actor", "canonical_action"),
    [
        ("procurement_sourcing", "vendor_select", "legal_review", "procurement", "select_vendor"),
        ("legal_review", "legal_return", "procurement_sourcing", "legal", "return_to_procurement"),
        ("signing", "sign_complete", "completed", "admin", "sign"),
    ],
)
def test_legacy_action_aliases_are_normalized_only_at_transition_boundary(
    source,
    legacy_action,
    target,
    actor,
    canonical_action,
):
    transition = require_project_transition(
        source_stage=source,
        action=legacy_action,
        target_stage=target,
        actor_role=actor,
    )

    assert transition.action == canonical_action


def test_unknown_action_is_rejected_before_state_is_mutated():
    with pytest.raises(ValueError, match="not valid"):
        require_project_transition(
            source_stage="business_draft",
            action="skip_approval",
            target_stage="legal_review",
            actor_role="business",
        )


def test_valid_action_cannot_jump_to_an_unconfigured_target():
    with pytest.raises(ValueError, match="must target"):
        require_project_transition(
            source_stage="manager_review",
            action="manager_approve",
            target_stage="signing",
            actor_role="manager",
        )


def test_wrong_role_cannot_execute_a_valid_transition():
    with pytest.raises(PermissionError, match="cannot perform"):
        require_project_transition(
            source_stage="legal_review",
            action="legal_approve",
            target_stage="signing",
            actor_role="procurement",
        )
