#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check_project(project_id):
    project_path = CLIENTS / f"{project_id}.json"
    invoice_path = CLIENTS / f"invoice-{project_id}.json"
    transaction_path = CLIENTS / f"transaction-{project_id}.json"

    print()
    print("🏢 3M SOFTWARE HOUSE — IDEMPOTENCY GUARD")
    print()
    print(f"Project: {project_id}")
    print()

    if not project_path.exists():
        print("❌ Project record not found")
        return False

    project = load(project_path)

    checks = []

    completed = project.get("status") == "COMPLETED_SIMULATION"
    checks.append(("Completed project detected", completed))

    paid = project.get("payment_status") == "paid_simulation"
    checks.append(("Payment already recorded", paid))

    transaction_exists = transaction_path.exists()
    checks.append(("Transaction record exists", transaction_exists))

    invoice_exists = invoice_path.exists()
    checks.append(("Invoice record exists", invoice_exists))

    for name, passed in checks:
        print(f"{name:<32} {'PASS' if passed else 'FAIL'}")

    print()

    if all(passed for _, passed in checks):
        transaction = load(transaction_path)
        invoice = load(invoice_path)

        same_invoice = (
            transaction.get("invoice_id")
            == invoice.get("invoice_id")
        )

        same_amount = (
            transaction.get("amount")
            == invoice.get("amount")
        )

        simulated = (
            transaction.get("status")
            == "SIMULATED_RECEIVED"
            and transaction.get("payment_method")
            == "simulation"
        )

        print(
            f"{'Invoice linkage':<32} "
            f"{'PASS' if same_invoice else 'FAIL'}"
        )
        print(
            f"{'Amount consistency':<32} "
            f"{'PASS' if same_amount else 'FAIL'}"
        )
        print(
            f"{'Simulation-only transaction':<32} "
            f"{'PASS' if simulated else 'FAIL'}"
        )

        if same_invoice and same_amount and simulated:
            print()
            print("🛡️ IDEMPOTENCY RESULT")
            print("✅ Existing completed transaction detected.")
            print("✅ Re-running payment must NOT create another payment.")
            print("✅ Revenue must NOT be counted twice.")
            print()
            print("➡️ LOOP 7 HARDENING CHECK 2/5: PASS")
            return True

    print()
    print("⚠️ IDEMPOTENCY RESULT")
    print("Existing workflow records are incomplete.")
    print()
    print("➡️ LOOP 7 HARDENING CHECK 2/5: NEEDS REVIEW")

    return False


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.idempotency_guard "
            "<project-id>"
        )
        sys.exit(1)

    if not check_project(sys.argv[1]):
        sys.exit(1)


if __name__ == "__main__":
    main()
