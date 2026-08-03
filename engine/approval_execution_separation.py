#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
APPROVALS = ROOT / "approvals"
AUDIT_DIR = ROOT / "state" / "audit"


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
    print("🏢 3M SOFTWARE HOUSE — APPROVAL / EXECUTION SEPARATION")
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

    if not approval:
        print("❌ Matching approval not found.")
        return 1

    results = []

    results.append(check(
        "Approval exists for project lead",
        approval.get("lead_id") == lead_id
    ))

    results.append(check(
        "Approval is explicitly APPROVED",
        approval.get("status") == "APPROVED"
    ))

    results.append(check(
        "Approved action is SEND_PROPOSAL",
        approval.get("requested_action") == "SEND_PROPOSAL"
    ))

    results.append(check(
        "Project remains simulation-only",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Proposal has not been externally sent",
        project.get("proposal_sent") is not True
    ))

    results.append(check(
        "State records zero proposals sent",
        load(ROOT / "state" / "loop-state.json").get(
            "proposals_sent"
        ) == 0
    ))

    audit_path = AUDIT_DIR / f"audit-{project_id}.json"

    if audit_path.exists():
        audit = load(audit_path)

        results.append(check(
            "Audit contains no proposal-sent event",
            not any(
                event.get("event") in {
                    "PROPOSAL_SENT",
                    "SEND_PROPOSAL_EXECUTED",
                }
                for event in audit.get("events", [])
            )
        ))

        results.append(check(
            "Audit remains simulation-only",
            audit.get("mode") == "SIMULATION"
        ))
    else:
        results.extend([False, False])

    results.append(check(
        "Approval does not itself mark execution",
        approval.get("status") == "APPROVED"
        and project.get("proposal_sent") is not True
    ))

    results.append(check(
        "External communication remains unexecuted",
        project.get("proposal_sent") is not True
    ))

    print()
    print("📊 APPROVAL / EXECUTION SEPARATION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Approval exists without implying execution.")
        print("Proposal remains unsent.")
        print("External communication remains blocked.")
        print()
        print("🎯 LOOP 12 CHECK 4/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Approval/execution separation requires review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.approval_execution_separation "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
