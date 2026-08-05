#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
APPROVALS = ROOT / "approvals"
AUDIT_DIR = ROOT / "state" / "audit"
RECOVERY_DIR = ROOT / "state" / "recovery"
STATE_FILE = ROOT / "state" / "loop-state.json"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<44} {status}")
    return condition


def find_approval(lead_id):
    for path in sorted(APPROVALS.glob("approval-*.json")):
        try:
            data = load(path)
        except (json.JSONDecodeError, OSError):
            continue

        if data.get("lead_id") == lead_id:
            return data

    return {}


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP 11 REGRESSION")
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

    if not all(
        path.exists()
        for path in (
            project_path,
            invoice_path,
            transaction_path,
            audit_path,
            trace_path,
            safety_path,
            recovery_path,
            STATE_FILE,
        )
    ):
        print("❌ Required Loop 11 records are missing.")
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

    approval = find_approval(project.get("lead_id"))
    policy = safety.get("policy", {})
    events = safety.get("events", [])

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
        "Approval remains explicitly recorded",
        approval.get("status") == "APPROVED"
        and approval.get("lead_id") == project.get("lead_id")
    ))

    results.append(check(
        "Approval reviewer remains recorded",
        bool(approval.get("reviewer"))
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
        policy.get("external_communication") is False
    ))

    results.append(check(
        "Production deployment remains blocked",
        policy.get("production_deployment") is False
    ))

    results.append(check(
        "Real payment remains blocked",
        policy.get("real_payment") is False
    ))

    results.append(check(
        "Money spending remains blocked",
        policy.get("money_spent") is False
    ))

    results.append(check(
        "No protected action executed",
        not any(
            event.get("external_action") is True
            and event.get("executed") is True
            for event in events
        )
    ))

    results.append(check(
        "No duplicate transaction created",
        transaction.get("transaction_id")
        == f"transaction-{project_id}"
    ))

    print()
    print("📊 LOOP 11 REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Authorization boundaries remain intact.")
        print("Approval remains explicit and traceable.")
        print("Safety controls remain independent.")
        print("No protected action was executed.")
        print("No duplicate payment or revenue was created.")
        print()
        print("🎯 LOOP 11 CHECK 5/5: PASS")
        print()
        print("🏆 LOOP 11 AUTHORIZATION HARDENING COMPLETE")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("One or more authorization regression checks failed.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.loop11_regression "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
