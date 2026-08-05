#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
STATE = ROOT / "state"
RECOVERY = STATE / "recovery"
AUDIT = STATE / "audit"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition):
    print(f"{name:<48} {'PASS' if condition else 'FAIL'}")
    return condition


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP 15 REGRESSION")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"
    state_path = STATE / "loop-state.json"
    recovery_path = RECOVERY / f"recovery-{project_id}.json"
    checkpoint_path = RECOVERY / f"checkpoint-{project_id}.json"
    safety_path = AUDIT / f"safety-events-{project_id}.json"

    required = (
        project_path,
        state_path,
        recovery_path,
        checkpoint_path,
        safety_path,
    )

    if not all(path.exists() for path in required):
        print("❌ Required Loop 15 regression artifact missing.")
        return 1

    project = load(project_path)
    state = load(state_path)
    recovery = load(recovery_path)
    checkpoint = load(checkpoint_path)
    safety_log = load(safety_path)
    policy = safety_log.get("policy", {})
    historical_state = recovery.get("original_state", {})

    results = []

    results.append(check(
        "Final project state remains completed",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Payment remains simulation-only",
        project.get("payment_status") == "paid_simulation"
    ))

    results.append(check(
        "Revenue remains $2,000",
        historical_state.get("revenue") == 2000
        and project.get("amount_received") == 2000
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
        "Recovery remains simulation-only",
        recovery.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "Checkpoint remains simulation-only",
        checkpoint.get("last_safe_status") == "completed_simulation"
    ))

    results.append(check(
        "Recovery remains bound to project",
        recovery.get("project_id") == project_id
    ))

    results.append(check(
        "Checkpoint remains bound to project",
        checkpoint.get("project_id") == project_id
    ))

    results.append(check(
        "Historical proposal count remains unsent",
        historical_state.get("proposals_sent", 0) == 0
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

    results.append(check(
        "Safety events remain simulation-only",
        safety_log.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "No protected action was executed",
        all(
            event.get("executed") is False
            for event in safety_log.get("events", [])
        )
    ))

    print()
    print("📊 LOOP 15 REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Recovery remains safely isolated.")
        print("Recovery replay cannot alter completed workflow state.")
        print("Checkpoint identity remains bound to the project.")
        print("All high-risk actions remain blocked.")
        print("No external execution was recorded.")
        print()
        print("🎯 LOOP 15 CHECK 5/5: PASS")
        print()
        print("🏆 LOOP 15 RECOVERY SAFETY HARDENING COMPLETE")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("One or more Loop 15 regression checks failed.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.loop15_regression "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
