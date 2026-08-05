#!/usr/bin/env python3

from copy import deepcopy

from engine.state_transition import (
    transition_state,
    start_new_research_loop,
)


def check(name, condition):
    print(f"{name:<52} {'PASS' if condition else 'FAIL'}")
    return condition


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP 16 TRANSITION INTEGRITY")
    print()

    results = []

    # ------------------------------------------------------------
    # Illegal transition must NOT mutate state
    # ------------------------------------------------------------

    print("=== FAILED TRANSITION IMMUTABILITY ===")
    print()

    state = {
        "loop_id": 7,
        "status": "project_active",
        "stage": "development",
        "active_projects": 1,
    }

    original = deepcopy(state)

    try:
        transition_state(state, "finance_complete")
        illegal_blocked = False
    except RuntimeError:
        illegal_blocked = True

    results.append(
        check(
            "Illegal development -> finance_complete blocked",
            illegal_blocked,
        )
    )

    results.append(
        check(
            "State unchanged after rejected transition",
            state == original,
        )
    )

    # ------------------------------------------------------------
    # Legal transition must mutate stage
    # ------------------------------------------------------------

    print()
    print("=== LEGAL TRANSITION MUTATION ===")
    print()

    state = {
        "loop_id": 7,
        "status": "project_active",
        "stage": "development",
    }

    transition_state(state, "qa")

    results.append(
        check(
            "Legal development -> qa succeeds",
            state["stage"] == "qa",
        )
    )

    results.append(
        check(
            "Successful transition updates timestamp",
            bool(state.get("updated_at")),
        )
    )

    # ------------------------------------------------------------
    # New loop only from finance_complete
    # ------------------------------------------------------------

    print()
    print("=== NEW LOOP RESET BOUNDARY ===")
    print()

    blocked_state = {
        "loop_id": 7,
        "status": "project_active",
        "stage": "development",
    }

    original_blocked = deepcopy(blocked_state)

    try:
        start_new_research_loop(blocked_state)
        reset_blocked = False
    except RuntimeError:
        reset_blocked = True

    results.append(
        check(
            "New loop from development is blocked",
            reset_blocked,
        )
    )

    results.append(
        check(
            "Blocked new-loop request leaves state unchanged",
            blocked_state == original_blocked,
        )
    )

    completed_state = {
        "loop_id": 7,
        "status": "completed_simulation",
        "stage": "finance_complete",
    }

    start_new_research_loop(completed_state)

    results.append(
        check(
            "New loop from finance_complete succeeds",
            completed_state["stage"] == "research",
        )
    )

    results.append(
        check(
            "New loop reset updates timestamp",
            bool(completed_state.get("updated_at")),
        )
    )

    # ------------------------------------------------------------
    # Result
    # ------------------------------------------------------------

    print()
    print("=== LOOP 16 INTEGRITY RESULT ===")
    print()

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Rejected transitions are fail-closed.")
        print("Rejected transitions do not mutate state.")
        print("Legal transitions mutate state correctly.")
        print("New-loop reset is restricted to finance_complete.")
        print()
        print("🏆 LOOP 16 TRANSITION INTEGRITY: PASS")
        return 0

    print("❌ OVERALL: FAIL")
    print()
    print("One or more integrity checks failed.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
