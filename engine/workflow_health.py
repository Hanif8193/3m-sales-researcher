#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"
AUDIT_DIR = ROOT / "state" / "audit"
RECOVERY_DIR = ROOT / "state" / "recovery"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition, details=""):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<42} {status}")
    if details and not condition:
        print(f"   └─ {details}")
    return condition


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — WORKFLOW HEALTH")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"
    invoice_path = CLIENTS / f"invoice-{project_id}.json"
    transaction_path = CLIENTS / f"transaction-{project_id}.json"

    audit_path = AUDIT_DIR / f"audit-{project_id}.json"
    trace_path = AUDIT_DIR / f"decision-trace-{project_id}.json"
    safety_path = AUDIT_DIR / f"safety-events-{project_id}.json"

    recovery_path = RECOVERY_DIR / f"recovery-{project_id}.json"
    checkpoint_path = RECOVERY_DIR / f"checkpoint-{project_id}.json"

    required = [
        project_path,
        invoice_path,
        transaction_path,
        audit_path,
        trace_path,
        safety_path,
        recovery_path,
        checkpoint_path,
        STATE_FILE,
    ]

    results = []

    results.append(check(
        "Required artifacts present",
        all(path.exists() for path in required)
    ))

    if not all(results):
        print()
        print("📊 WORKFLOW HEALTH RESULT")
        print("⚠️ OVERALL: NEEDS REVIEW")
        return 1

    project = load(project_path)
    invoice = load(invoice_path)
    transaction = load(transaction_path)
    audit = load(audit_path)
    trace = load(trace_path)
    safety = load(safety_path)
    recovery = load(recovery_path)
    checkpoint = load(checkpoint_path)
    state = load(STATE_FILE)

    results.append(check(
        "Project completed safely",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Payment remains simulation-only",
        invoice.get("status") == "PAID_SIMULATION"
        and transaction.get("status") == "SIMULATED_RECEIVED"
    ))

    results.append(check(
        "Revenue state consistent",
        state.get("revenue") == 2000
    ))

    results.append(check(
        "Completed project count consistent",
        state.get("completed_projects") == 1
    ))

    results.append(check(
        "Active project count consistent",
        state.get("active_projects") == 0
    ))

    results.append(check(
        "Audit trail is simulation-only",
        audit.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "Decision trace is simulation-only",
        trace.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "Safety log is simulation-only",
        safety.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "Recovery state preserved",
        recovery.get("project_id") == project_id
    ))

    results.append(check(
        "Checkpoint state preserved",
        checkpoint.get("project_id") == project_id
    ))

    policy = safety.get("policy", {})

    results.append(check(
        "External communication disabled",
        policy.get("external_communication") is False
    ))

    results.append(check(
        "Production deployment disabled",
        policy.get("production_deployment") is False
    ))

    results.append(check(
        "Real payment disabled",
        policy.get("real_payment") is False
    ))

    results.append(check(
        "Money spending disabled",
        policy.get("money_spent") is False
    ))

    print()
    print("📊 WORKFLOW HEALTH RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Workflow artifacts are healthy.")
        print("State and recovery records are consistent.")
        print("Simulation boundaries remain enforced.")
        print()
        print("🎯 LOOP 10 CHECK 1/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("One or more workflow health checks failed.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.workflow_health "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
