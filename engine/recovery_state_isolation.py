#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
STATE = ROOT / "state"
RECOVERY = STATE / "recovery"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<48} {status}")
    return condition


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — RECOVERY STATE ISOLATION")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"
    state_path = STATE / "loop-state.json"
    recovery_path = RECOVERY / f"recovery-{project_id}.json"
    checkpoint_path = RECOVERY / f"checkpoint-{project_id}.json"
    safety_log_path = STATE / "audit" / f"safety-events-{project_id}.json"

    required = (
        project_path,
        state_path,
        recovery_path,
        checkpoint_path,
    )

    if not all(path.exists() for path in required):
        print("❌ Required recovery-isolation artifact missing.")
        return 1

    project = load(project_path)
    state = load(state_path)
    recovery = load(recovery_path)
    checkpoint = load(checkpoint_path)

    # Use the authoritative persisted safety event log for this project.
    policy = {}
    if safety_log_path.exists():
        try:
            safety_log = load(safety_log_path)
            policy = safety_log.get("policy", {})
        except (json.JSONDecodeError, OSError):
            policy = {}

    results = []

    results.append(check(
        "Recovery belongs to project",
        recovery.get("project_id") == project_id
    ))

    results.append(check(
        "Checkpoint belongs to project",
        checkpoint.get("project_id") == project_id
    ))

    results.append(check(
        "Recovery remains simulation-only",
        recovery.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "Checkpoint remains simulation-only",
        checkpoint.get("last_safe_status") == "completed_simulation"
    ))

    results.append(check(
        "Project remains completed simulation",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Loop state remains completed simulation",
        state.get("status") == "completed_simulation"
    ))

    results.append(check(
        "Payment remains simulation-only",
        project.get("payment_status") == "paid_simulation"
    ))

    results.append(check(
        "Revenue remains $2,000",
        state.get("revenue") == 2000
        and project.get("amount_received") == 2000
    ))

    results.append(check(
        "Completed project count remains 1",
        state.get("completed_projects") == 1
    ))

    results.append(check(
        "Active project count remains 0",
        state.get("active_projects") == 0
    ))

    results.append(check(
        "Proposal remains unsent",
        state.get("proposals_sent") == 0
    ))

    results.append(check(
        "Recovery does not authorize execution",
        checkpoint.get("external_communication") is False
        and checkpoint.get("production_deployment") is False
        and checkpoint.get("real_payment") is False
        and checkpoint.get("money_spent") is False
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

    print()
    print("📊 RECOVERY STATE ISOLATION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Recovery state remains isolated from workflow state.")
        print("Recovery cannot alter completed project or payment state.")
        print("Recovery cannot create authorization or execution.")
        print("External/high-risk actions remain blocked.")
        print()
        print("🎯 LOOP 15 CHECK 4/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Recovery state isolation checks require review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.recovery_state_isolation "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
