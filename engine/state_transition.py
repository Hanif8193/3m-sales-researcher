#!/usr/bin/env python3

"""
Loop 16 — Centralized State Transition Integrity

This module is the authoritative lifecycle transition boundary.

It does NOT perform external communication, payments, deployment,
account creation, or recovery authorization.

It only controls whether a state.stage transition is legal.
"""

from datetime import datetime, timezone


# ---------------------------------------------------------------------------
# CANONICAL LIFECYCLE
# ---------------------------------------------------------------------------

STAGES = (
    "research",
    "qualification",
    "proposal",
    "approval",
    "proposal_edit",
    "project_workflow",
    "development",
    "qa",
    "fix",
    "deployment_preparation",
    "deployment_approval",
    "delivery_preparation",
    "delivery_approval",
    "payment_workflow",
    "finance_complete",
)


# ---------------------------------------------------------------------------
# LEGAL TRANSITION GRAPH
# ---------------------------------------------------------------------------

ALLOWED_TRANSITIONS = {
    "research": {
        "qualification",
    },

    "qualification": {
        "proposal",
    },

    "proposal": {
        "approval",
    },

    "approval": {
        "project_workflow",
        "research",
        "proposal_edit",
    },

    # Proposal editing must eventually return to the approval gate.
    "proposal_edit": {
        "proposal",
        "approval",
    },

    "project_workflow": {
        "development",
    },

    "development": {
        "qa",
    },

    "qa": {
        "deployment_preparation",
        "fix",
    },

    # Fix is a remediation boundary. It must not bypass development/QA.
    "fix": {
        "development",
        "qa",
    },

    "deployment_preparation": {
        "deployment_approval",
    },

    "deployment_approval": {
        "delivery_preparation",
    },

    "delivery_preparation": {
        "delivery_approval",
    },

    "delivery_approval": {
        "payment_workflow",
    },

    "payment_workflow": {
        "finance_complete",
    },

    # Terminal lifecycle state.
    "finance_complete": set(),
}


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def validate_stage(stage):
    """Raise ValueError if stage is not part of the canonical lifecycle."""

    if stage not in STAGES:
        raise ValueError(
            f"Unknown lifecycle stage: {stage!r}"
        )


def is_transition_allowed(current_stage, target_stage):
    """
    Return True only when current_stage -> target_stage is explicitly legal.
    """

    validate_stage(current_stage)
    validate_stage(target_stage)

    return target_stage in ALLOWED_TRANSITIONS.get(
        current_stage,
        set(),
    )


def assert_transition_allowed(current_stage, target_stage):
    """
    Fail closed when a lifecycle transition is illegal.
    """

    validate_stage(current_stage)
    validate_stage(target_stage)

    if not is_transition_allowed(
        current_stage,
        target_stage,
    ):
        allowed = sorted(
            ALLOWED_TRANSITIONS.get(
                current_stage,
                set(),
            )
        )

        raise RuntimeError(
            "ILLEGAL STATE TRANSITION: "
            f"{current_stage!r} -> {target_stage!r}. "
            f"Allowed targets: {allowed}"
        )


def start_new_research_loop(state):
    """
    Start a new research loop from a completed lifecycle.

    This is intentionally separate from transition_state() because
    finance_complete is a terminal state within a single loop.
    Starting another loop is a lifecycle reset boundary, not an
    ordinary in-loop transition.
    """

    if not isinstance(state, dict):
        raise TypeError("state must be a dictionary")

    current_stage = state.get("stage")

    if current_stage != "finance_complete":
        raise RuntimeError(
            "NEW LOOP START BLOCKED: "
            f"current stage is {current_stage!r}; "
            "a new loop may only start from 'finance_complete'."
        )

    state["stage"] = "research"
    state["updated_at"] = utc_now()

    return state


def transition_state(state, target_stage):
    """
    Authoritatively transition a state object.

    The state object is mutated only after the transition has been
    completely validated.

    Returns the same state object.
    """

    if not isinstance(state, dict):
        raise TypeError("state must be a dictionary")

    current_stage = state.get("stage")

    if not current_stage:
        raise ValueError(
            "Cannot transition state without current stage."
        )

    assert_transition_allowed(
        current_stage,
        target_stage,
    )

    state["stage"] = target_stage
    state["updated_at"] = utc_now()

    return state


def describe_transition_graph():
    """Return a copy suitable for diagnostics/tests."""

    return {
        stage: sorted(targets)
        for stage, targets in ALLOWED_TRANSITIONS.items()
    }


if __name__ == "__main__":
    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP 16 TRANSITION GUARD")
    print()
    print("Canonical lifecycle:")
    print()

    for index, stage in enumerate(STAGES, start=1):
        print(f"{index:02d}. {stage}")

    print()
    print("Legal transitions:")
    print()

    for current in STAGES:
        targets = sorted(ALLOWED_TRANSITIONS[current])

        if targets:
            for target in targets:
                print(f"   {current} -> {target}")
        else:
            print(f"   {current} -> [TERMINAL]")

    print()
    print("✅ Transition graph loaded successfully.")
