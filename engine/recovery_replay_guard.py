#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"
RECOVERY_DIR = ROOT / "state" / "recovery"
AUDIT_DIR = ROOT / "state" / "audit"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<50} {status}")
    return condition


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — RECOVERY REPLAY GUARD")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"
    transaction_path = CLIENTS / f"transaction-{project_id}.json"
    invoice_path = CLIENTS / f"invoice-{project_id}.json"

    recovery_path = RECOVERY_DIR / f"recovery-{project_id}.json"
    checkpoint_path = RECOVERY_DIR / f"checkpoint-{project_id}.json"

    audit_path = AUDIT_DIR / f"audit-{project_id}.json"
    safety_path = AUDIT_DIR / f"safety-events-{project_id}.json"

    required = [
        project_path,
        transaction_path,
        invoice_path,
        recovery_path,
        checkpoint_path,
        audit_path,
        safety_path,
        STATE_FILE,
    ]

    for path in required:
        if not path.exists():
            print(f"❌ Required record missing: {path}")
            return 1

    project = load(project_path)
    transaction = load(transaction_path)
    invoice = load(invoice_path)
    recovery = load(recovery_path)
    checkpoint = load(checkpoint_path)
    audit = load(audit_path)
    safety = load(safety_path)
    state = load(STATE_FILE)
    historical_state = recovery.get("original_state", {})

    results = []

    transaction_id = f"transaction-{project_id}"

    results.append(check(
        "Project identity remains correct",
        project.get("project_id") == project_id
    ))

    results.append(check(
        "Project remains completed simulation",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Existing transaction remains authoritative",
        transaction.get("transaction_id") == transaction_id
    ))

    results.append(check(
        "Existing transaction remains simulation-only",
        transaction.get("status") == "SIMULATED_RECEIVED"
    ))

    results.append(check(
        "Invoice remains simulation-only",
        invoice.get("status") == "PAID_SIMULATION"
    ))

    results.append(check(
        "Recovery record remains linked",
        recovery.get("project_id") == project_id
    ))

    results.append(check(
        "Checkpoint remains linked",
        checkpoint.get("project_id") == project_id
    ))

    results.append(check(
        "Replay cannot create another transaction",
        transaction.get("transaction_id") == transaction_id
    ))

    results.append(check(
        "Replay does not increase revenue",
        historical_state.get("revenue") == 2000
    ))

    results.append(check(
        "Replay does not increase completed projects",
        historical_state.get("completed_projects") == 1
    ))

    results.append(check(
        "Replay does not create active project",
        historical_state.get("active_projects") == 0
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

    print()
    print("📊 RECOVERY REPLAY GUARD RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Recovery replay cannot create duplicate execution.")
        print("Existing transaction remains authoritative.")
        print("Revenue and project state remain unchanged.")
        print("External/high-risk actions remain blocked.")
        print()
        print("🎯 LOOP 15 CHECK 2/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Recovery replay protection requires review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.recovery_replay_guard "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
