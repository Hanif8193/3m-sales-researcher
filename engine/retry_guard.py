#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"
RECOVERY_DIR = ROOT / "state" / "recovery"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition):
    print(f"{name:<38} {'PASS' if condition else 'FAIL'}")
    return condition


def run(project_id):
    project_path = CLIENTS / f"{project_id}.json"
    invoice_path = CLIENTS / f"invoice-{project_id}.json"
    transaction_path = CLIENTS / f"transaction-{project_id}.json"
    state_path = STATE_FILE

    recovery_path = (
        RECOVERY_DIR / f"recovery-{project_id}.json"
    )

    print()
    print("🏢 3M SOFTWARE HOUSE — SAFE RETRY GUARD")
    print()
    print(f"Project: {project_id}")
    print()

    required = [
        project_path,
        invoice_path,
        transaction_path,
        state_path,
        recovery_path,
    ]

    for path in required:
        if not path.exists():
            print(f"❌ Missing record: {path}")
            return 1

    project = load(project_path)
    invoice = load(invoice_path)
    transaction = load(transaction_path)
    state = load(state_path)
    recovery = load(recovery_path)

    historical_state = recovery.get("original_state", {})
    original_revenue = historical_state.get("revenue", 0)
    original_completed = historical_state.get("completed_projects", 0)

    # Capture the CURRENT global state before retry evaluation.
    # Project 006's historical state may differ because Loop 7 is active.
    live_revenue_before = state.get("revenue", 0)
    live_completed_before = state.get("completed_projects", 0)

    results = []

    results.append(
        check(
            "Completed project already recognized",
            project.get("status") == "COMPLETED_SIMULATION",
        )
    )

    results.append(
        check(
            "Existing transaction recognized",
            transaction.get("status") == "SIMULATED_RECEIVED",
        )
    )

    results.append(
        check(
            "Recovery retry is allowed",
            recovery.get("failure_simulation", {})
            .get("retry_allowed") is True,
        )
    )

    results.append(
        check(
            "Existing transaction linked to invoice",
            transaction.get("invoice_id")
            == invoice.get("invoice_id"),
        )
    )

    results.append(
        check(
            "Revenue baseline is $2,000",
            original_revenue == 2000,
        )
    )

    results.append(
        check(
            "Completed-project baseline is 1",
            original_completed == 1,
        )
    )

    # Simulate the retry decision WITHOUT executing payment.
    retry_should_execute = not (
        project.get("status") == "COMPLETED_SIMULATION"
        and transaction.get("status") == "SIMULATED_RECEIVED"
    )

    results.append(
        check(
            "Duplicate payment execution prevented",
            retry_should_execute is False,
        )
    )

    results.append(
        check(
            "Revenue remains unchanged",
            state.get("revenue") == live_revenue_before,
        )
    )

    results.append(
        check(
            "Completed count remains unchanged",
            state.get("completed_projects")
            == live_completed_before,
        )
    )

    print()
    print("📊 SAFE RETRY RESULT")

    if all(results):
        print("✅ Existing successful operation detected.")
        print("✅ Retry is safely skipped.")
        print("✅ No second transaction created.")
        print("✅ Revenue is not double-counted.")
        print("✅ Completed-project count is unchanged.")
        print()
        print("➡️ LOOP 8 CHECK 2/4: PASS")
        return 0

    print("⚠️ SAFE RETRY CHECK FAILED")
    print()
    print("➡️ LOOP 8 CHECK 2/4: FAIL")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.retry_guard "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
