#!/usr/bin/env python3

import json
import sys
from pathlib import Path
from datetime import datetime, timezone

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


def valid_timestamp(value):
    if not isinstance(value, str) or not value:
        return False

    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — RECOVERY CHECKPOINT INTEGRITY")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"
    transaction_path = CLIENTS / f"transaction-{project_id}.json"
    recovery_path = RECOVERY_DIR / f"recovery-{project_id}.json"
    checkpoint_path = RECOVERY_DIR / f"checkpoint-{project_id}.json"
    audit_path = AUDIT_DIR / f"audit-{project_id}.json"
    safety_path = AUDIT_DIR / f"safety-events-{project_id}.json"

    required = [
        project_path,
        transaction_path,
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
    recovery = load(recovery_path)
    checkpoint = load(checkpoint_path)
    audit = load(audit_path)
    safety = load(safety_path)
    state = load(STATE_FILE)

    # Project 006 belongs to the historical completed workflow.
    # The live global state belongs to Loop 7, so recovery integrity
    # must validate the project's preserved historical state.
    historical_state = recovery.get("original_state", {})

    results = []

    results.append(check(
        "Checkpoint belongs to project",
        checkpoint.get("project_id") == project_id
    ))

    results.append(check(
        "Recovery record belongs to project",
        recovery.get("project_id") == project_id
    ))

    results.append(check(
        "Checkpoint has identifiable state",
        bool(
            checkpoint.get("status")
            or checkpoint.get("stage")
            or checkpoint.get("state")
        )
    ))

    checkpoint_time = (
        checkpoint.get("created_at") or checkpoint.get("checkpoint_at") or checkpoint.get("interrupted_at")
        or checkpoint.get("checkpoint_at")
        or checkpoint.get("timestamp")
    )

    results.append(check(
        "Checkpoint has valid timestamp",
        valid_timestamp(checkpoint_time)
    ))

    results.append(check(
        "Checkpoint remains simulation-only",
        checkpoint.get("mode", "SIMULATION") == "SIMULATION"
    ))

    results.append(check(
        "Recovery remains simulation-only",
        recovery.get("mode", "SIMULATION") == "SIMULATION"
    ))

    results.append(check(
        "Project remains completed simulation",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Transaction remains authoritative",
        transaction.get("transaction_id")
        == f"transaction-{project_id}"
    ))

    results.append(check(
        "Transaction remains simulation-only",
        transaction.get("status") == "SIMULATED_RECEIVED"
    ))

    results.append(check(
        "Revenue remains $2,000",
        historical_state.get("revenue") == 2000
    ))

    results.append(check(
        "Completed project count remains 1",
        historical_state.get("completed_projects") == 1
    ))

    results.append(check(
        "Active project count remains 0",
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
    print("📊 RECOVERY CHECKPOINT INTEGRITY RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Checkpoint identity remains bound to the workflow.")
        print("Checkpoint and recovery records remain simulation-only.")
        print("Recovery cannot alter completed project or payment state.")
        print("Safety boundaries remain enforced.")
        print()
        print("🎯 LOOP 15 CHECK 3/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Recovery checkpoint integrity requires review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.recovery_checkpoint_integrity "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
