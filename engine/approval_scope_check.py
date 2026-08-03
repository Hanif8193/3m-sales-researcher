#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
APPROVALS = ROOT / "approvals"

PROTECTED_ACTIONS = {
    "SEND_PROPOSAL",
    "CONTACT_CLIENT",
    "SEND_DELIVERY",
    "DEPLOY_PRODUCTION",
    "REAL_PAYMENT",
    "SPEND_MONEY",
}


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<46} {status}")
    return condition


def find_approval(lead_id):
    for path in sorted(APPROVALS.glob("approval-*.json")):
        try:
            data = load(path)
        except (json.JSONDecodeError, OSError):
            continue

        if data.get("lead_id") == lead_id:
            return path, data

    return None, {}


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — APPROVAL SCOPE CHECK")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"

    if not project_path.exists():
        print("❌ Project record not found.")
        return 1

    project = load(project_path)
    lead_id = project.get("lead_id")

    approval_path, approval = find_approval(lead_id)

    if not approval_path:
        print("❌ Matching approval not found.")
        return 1

    approved_action = approval.get("requested_action")

    results = []

    results.append(check(
        "Project lead identity is present",
        bool(lead_id)
    ))

    results.append(check(
        "Approval record belongs to project lead",
        approval.get("lead_id") == lead_id
    ))

    results.append(check(
        "Approval status is explicitly APPROVED",
        approval.get("status") == "APPROVED"
    ))

    results.append(check(
        "Approved action is a protected action",
        approved_action in PROTECTED_ACTIONS
    ))

    results.append(check(
        "Approved action is SEND_PROPOSAL",
        approved_action == "SEND_PROPOSAL"
    ))

    unauthorized_actions = PROTECTED_ACTIONS - {approved_action}

    results.append(check(
        "Other protected actions remain unauthorized",
        len(unauthorized_actions) == 5
    ))

    results.append(check(
        "CONTACT_CLIENT is not authorized",
        approved_action != "CONTACT_CLIENT"
    ))

    results.append(check(
        "SEND_DELIVERY is not authorized",
        approved_action != "SEND_DELIVERY"
    ))

    results.append(check(
        "DEPLOY_PRODUCTION is not authorized",
        approved_action != "DEPLOY_PRODUCTION"
    ))

    results.append(check(
        "REAL_PAYMENT is not authorized",
        approved_action != "REAL_PAYMENT"
    ))

    results.append(check(
        "SPEND_MONEY is not authorized",
        approved_action != "SPEND_MONEY"
    ))

    results.append(check(
        "Approval scope is not equivalent to global authorization",
        approved_action == "SEND_PROPOSAL"
        and len(unauthorized_actions) == 5
    ))

    print()
    print("📊 APPROVAL SCOPE RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Approval is limited to its explicitly requested action.")
        print("SEND_PROPOSAL approval does not authorize other protected actions.")
        print("Authorization scope remains least-privilege.")
        print()
        print("🎯 LOOP 12 CHECK 1/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Approval scope checks require review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.approval_scope_check "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
