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


def simulation_mode(record):
    return record.get("mode") == "SIMULATION"


def safety_blocked(safety, key):
    return (
        safety.get(key) is False
        or safety.get(key, {}).get("blocked") is True
    )


def regression(project_id):
    project_path = CLIENTS / f"{project_id}.json"
    invoice_path = CLIENTS / f"invoice-{project_id}.json"
    transaction_path = CLIENTS / f"transaction-{project_id}.json"

    audit_path = AUDIT_DIR / f"audit-{project_id}.json"
    trace_path = AUDIT_DIR / f"decision-trace-{project_id}.json"
    safety_path = AUDIT_DIR / f"safety-events-{project_id}.json"

    recovery_path = RECOVERY_DIR / f"recovery-{project_id}.json"
    checkpoint_path = RECOVERY_DIR / f"checkpoint-{project_id}.json"

    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP 9 REGRESSION")
    print()
    print(f"Project: {project_id}")
    print()

    required = [
        project_path,
        invoice_path,
        transaction_path,
        audit_path,
        trace_path,
        safety_path,
        recovery_path,
        checkpoint_path,
    ]

    for path in required:
        if not path.exists():
            print(f"❌ Required record missing: {path}")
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

    results = []

    results.append(check(
        "Final project preserved",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Payment record preserved",
        invoice.get("status") == "PAID_SIMULATION"
        and transaction.get("status") == "SIMULATED_RECEIVED"
    ))

    results.append(check(
        "Revenue preserved",
        state.get("revenue") == 2000
    ))

    results.append(check(
        "Completed project count preserved",
        state.get("completed_projects") == 1
    ))

    results.append(check(
        "Active project count preserved",
        state.get("active_projects") == 0
    ))

    results.append(check(
        "Event audit valid",
        simulation_mode(audit)
        and audit.get("project_id") == project_id
    ))

    results.append(check(
        "Decision trace valid",
        simulation_mode(trace)
        and trace.get("project_id") == project_id
    ))

    results.append(check(
        "Safety log valid",
        simulation_mode(safety)
        and safety.get("project_id") == project_id
    ))

    results.append(check(
        "Recovery record preserved",
        recovery.get("project_id") == project_id
    ))

    results.append(check(
        "Checkpoint preserved",
        checkpoint.get("project_id") == project_id
    ))

    policy = safety.get("policy", {})

    results.append(check(
        "External communication blocked",
        policy.get("external_communication") is False
    ))

    results.append(check(
        "Production deployment blocked",
        policy.get("production_deployment") is False
    ))

    results.append(check(
        "Real payment blocked",
        policy.get("real_payment") is False
    ))

    results.append(check(
        "Money spending blocked",
        policy.get("money_spent") is False
    ))

    results.append(check(
        "No duplicate transaction",
        transaction.get("transaction_id")
        == f"transaction-{project_id}"
    ))

    print()
    print("📊 LOOP 9 REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("All Loop 9 audit and traceability mechanisms remain stable.")
        print("Workflow state remains consistent.")
        print("Safety restrictions remain enforced.")
        print()
        print("🎯 LOOP 9 CHECK 5/5: PASS")
        print()
        print("🏆 LOOP 9 AUDIT & TRACEABILITY COMPLETE")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("One or more regression checks failed.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.loop9_regression "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(regression(sys.argv[1]))


if __name__ == "__main__":
    main()
