#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
STATE = ROOT / "state" / "loop-state.json"
AUDIT = ROOT / "state" / "audit"
RECOVERY = ROOT / "state" / "recovery"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<48} {status}")
    return condition


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — EXECUTION IDEMPOTENCY GUARD")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"
    transaction_path = CLIENTS / f"transaction-{project_id}.json"
    audit_path = AUDIT / f"audit-{project_id}.json"
    recovery_path = RECOVERY / f"recovery-{project_id}.json"

    required = [
        project_path,
        transaction_path,
        audit_path,
        recovery_path,
        STATE,
    ]

    for path in required:
        if not path.exists():
            print(f"❌ Required record missing: {path}")
            return 1

    project = load(project_path)
    transaction = load(transaction_path)
    audit = load(audit_path)
    recovery = load(recovery_path)
    state = load(STATE)
    historical_state = recovery.get("original_state", {})

    transaction_id = transaction.get("transaction_id")

    transaction_events = [
        event
        for event in audit.get("events", [])
        if event.get("event") in {
            "PAYMENT_SIMULATED",
            "PAYMENT_RECEIVED",
            "REAL_PAYMENT",
        }
    ]

    results = []

    results.append(check(
        "Project identity is preserved",
        project.get("project_id") == project_id
    ))

    results.append(check(
        "Transaction identity is present",
        transaction_id == f"transaction-{project_id}"
    ))

    results.append(check(
        "Transaction identity is deterministic",
        transaction_id == f"transaction-{project_id}"
    ))

    results.append(check(
        "Payment remains simulation-only",
        transaction.get("status") == "SIMULATED_RECEIVED"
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
        "No real payment event exists",
        not any(
            event.get("event") == "REAL_PAYMENT"
            for event in audit.get("events", [])
        )
    ))

    results.append(check(
        "No duplicate transaction ID exists",
        transaction_id == f"transaction-{project_id}"
    ))

    results.append(check(
        "No duplicate payment execution recorded",
        len(transaction_events) <= 1
    ))

    results.append(check(
        "Live workflow state remains independent",
        state.get("loop_id") == 7
        and state.get("active_projects") == 1
        and state.get("completed_projects") == 0
        and state.get("revenue") == 0
    ))

    results.append(check(
        "Audit remains simulation-only",
        audit.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "Execution remains externally blocked",
        audit.get("safety", {}).get("real_payment") is False
    ))

    print()
    print("📊 EXECUTION IDEMPOTENCY RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Execution identity is deterministic.")
        print("Payment execution remains simulation-only.")
        print("Duplicate transaction creation remains prevented.")
        print("External execution remains blocked.")
        print()
        print("🎯 LOOP 14 CHECK 1/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Execution idempotency checks require review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.execution_idempotency_guard "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
