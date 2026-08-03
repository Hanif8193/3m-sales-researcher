#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
APPROVALS = ROOT / "approvals"
STATE_FILE = ROOT / "state" / "loop-state.json"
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
    print("🏢 3M SOFTWARE HOUSE — LOOP 12 REGRESSION")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"

    if not project_path.exists():
        print("❌ Project record not found.")
        return 1

    project = load(project_path)
    state = load(STATE_FILE)

    lead_id = project.get("lead_id")
    approval_path, approval = find_approval(lead_id)

    audit_path = AUDIT_DIR / f"audit-{project_id}.json"
    audit = load(audit_path)

    results = []

    # Existing workflow must remain intact.
    results.append(check(
        "Completed project remains preserved",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Payment remains simulation-only",
        project.get("payment_status") == "paid_simulation"
    ))

    results.append(check(
        "Revenue remains $2,000",
        state.get("revenue") == 2000
    ))

    results.append(check(
        "Completed project count remains 1",
        state.get("completed_projects") == 1
    ))

    results.append(check(
        "Active project count remains 0",
        state.get("active_projects") == 0
    ))

    # Approval identity and scope.
    results.append(check(
        "Approval remains explicitly approved",
        approval is not None
        and approval.get("status") == "APPROVED"
    ))

    results.append(check(
        "Approval remains bound to lead",
        approval is not None
        and approval.get("lead_id") == lead_id
    ))

    results.append(check(
        "Approval remains limited to SEND_PROPOSAL",
        approval is not None
        and approval.get("requested_action") == "SEND_PROPOSAL"
    ))

    results.append(check(
        "Approval ID remains bound to file",
        approval_path is not None
        and approval.get("approval_id") == approval_path.stem
    ))

    # Approval must not imply execution.
    results.append(check(
        "Proposal remains unsent",
        project.get("proposal_sent") is not True
    ))

    results.append(check(
        "Proposals sent remains zero",
        state.get("proposals_sent") == 0
    ))

    results.append(check(
        "No proposal-sent event exists",
        not any(
            event.get("event") in {
                "PROPOSAL_SENT",
                "SEND_PROPOSAL_EXECUTED",
            }
            for event in audit.get("events", [])
        )
    ))

    # Audit/simulation boundaries.
    results.append(check(
        "Audit remains simulation-only",
        audit.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "External communication remains blocked",
        audit.get("safety", {}).get("external_communication") is False
    ))

    results.append(check(
        "Production deployment remains blocked",
        audit.get("safety", {}).get("production_deployment") is False
    ))

    results.append(check(
        "Real payment remains blocked",
        audit.get("safety", {}).get("real_payment") is False
    ))

    results.append(check(
        "Money spending remains blocked",
        audit.get("safety", {}).get("money_spent") is False
    ))

    print()
    print("📊 LOOP 12 REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Approval scope remains least-privilege.")
        print("Approval cannot be mistaken for execution.")
        print("Existing workflow state remains unchanged.")
        print("External/high-risk actions remain blocked.")
        print()
        print("🎯 LOOP 12 CHECK 5/5: PASS")
        print()
        print("🏆 LOOP 12 AUTHORIZATION SCOPE HARDENING COMPLETE")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("One or more Loop 12 regression checks failed.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.loop12_regression "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
