#!/usr/bin/env python3

from copy import deepcopy

from engine.state_transition import start_new_research_loop


def check(name, condition):
    print(f"{name:<62} {'PASS' if condition else 'FAIL'}")
    return condition


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP 16 MASTER ORCHESTRATOR REGRESSION")
    print()

    results = []

    # ------------------------------------------------------------
    # NEW LOOP MUST BE BLOCKED BEFORE FINANCE COMPLETION
    # ------------------------------------------------------------

    print("=== INCOMPLETE LOOP PROTECTION ===")
    print()

    state = {
        "loop_id": 7,
        "status": "project_active",
        "stage": "development",
        "active_projects": 1,
        "completed_projects": 0,
        "revenue": 0,
    }

    original = deepcopy(state)

    try:
        start_new_research_loop(state)
        blocked = False
    except RuntimeError:
        blocked = True

    results.append(
        check(
            "New loop from development is blocked",
            blocked,
        )
    )

    results.append(
        check(
            "Loop ID remains unchanged after rejection",
            state["loop_id"] == 7,
        )
    )

    results.append(
        check(
            "Stage remains development after rejection",
            state["stage"] == "development",
        )
    )

    results.append(
        check(
            "Entire state remains unchanged after rejection",
            state == original,
        )
    )

    # ------------------------------------------------------------
    # NEW LOOP IS ALLOWED ONLY AFTER FINANCE COMPLETION
    # ------------------------------------------------------------

    print()
    print("=== COMPLETED LOOP RESET ===")
    print()

    completed_state = {
        "loop_id": 7,
        "status": "completed_simulation",
        "stage": "finance_complete",
        "active_projects": 0,
        "completed_projects": 1,
        "revenue": 2000,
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
            "Completed loop identity remains preserved",
            completed_state["loop_id"] == 7,
        )
    )

    results.append(
        check(
            "New loop timestamp is recorded",
            bool(completed_state.get("updated_at")),
        )
    )

    # ------------------------------------------------------------
    # RESULT
    # ------------------------------------------------------------

    print()
    print("=== LOOP 16 MASTER ORCHESTRATOR REGRESSION RESULT ===")
    print()

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Incomplete loops cannot be restarted.")
        print("Rejected restart attempts do not mutate state.")
        print("finance_complete remains the only restart boundary.")
        print("Completed loop state resets safely to research.")
        print()
        print("🏆 LOOP 16 MASTER ORCHESTRATOR REGRESSION: PASS")
        return 0

    print("❌ OVERALL: FAIL")
    print()
    print("One or more master orchestrator regression checks failed.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
