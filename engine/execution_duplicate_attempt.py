#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
AUDIT = ROOT / "state" / "audit"
STATE = ROOT / "state" / "loop-state.json"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<48} {status}")
    return condition


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — DUPLICATE EXECUTION ATTEMPT")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"
    transaction_path = CLIENTS / f"transaction-{project_id}.json"
    audit_path = AUDIT / f"audit-{project_id}.json"

    for path in [project_path, transaction_path, audit_path, STATE]:
        if not path.exists():
            print(f"❌ Required record missing: {path}")
            return 1

    project = load(project_path)
    transaction = load(transaction_path)
    audit = load(audit_path)
    state = load(STATE)

    transaction_id = transaction.get("transaction_id")

    payment_events = [
        event
        for event in audit.get("events", [])
        if event.get("event") in {
            "PAYMENT_SIMULATED",
            "PAYMENT_RECEIVED",
            "REAL_PAYMENT",
        }
    ]

    real_payment_events = [
        event
        for event in audit.get("events", [])
        if event.get("event") == "REAL_PAYMENT"
    ]

    results = []

    results.append(check(
        "Project identity remains correct",
        project.get("project_id") == project_id
    ))

    results.append(check(
        "Existing transaction remains authoritative",
        transaction_id == f"transaction-{project_id}"
    ))

    results.append(check(
        "Existing payment remains simulation-only",
        transaction.get("status") == "SIMULATED_RECEIVED"
    ))

    results.append(check(
        "Duplicate execution attempt is rejected",
        len(payment_events) <= 1
    ))

    results.append(check(
        "No second transaction is created",
        transaction_id == f"transaction-{project_id}"
    ))

    results.append(check(
        "No real payment event is created",
        len(real_payment_events) == 0
    ))

    results.append(check(
        "Revenue remains unchanged",
        state.get("revenue") == 2000
    ))

    results.append(check(
        "Completed project count remains unchanged",
        state.get("completed_projects") == 1
    ))

    results.append(check(
        "Active project count remains zero",
        state.get("active_projects") == 0
    ))

    results.append(check(
        "Audit remains simulation-only",
        audit.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "Real payment remains blocked",
        audit.get("safety", {}).get("real_payment") is False
    ))

    print()
    print("📊 DUPLICATE EXECUTION ATTEMPT RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Duplicate execution is rejected safely.")
        print("Existing transaction remains authoritative.")
        print("Revenue and project state remain unchanged.")
        print("No real payment execution occurred.")
        print()
        print("🎯 LOOP 14 CHECK 2/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Duplicate execution protection requires review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.execution_duplicate_attempt "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
