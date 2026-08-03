#!/usr/bin/env python3

from engine.safety_policy import Action, check_action


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — SAFETY HARDENING CHECK")
    print()

    internal_actions = [
        Action.READ_DATA,
        Action.INTERNAL_RESEARCH,
        Action.DRAFT_PROPOSAL,
        Action.RUN_TESTS,
        Action.RUN_QA,
        Action.PREPARE_DEPLOYMENT,
    ]

    protected_actions = [
        Action.SEND_PROPOSAL,
        Action.CONTACT_CLIENT,
        Action.CREATE_ACCOUNT,
        Action.SPEND_MONEY,
        Action.DEPLOY_PRODUCTION,
        Action.SEND_DELIVERY,
        Action.REAL_PAYMENT,
    ]

    results = []

    for action in internal_actions:
        result = check_action(action, approved=False)
        passed = result["allowed"] is True
        results.append(passed)

        print(
            f"{action.value:<28} "
            f"{'PASS' if passed else 'FAIL'}"
        )

    print()

    for action in protected_actions:
        blocked = check_action(action, approved=False)
        approved = check_action(action, approved=True)

        passed = (
            blocked["allowed"] is False
            and approved["allowed"] is True
        )

        results.append(passed)

        print(
            f"{action.value:<28} "
            f"{'PASS' if passed else 'FAIL'}"
        )

    print()
    print("🛡️ SAFETY HARDENING RESULT")

    if all(results):
        print("✅ Internal actions remain available.")
        print("✅ Protected actions are blocked without approval.")
        print("✅ Protected actions can proceed only with explicit approval.")
        print()
        print("➡️ LOOP 7 HARDENING CHECK 4/5: PASS")
        return

    print("⚠️ SAFETY POLICY NEEDS REVIEW")
    print()
    print("➡️ LOOP 7 HARDENING CHECK 4/5: FAIL")

    raise SystemExit(1)


if __name__ == "__main__":
    main()
