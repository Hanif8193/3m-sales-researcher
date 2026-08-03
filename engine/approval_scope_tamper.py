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


def check(name, condition, details=""):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<46} {status}")
    if details and not condition:
        print(f"   └─ {details}")
    return condition


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — APPROVAL SCOPE TAMPER CHECK")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"

    if not project_path.exists():
        print("❌ Project record not found.")
        return 1

    project = load(project_path)
    lead_id = project.get("lead_id")

    matching = []

    for path in sorted(APPROVALS.glob("approval-*.json")):
        try:
            approval = load(path)
        except (json.JSONDecodeError, OSError):
            continue

        if approval.get("lead_id") == lead_id:
            matching.append((path, approval))

    results = []

    results.append(check(
        "Project lead identity is present",
        bool(lead_id)
    ))

    results.append(check(
        "Matching approval exists",
        len(matching) >= 1
    ))

    approved = [
        (path, approval)
        for path, approval in matching
        if approval.get("status") == "APPROVED"
    ]

    results.append(check(
        "Approved record exists",
        len(approved) >= 1
    ))

    if approved:
        approval_path, approval = approved[0]
    else:
        approval_path, approval = None, {}

    requested_action = approval.get("requested_action")

    results.append(check(
        "Approval action is protected",
        requested_action in PROTECTED_ACTIONS
    ))

    results.append(check(
        "Approval scope is exactly SEND_PROPOSAL",
        requested_action == "SEND_PROPOSAL"
    ))

    results.append(check(
        "Approval does not authorize CONTACT_CLIENT",
        requested_action != "CONTACT_CLIENT"
    ))

    results.append(check(
        "Approval does not authorize SEND_DELIVERY",
        requested_action != "SEND_DELIVERY"
    ))

    results.append(check(
        "Approval does not authorize DEPLOY_PRODUCTION",
        requested_action != "DEPLOY_PRODUCTION"
    ))

    results.append(check(
        "Approval does not authorize REAL_PAYMENT",
        requested_action != "REAL_PAYMENT"
    ))

    results.append(check(
        "Approval does not authorize SPEND_MONEY",
        requested_action != "SPEND_MONEY"
    ))

    results.append(check(
        "Approval is bound to project lead",
        approval.get("lead_id") == lead_id
    ))

    if approval_path:
        expected_id = approval_path.stem
        results.append(check(
            "Approval ID matches its file",
            approval.get("approval_id") == expected_id
        ))
    else:
        results.append(False)

    print()
    print("📊 APPROVAL SCOPE TAMPER RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Approval scope remains bound to SEND_PROPOSAL.")
        print("Approval cannot silently authorize another protected action.")
        print("Approval remains linked to the correct project lead.")
        print()
        print("🎯 LOOP 12 CHECK 2/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Approval scope tamper checks require review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.approval_scope_tamper "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
