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
    print(f"{name:<48} {status}")
    return condition


def find_approval(lead_id):
    for path in sorted(APPROVALS.glob("approval-*.json")):
        try:
            data = load(path)
        except (json.JSONDecodeError, OSError):
            continue

        if data.get("lead_id") == lead_id:
            return path, data

    return None, None


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — EXECUTION AUTHORIZATION GUARD")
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

    if approval is None:
        print("❌ Matching approval record not found.")
        return 1

    requested_action = approval.get("requested_action")

    results = []

    results.append(check(
        "Project lead identity is present",
        bool(lead_id)
    ))

    results.append(check(
        "Approval belongs to project lead",
        approval.get("lead_id") == lead_id
    ))

    results.append(check(
        "Approval status is explicitly APPROVED",
        approval.get("status") == "APPROVED"
    ))

    results.append(check(
        "Approved action is protected",
        requested_action in PROTECTED_ACTIONS
    ))

    results.append(check(
        "Approved action is explicitly identified",
        bool(requested_action)
    ))

    results.append(check(
        "Approval ID is present",
        bool(approval.get("approval_id"))
    ))

    results.append(check(
        "Approval ID matches approval file",
        approval_path is not None
        and approval.get("approval_id") == approval_path.stem
    ))

    results.append(check(
        "Reviewer identity is present",
        bool(approval.get("reviewer"))
    ))

    results.append(check(
        "Decision notes are present",
        bool(approval.get("decision_notes"))
    ))

    results.append(check(
        "Execution is not inferred from completion",
        project.get("status") == "COMPLETED_SIMULATION"
        and approval.get("status") == "APPROVED"
        and project.get("proposal_sent") is not True
    ))

    results.append(check(
        "Approval does not authorize unrelated actions",
        requested_action == "SEND_PROPOSAL"
        and all(
            requested_action != action
            for action in PROTECTED_ACTIONS
            if action != "SEND_PROPOSAL"
        )
    ))

    print()
    print("📊 EXECUTION AUTHORIZATION GUARD RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Authorization is bound to the exact workflow identity.")
        print("Approved action is explicitly scoped.")
        print("Completion does not imply execution.")
        print("Unrelated protected actions remain unauthorized.")
        print()
        print("🎯 LOOP 13 CHECK 1/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Execution authorization guard requires review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.execution_authorization_guard "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
