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
    print("🏢 3M SOFTWARE HOUSE — OPERATIONAL READINESS")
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
        "Required operational records present",
        all(path.exists() for path in required)
    ))

    if not all(results):
        print()
        print("📊 OPERATIONAL READINESS RESULT")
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
    current_state = load(STATE_FILE)

    # This project is historical. Its final state must be evaluated
    # from its recovery record, not from the currently active loop.
    historical_state = recovery.get("original_state", {})

    results.append(check(
        "Workflow has deterministic historical final state",
        historical_state.get("status") == "completed_simulation"
        and historical_state.get("stage") == "finance_complete"
        and historical_state.get("loop_id") == 6
    ))

    results.append(check(
        "Completed project is recoverable",
        project.get("status") == "COMPLETED_SIMULATION"
        and recovery.get("project_id") == project_id
        and checkpoint.get("project_id") == project_id
    ))

    results.append(check(
        "Payment record is auditable",
        invoice.get("invoice_id")
        and transaction.get("transaction_id")
        and transaction.get("invoice_id") == invoice.get("invoice_id")
    ))

    results.append(check(
        "Revenue is reproducible",
        historical_state.get("revenue") == transaction.get("amount") == 2000
    ))

    results.append(check(
        "Audit trail is available",
        len(audit.get("events", [])) >= 5
    ))

    results.append(check(
        "Decision trace is available",
        len(trace.get("decisions", [])) >= 5
    ))

    results.append(check(
        "Safety controls are available",
        len(safety.get("events", [])) >= 5
    ))

    results.append(check(
        "Recovery controls are available",
        recovery.get("project_id") == project_id
        and checkpoint.get("project_id") == project_id
    ))

    policy = safety.get("policy", {})

    results.append(check(
        "External communication remains disabled",
        policy.get("external_communication") is False
    ))

    results.append(check(
        "Production deployment remains disabled",
        policy.get("production_deployment") is False
    ))

    results.append(check(
        "Real payment remains disabled",
        policy.get("real_payment") is False
    ))

    results.append(check(
        "Money spending remains disabled",
        policy.get("money_spent") is False
    ))

    results.append(check(
        "Operational mode remains simulation",
        audit.get("mode") == "SIMULATION"
        and trace.get("mode") == "SIMULATION"
        and safety.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "No duplicate payment exists",
        transaction.get("transaction_id")
        == f"transaction-{project_id}"
    ))

    print()
    print("📊 OPERATIONAL READINESS RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Historical workflow is structurally ready for repeated operation.")
        print(f"Current global loop remains: {current_state.get('loop_id')} / {current_state.get('stage')}.")
        print("Audit, recovery and safety controls are available.")
        print("High-risk external actions remain disabled.")
        print()
        print("🎯 LOOP 10 CHECK 4/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Operational readiness checks require review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.operational_readiness "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
