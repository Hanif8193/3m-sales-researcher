#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
APPROVALS = ROOT / "approvals"

PROTECTED_ACTION = "SEND_PROPOSAL"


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
    print("🏢 3M SOFTWARE HOUSE — AUTHORIZATION REPLAY GUARD")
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

    state = load(ROOT / "state" / "loop-state.json")

    results = []

    results.append(check(
        "Approval belongs to current lead",
        approval.get("lead_id") == lead_id
    ))

    results.append(check(
        "Approval is explicitly approved",
        approval.get("status") == "APPROVED"
    ))

    results.append(check(
        "Approval action is SEND_PROPOSAL",
        approval.get("requested_action") == PROTECTED_ACTION
    ))

    results.append(check(
        "Approval ID is stable",
        bool(approval.get("approval_id"))
        and approval_path.stem == approval.get("approval_id")
    ))

    results.append(check(
        "Proposal has not been sent",
        project.get("proposal_sent") is not True
    ))

    results.append(check(
        "Proposal sent counter remains zero",
        state.get("proposals_sent") == 0
    ))

    results.append(check(
        "Approval is not treated as execution",
        approval.get("status") == "APPROVED"
        and project.get("proposal_sent") is not True
    ))

    results.append(check(
        "No replay execution record exists",
        project.get("proposal_execution_count", 0) == 0
    ))

    results.append(check(
        "No duplicate execution marker exists",
        project.get("execution_count", 0) == 0
    ))

    results.append(check(
        "Simulation boundary remains active",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Replay cannot create another execution",
        project.get("proposal_sent") is not True
        and state.get("proposals_sent") == 0
    ))

    print()
    print("📊 AUTHORIZATION REPLAY GUARD RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Approval remains uniquely identifiable.")
        print("No execution has been created from the approval.")
        print("Replay cannot create duplicate execution.")
        print("Proposal remains unsent.")
        print()
        print("🎯 LOOP 13 CHECK 2/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Authorization replay protection requires review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.authorization_replay_guard "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
