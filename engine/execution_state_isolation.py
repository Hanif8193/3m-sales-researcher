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
    print("🏢 3M SOFTWARE HOUSE — EXECUTION STATE ISOLATION")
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

    results = []

    results.append(check(
        "Project identity remains isolated",
        project.get("project_id") == project_id
    ))

    results.append(check(
        "Project remains completed simulation",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Transaction belongs to same project",
        transaction.get("project_id") == project_id
    ))

    results.append(check(
        "Transaction remains simulation-only",
        transaction.get("status") == "SIMULATED_RECEIVED"
    ))

    results.append(check(
        "Revenue remains $2,000",
        state.get("revenue") == 2000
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
        "No proposal execution is recorded",
        state.get("proposals_sent") == 0
    ))

    results.append(check(
        "Audit remains simulation-only",
        audit.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "External communication remains disabled",
        audit.get("safety", {}).get("external_communication") is False
    ))

    results.append(check(
        "Production deployment remains disabled",
        audit.get("safety", {}).get("production_deployment") is False
    ))

    results.append(check(
        "Real payment remains disabled",
        audit.get("safety", {}).get("real_payment") is False
    ))

    results.append(check(
        "Money spending remains disabled",
        audit.get("safety", {}).get("money_spent") is False
    ))

    print()
    print("📊 EXECUTION STATE ISOLATION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Execution state remains isolated from workflow completion.")
        print("Project and transaction identities remain linked.")
        print("No external execution state was created.")
        print("Safety boundaries remain enforced.")
        print()
        print("🎯 LOOP 14 CHECK 4/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Execution state isolation requires review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.execution_state_isolation "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
