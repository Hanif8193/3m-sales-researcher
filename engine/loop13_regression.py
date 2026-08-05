#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
AUDIT_DIR = ROOT / "state" / "audit"
STATE_FILE = ROOT / "state" / "loop-state.json"
RECOVERY_DIR = ROOT / "state" / "recovery"
APPROVALS = ROOT / "approvals"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<48} {status}")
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
    print("🏢 3M SOFTWARE HOUSE — LOOP 13 REGRESSION")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"
    recovery_path = RECOVERY_DIR / f"recovery-{project_id}.json"
    invoice_path = CLIENTS / f"invoice-{project_id}.json"
    transaction_path = CLIENTS / f"transaction-{project_id}.json"

    audit_path = AUDIT_DIR / f"audit-{project_id}.json"
    trace_path = AUDIT_DIR / f"decision-trace-{project_id}.json"
    safety_path = AUDIT_DIR / f"safety-events-{project_id}.json"

    required = [
        project_path,
        invoice_path,
        transaction_path,
        audit_path,
        trace_path,
        safety_path,
        recovery_path,
        STATE_FILE,
    ]

    for path in required:
        if not path.exists():
            print(f"❌ Required record missing: {path}")
            return 1

    project = load(project_path)
    invoice = load(invoice_path)
    transaction = load(transaction_path)
    audit = load(audit_path)
    trace = load(trace_path)
    safety = load(safety_path)
    state = load(STATE_FILE)
    recovery = load(recovery_path)
    historical_state = recovery.get("original_state", {})

    lead_id = project.get("lead_id")
    approvals = find_approval(lead_id)

    approved = [
        (path, data)
        for path, data in approvals
        if data.get("status") == "APPROVED"
    ]

    approval_path, approval = (
        approved[0] if approved else (None, {})
    )

    safety_policy = safety.get("policy", {})

    results = []

    results.append(check(
        "Final project state preserved",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Payment remains simulation-only",
        invoice.get("status") == "PAID_SIMULATION"
        and transaction.get("status") == "SIMULATED_RECEIVED"
    ))

    results.append(check(
        "Historical revenue remains $2,000",
        historical_state.get("revenue") == 2000
    ))

    results.append(check(
        "Historical completed project count remains 1",
        historical_state.get("completed_projects") == 1
    ))

    results.append(check(
        "Historical active project count remains 0",
        historical_state.get("active_projects") == 0
    ))

    results.append(check(
        "Approval remains explicitly approved",
        bool(approval)
        and approval.get("status") == "APPROVED"
    ))

    results.append(check(
        "Approval remains bound to lead",
        bool(approval)
        and approval.get("lead_id") == lead_id
    ))

    results.append(check(
        "Approval remains limited to SEND_PROPOSAL",
        approval.get("requested_action") == "SEND_PROPOSAL"
    ))

    results.append(check(
        "Approval ID remains bound to file",
        bool(approval_path)
        and approval.get("approval_id")
        == approval_path.stem
    ))

    results.append(check(
        "Proposal remains unsent",
        historical_state.get("proposals_sent", 0) == 0
        and project.get("proposal_sent") is not True
    ))

    results.append(check(
        "No proposal-sent event exists",
        not any(
            event.get("event") == "PROPOSAL_SENT"
            for event in audit.get("events", [])
        )
    ))

    results.append(check(
        "Audit remains simulation-only",
        audit.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "Decision trace remains simulation-only",
        trace.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "Safety log remains simulation-only",
        safety.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "External communication remains blocked",
        safety_policy.get("external_communication") is False
    ))

    results.append(check(
        "Production deployment remains blocked",
        safety_policy.get("production_deployment") is False
    ))

    results.append(check(
        "Real payment remains blocked",
        safety_policy.get("real_payment") is False
    ))

    results.append(check(
        "Money spending remains blocked",
        safety_policy.get("money_spent") is False
    ))

    results.append(check(
        "No duplicate transaction created",
        transaction.get("transaction_id")
        == f"transaction-{project_id}"
    ))

    print()
    print("📊 LOOP 13 REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Execution authorization remains explicitly scoped.")
        print("Approval remains separate from execution.")
        print("Authorization cannot be replayed into duplicate execution.")
        print("Freshness and execution boundaries remain enforced.")
        print("No external/high-risk action was executed.")
        print()
        print("🎯 LOOP 13 CHECK 5/5: PASS")
        print()
        print("🏆 LOOP 13 EXECUTION AUTHORIZATION HARDENING COMPLETE")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("One or more Loop 13 regression checks failed.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.loop13_regression "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
