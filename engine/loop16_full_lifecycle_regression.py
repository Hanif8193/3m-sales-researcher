#!/usr/bin/env python3

from engine.state_transition import transition_state


def check(name, condition):
    print(f"{name:<52} {'PASS' if condition else 'FAIL'}")
    return condition


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP 16 FULL LIFECYCLE")
    print()

    state = {
        "loop_id": 999,
        "status": "test",
        "stage": "research",
    }

    lifecycle = [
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
        ("development", "qa"),
        ("qa", "deployment_preparation"),
        ("deployment_preparation", "deployment_approval"),
        ("deployment_approval", "delivery_preparation"),
        ("delivery_preparation", "delivery_approval"),
        ("delivery_approval", "payment_workflow"),
        ("payment_workflow", "finance_complete"),
    ]

    results = []

    print("=== COMPLETE LIFECYCLE ===")
    print()

    for current, target in lifecycle:
        try:
            transition_state(state, target)

            results.append(
                check(
                    f"{current} -> {target}",
                    state["stage"] == target,
                )
            )

        except Exception as exc:
            results.append(
                check(
                    f"{current} -> {target}",
                    False,
                )
            )
            print(f"   ERROR: {exc}")

    print()
    print("=== FINAL STATE ===")
    print()

    print(f"Loop:  {state['loop_id']}")
    print(f"Stage: {state['stage']}")
    print(f"Time:  {state.get('updated_at')}")

    results.append(
        check(
            "Lifecycle ends at finance_complete",
            state["stage"] == "finance_complete",
        )
    )

    print()
    print("=== LOOP 16 FULL LIFECYCLE RESULT ===")
    print()

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Every lifecycle transition succeeded.")
        print("Proposal edit loop works.")
        print("QA → fix → development → QA works.")
        print("All deployment and delivery gates remain ordered.")
        print("Payment reaches finance_complete correctly.")
        print()
        print("🏆 LOOP 16 FULL LIFECYCLE: PASS")
        return 0

    print("❌ OVERALL: FAIL")
    print()
    print("One or more lifecycle transitions failed.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
