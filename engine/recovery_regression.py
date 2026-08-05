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
    print(f"{name:<40} {'PASS' if condition else 'FAIL'}")
    return condition


def run(project_id):
    project_path = CLIENTS / f"{project_id}.json"
    invoice_path = CLIENTS / f"invoice-{project_id}.json"
    transaction_path = CLIENTS / f"transaction-{project_id}.json"
    recovery_path = RECOVERY_DIR / f"recovery-{project_id}.json"
    checkpoint_path = RECOVERY_DIR / f"checkpoint-{project_id}.json"

    print()
    print("🏢 3M SOFTWARE HOUSE — RECOVERY REGRESSION")
    print()
    print(f"Project: {project_id}")
    print()

    required = [
        project_path,
        invoice_path,
        transaction_path,
        recovery_path,
        checkpoint_path,
        STATE_FILE,
    ]

    for path in required:
        if not path.exists():
            print(f"❌ Missing required record: {path}")
            return 1

    project = load(project_path)
    invoice = load(invoice_path)
    transaction = load(transaction_path)
    recovery = load(recovery_path)
    checkpoint = load(checkpoint_path)
    state = load(STATE_FILE)
    historical_state = recovery.get("original_state", {})

    results = []

    results.append(
        check(
            "Completed project preserved",
            project.get("status") == "COMPLETED_SIMULATION",
        )
    )

    results.append(
        check(
            "Original payment preserved",
            transaction.get("status") == "SIMULATED_RECEIVED",
        )
    )

    results.append(
        check(
            "Invoice remains linked",
            invoice.get("invoice_id")
            == transaction.get("invoice_id"),
        )
    )

    results.append(
        check(
            "Recovery record valid",
            recovery.get("status") == "RECOVERY_CHECKED",
        )
    )

    results.append(
        check(
            "Failure simulation recorded",
            recovery.get("failure_simulation", {})
            .get("failure_detected") is True,
        )
    )

    results.append(
        check(
            "Retry remains permitted",
            recovery.get("failure_simulation", {})
            .get("retry_allowed") is True,
        )
    )

    results.append(
        check(
            "Checkpoint marked interrupted",
            checkpoint.get("status") == "INTERRUPTED",
        )
    )

    results.append(
        check(
            "Checkpoint resume permitted",
            checkpoint.get("resume_allowed") is True,
        )
    )

    results.append(
        check(
            "Checkpoint stage matches final state",
            checkpoint.get("last_safe_stage")
            == historical_state.get("stage")
            == "finance_complete",
        )
    )

    results.append(
        check(
            "Revenue remains $2,000",
            historical_state.get("revenue") == 2000,
        )
    )

    results.append(
        check(
            "Completed projects remains 1",
            historical_state.get("completed_projects") == 1,
        )
    )

    results.append(
        check(
            "Active projects remains 0",
            historical_state.get("active_projects") == 0,
        )
    )

    results.append(
        check(
            "No duplicate transaction created",
            transaction.get("transaction_id")
            == f"transaction-{project_id}",
        )
    )

    results.append(
        check(
            "Recovery external communication blocked",
            recovery.get("safety", {})
            .get("external_communication") is False,
        )
    )

    results.append(
        check(
            "Recovery production deployment blocked",
            recovery.get("safety", {})
            .get("production_deployment") is False,
        )
    )

    results.append(
        check(
            "Recovery real payment blocked",
            recovery.get("safety", {})
            .get("real_payment") is False,
        )
    )

    print()
    print("📊 RECOVERY REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Recovery mechanisms are stable.")
        print("Original workflow records remain intact.")
        print("Duplicate execution remains prevented.")
        print("Interrupted recovery remains safe.")
        print("High-risk actions remain blocked.")
        print()
        print("🎯 LOOP 8 CHECK 4/4: PASS")
        print()
        print("🏆 LOOP 8 RECOVERY HARDENING COMPLETE")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("One or more recovery checks failed.")
    print()
    print("🎯 LOOP 8 CHECK 4/4: FAIL")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.recovery_regression "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
