#!/usr/bin/env python3

from copy import deepcopy

from engine.state_transition import transition_state


def check(name, condition):
    print(f"{name:<58} {'PASS' if condition else 'FAIL'}")
    return condition


def attempt(state, target):
    before = deepcopy(state)

    try:
        transition_state(state, target)
        return True, before
    except Exception:
        return False, before


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP 16 RUNTIME INTEGRATION")
    print()

    results = []

    # ------------------------------------------------------------
    # Approval -> proposal_edit -> approval
    # ------------------------------------------------------------

    print("=== PROPOSAL EDIT RUNTIME PATH ===")
    print()

    state = {
        "loop_id": 7,
        "status": "proposal_pending",
        "stage": "approval",
    }

    ok, _ = attempt(state, "proposal_edit")

    results.append(
        check(
            "approval -> proposal_edit executes",
            ok and state["stage"] == "proposal_edit",
        )
    )

    ok, _ = attempt(state, "approval")

    results.append(
        check(
            "proposal_edit -> approval executes",
            ok and state["stage"] == "approval",
        )
    )

    # ------------------------------------------------------------
    # QA -> fix -> development -> QA
    # ------------------------------------------------------------

    print()
    print("=== QA FIX RUNTIME PATH ===")
    print()

    state = {
        "loop_id": 7,
        "status": "project_active",
        "stage": "qa",
    }

    ok, _ = attempt(state, "fix")

    results.append(
        check(
            "qa -> fix executes",
            ok and state["stage"] == "fix",
        )
    )

    ok, _ = attempt(state, "development")

    results.append(
        check(
            "fix -> development executes",
            ok and state["stage"] == "development",
        )
    )

    ok, _ = attempt(state, "qa")

    results.append(
        check(
            "development -> qa executes",
            ok and state["stage"] == "qa",
        )
    )

    # ------------------------------------------------------------
    # Runtime gate protection
    # ------------------------------------------------------------

    print()
    print("=== RUNTIME GATE PROTECTION ===")
    print()

    state = {
        "loop_id": 7,
        "status": "project_active",
        "stage": "approval",
    }

    ok, before = attempt(state, "development")

    results.append(
        check(
            "approval -> development is rejected",
            not ok,
        )
    )

    results.append(
        check(
            "Rejected approval transition leaves state unchanged",
            state == before,
        )
    )

    state = {
        "loop_id": 7,
        "status": "project_active",
        "stage": "qa",
    }

    ok, before = attempt(state, "payment_workflow")

    results.append(
        check(
            "qa -> payment_workflow is rejected",
            not ok,
        )
    )

    results.append(
        check(
            "Rejected QA transition leaves state unchanged",
            state == before,
        )
    )

    # ------------------------------------------------------------
    # Result
    # ------------------------------------------------------------

    print()
    print("=== LOOP 16 RUNTIME INTEGRATION RESULT ===")
    print()

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Proposal edit runtime path is operational.")
        print("QA fix/re-test runtime path is operational.")
        print("Illegal runtime shortcuts remain blocked.")
        print("Rejected runtime transitions remain immutable.")
        print()
        print("🏆 LOOP 16 RUNTIME INTEGRATION: PASS")
        return 0

    print("❌ OVERALL: FAIL")
    print()
    print("One or more runtime integration checks failed.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
