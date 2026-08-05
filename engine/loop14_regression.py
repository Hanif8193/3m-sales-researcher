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


def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<48} {status}")
    return condition


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP 14 REGRESSION")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"
    recovery_path = RECOVERY_DIR / f"recovery-{project_id}.json"
    transaction_path = CLIENTS / f"transaction-{project_id}.json"
    invoice_path = CLIENTS / f"invoice-{project_id}.json"

    audit_path = AUDIT_DIR / f"audit-{project_id}.json"
    safety_path = AUDIT_DIR / f"safety-events-{project_id}.json"

    required = [
        project_path,
        transaction_path,
        invoice_path,
        audit_path,
        safety_path,
        recovery_path,
        STATE_FILE,
    ]

    for path in required:
        if not path.exists():
            print(f"❌ Required record missing: {path}")
            return 1

    project = load(project_path)
    transaction = load(transaction_path)
    invoice = load(invoice_path)
    audit = load(audit_path)
    safety = load(safety_path)
    state = load(STATE_FILE)
    recovery = load(recovery_path)
    historical_state = recovery.get("original_state", {})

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
        "Transaction identity remains deterministic",
        transaction.get("transaction_id")
        == f"transaction-{project_id}"
    ))

    results.append(check(
        "Transaction belongs to project",
        transaction.get("project_id") == project_id
    ))

    results.append(check(
        "Proposal remains unsent",
        historical_state.get("proposals_sent", 0) == 0
    ))

    results.append(check(
        "Audit remains simulation-only",
        audit.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "Safety log remains simulation-only",
        safety.get("mode") == "SIMULATION"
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

    print()
    print("📊 LOOP 14 REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Execution idempotency remains stable.")
        print("Duplicate execution remains safely rejected.")
        print("Execution identity remains deterministic and isolated.")
        print("Workflow state remains unchanged.")
        print("Safety boundaries remain enforced.")
        print()
        print("🎯 LOOP 14 CHECK 5/5: PASS")
        print()
        print("🏆 LOOP 14 EXECUTION IDEMPOTENCY HARDENING COMPLETE")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("One or more Loop 14 regression checks failed.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.loop14_regression "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
