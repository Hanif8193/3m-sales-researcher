#!/usr/bin/env python3

from engine.state_transition import (
    STAGES,
    is_transition_allowed,
    assert_transition_allowed,
)


def check(name, condition):
    print(f"{name:<48} {'PASS' if condition else 'FAIL'}")
    return condition


def expect_allowed(current, target):
    try:
        assert_transition_allowed(current, target)
        return True
    except Exception:
        return False


def expect_blocked(current, target):
    try:
        assert_transition_allowed(current, target)
        return False
    except (ValueError, RuntimeError):
        return True


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP 16 TRANSITION REGRESSION")
    print()

    results = []

    print("=== CANONICAL STAGES ===")
    print()

    results.append(
        check(
            "Canonical lifecycle contains proposal_edit",
            "proposal_edit" in STAGES,
        )
    )

    results.append(
        check(
            "Canonical lifecycle contains fix",
            "fix" in STAGES,
        )
    )

    print()
    print("=== LEGAL TRANSITIONS ===")
    print()

    legal = [
        ("research", "qualification"),
        ("qualification", "proposal"),
        ("proposal", "approval"),
        ("approval", "proposal_edit"),
        ("proposal_edit", "approval"),
        ("approval", "project_workflow"),
        ("project_workflow", "development"),
        ("development", "qa"),
        ("qa", "fix"),
        ("fix", "development"),
        ("qa", "deployment_preparation"),
        ("deployment_preparation", "deployment_approval"),
        ("deployment_approval", "delivery_preparation"),
        ("delivery_preparation", "delivery_approval"),
        ("delivery_approval", "payment_workflow"),
        ("payment_workflow", "finance_complete"),
    ]

    for current, target in legal:
        results.append(
            check(
                f"{current} -> {target}",
                expect_allowed(current, target),
            )
        )

    print()
    print("=== ILLEGAL TRANSITIONS ===")
    print()

    illegal = [
        ("research", "development"),
        ("research", "approval"),
        ("approval", "development"),
        ("approval", "qa"),
        ("qa", "delivery_approval"),
        ("qa", "payment_workflow"),
        ("development", "deployment_approval"),
        ("deployment_approval", "payment_workflow"),
        ("delivery_approval", "finance_complete"),
        ("payment_workflow", "research"),
        ("finance_complete", "research"),
        ("finance_complete", "development"),
    ]

    for current, target in illegal:
        results.append(
            check(
                f"{current} -> {target} BLOCKED",
                expect_blocked(current, target),
            )
        )

    print()
    print("=== UNKNOWN STAGE PROTECTION ===")
    print()

    results.append(
        check(
            "Unknown current stage rejected",
            expect_blocked("not_a_real_stage", "research"),
        )
    )

    results.append(
        check(
            "Unknown target stage rejected",
            expect_blocked("research", "not_a_real_stage"),
        )
    )

    print()
    print("=== LOOP 16 RESULT ===")
    print()

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("All legal transitions are allowed.")
        print("All illegal transitions are blocked.")
        print("Unknown stages are rejected.")
        print()
        print("🏆 LOOP 16 TRANSITION HARDENING: COMPLETE")
        return 0

    print("❌ OVERALL: FAIL")
    print()
    print("One or more transition checks failed.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
