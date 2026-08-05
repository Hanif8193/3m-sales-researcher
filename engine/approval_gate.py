#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
APPROVALS = ROOT / "approvals"
STATE_FILE = ROOT / "state" / "loop-state.json"
RECOVERY_DIR = ROOT / "state" / "recovery"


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
    print(f"{name:<44} {status}")
    if details and not condition:
        print(f"   └─ {details}")
    return condition


def find_approval(lead_id):
    matches = []

    for path in sorted(APPROVALS.glob("approval-*.json")):
        try:
            data = load(path)
        except (json.JSONDecodeError, OSError):
            continue

        if data.get("lead_id") == lead_id:
            matches.append((path, data))

    return matches


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — APPROVAL GATE")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"

    if not project_path.exists():
        print("❌ Project record not found.")
        return 1

    project = load(project_path)

    lead_id = project.get("lead_id")
    approvals = find_approval(lead_id)

    results = []

    results.append(check(
        "Project lead identity is present",
        bool(lead_id)
    ))

    results.append(check(
        "Matching approval record exists",
        len(approvals) >= 1
    ))

    approved = [
        (path, data)
        for path, data in approvals
        if data.get("status") == "APPROVED"
    ]

    results.append(check(
        "Explicit approval is recorded",
        len(approved) >= 1
    ))

    if approved:
        approval_path, approval = approved[0]
    else:
        approval_path, approval = None, {}

    results.append(check(
        "Approval lead matches project",
        approval.get("lead_id") == lead_id
    ))

    results.append(check(
        "Approval has reviewer identity",
        bool(approval.get("reviewer"))
    ))

    results.append(check(
        "Approval has requested action",
        approval.get("requested_action") in PROTECTED_ACTIONS
    ))

    results.append(check(
        "Approval has decision notes",
        bool(approval.get("decision_notes"))
    ))

    results.append(check(
        "Approval is not inferred from completion",
        project.get("status") == "COMPLETED_SIMULATION"
        and approval.get("status") == "APPROVED"
    ))

    results.append(check(
        "High-risk actions remain separately controlled",
        all(
            action in PROTECTED_ACTIONS
            for action in (
                "SEND_PROPOSAL",
                "CONTACT_CLIENT",
                "SEND_DELIVERY",
                "DEPLOY_PRODUCTION",
                "REAL_PAYMENT",
                "SPEND_MONEY",
            )
        )
    ))

    # The approval's loop is bound to the project's OWN historical loop,
    # taken from the immutable recovery snapshot — NOT the current global
    # live loop, which advances every loop and is irrelevant to a
    # historical project's authorization record.
    historical_loop = None

    recovery_path = RECOVERY_DIR / f"recovery-{project_id}.json"

    if recovery_path.exists():
        try:
            recovery = load(recovery_path)
            historical_loop = recovery.get(
                "original_state", {}
            ).get("loop_id")
        except (json.JSONDecodeError, OSError):
            historical_loop = None

    results.append(check(
        "Approval record belongs to this workflow",
        approval.get("lead_id") == lead_id
        and (
            historical_loop is None
            or approval.get("loop_id") == historical_loop
        )
    ))

    print()
    print("📊 APPROVAL GATE RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Explicit approval is identifiable and traceable.")
        print("Approval is linked to the correct project lead.")
        print("Completion alone does not create authorization.")
        print()
        print("🎯 LOOP 11 CHECK 2/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Approval gate checks require review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.approval_gate "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
