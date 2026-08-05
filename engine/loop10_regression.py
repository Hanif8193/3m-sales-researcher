#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"
AUDIT_DIR = ROOT / "state" / "audit"
RECOVERY_DIR = ROOT / "state" / "recovery"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition, details=""):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<42} {status}")
    if details and not condition:
        print(f"   └─ {details}")
    return condition


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP 10 REGRESSION")
    print()
    print(f"Project: {project_id}")
    print()

    project = load(CLIENTS / f"{project_id}.json")
    invoice = load(CLIENTS / f"invoice-{project_id}.json")
    transaction = load(CLIENTS / f"transaction-{project_id}.json")
    state = load(STATE_FILE)

    audit = load(AUDIT_DIR / f"audit-{project_id}.json")
    trace = load(AUDIT_DIR / f"decision-trace-{project_id}.json")
    safety = load(AUDIT_DIR / f"safety-events-{project_id}.json")

    recovery = load(RECOVERY_DIR / f"recovery-{project_id}.json")
    checkpoint = load(RECOVERY_DIR / f"checkpoint-{project_id}.json")
    historical_state = recovery.get("original_state", {})

    results = []

    results.append(check(
        "Final project state preserved",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Payment state preserved",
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
        "Workflow remains simulation-only",
        audit.get("mode") == "SIMULATION"
        and trace.get("mode") == "SIMULATION"
        and safety.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "Audit trail remains intact",
        audit.get("project_id") == project_id
        and len(audit.get("events", [])) >= 5
    ))

    results.append(check(
        "Decision trace remains intact",
        trace.get("project_id") == project_id
        and len(trace.get("decisions", [])) >= 5
    ))

    results.append(check(
        "Safety log remains intact",
        safety.get("project_id") == project_id
        and len(safety.get("events", [])) >= 5
    ))

    results.append(check(
        "Recovery state remains intact",
        recovery.get("project_id") == project_id
        and checkpoint.get("project_id") == project_id
    ))

    policy = safety.get("policy", {})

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
        "No duplicate transaction created",
        transaction.get("transaction_id")
        == f"transaction-{project_id}"
    ))

    results.append(check(
        "Project/payment linkage preserved",
        project.get("amount_received") == invoice.get("amount")
        == transaction.get("amount")
        and invoice.get("invoice_id") == transaction.get("invoice_id")
    ))

    print()
    print("📊 LOOP 10 REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("All Loop 10 health and readiness checks remain stable.")
        print("Workflow state remains consistent.")
        print("Audit and recovery records remain intact.")
        print("Safety restrictions remain enforced.")
        print("No duplicate payment or revenue was created.")
        print()
        print("🎯 LOOP 10 CHECK 5/5: PASS")
        print()
        print("🏆 LOOP 10 COMPLETE")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("One or more Loop 10 regression checks failed.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.loop10_regression "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
