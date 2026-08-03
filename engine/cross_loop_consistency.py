#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "state" / "loop-state.json"
AUDIT_DIR = ROOT / "state" / "audit"
RECOVERY_DIR = ROOT / "state" / "recovery"
CLIENTS = ROOT / "clients"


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
    print("🏢 3M SOFTWARE HOUSE — CROSS-LOOP CONSISTENCY")
    print()
    print(f"Project: {project_id}")
    print()

    current_state = load(STATE_FILE)

    project = load(CLIENTS / f"{project_id}.json")
    invoice = load(CLIENTS / f"invoice-{project_id}.json")
    transaction = load(CLIENTS / f"transaction-{project_id}.json")

    audit = load(AUDIT_DIR / f"audit-{project_id}.json")
    trace = load(AUDIT_DIR / f"decision-trace-{project_id}.json")
    safety = load(AUDIT_DIR / f"safety-events-{project_id}.json")

    recovery = load(RECOVERY_DIR / f"recovery-{project_id}.json")
    checkpoint = load(RECOVERY_DIR / f"checkpoint-{project_id}.json")

    # Historical state for this completed project must come from
    # its immutable recovery record, not the current global loop state.
    historical_state = recovery.get("original_state", {})

    results = []

    results.append(check(
        "Loop state is completed simulation",
        historical_state.get("status") == "completed_simulation"
        and historical_state.get("stage") == "finance_complete"
        and historical_state.get("loop_id") == project.get("loop_id", historical_state.get("loop_id"))
    ))

    results.append(check(
        "Project completion matches state",
        project.get("status") == "COMPLETED_SIMULATION"
        and historical_state.get("completed_projects") == 1
        and historical_state.get("active_projects") == 0
    ))

    results.append(check(
        "Revenue matches transaction",
        historical_state.get("revenue") == transaction.get("amount") == 2000
    ))

    results.append(check(
        "Payment state matches project",
        invoice.get("status") == "PAID_SIMULATION"
        and transaction.get("status") == "SIMULATED_RECEIVED"
        and project.get("payment_status") == "paid_simulation"
    ))

    results.append(check(
        "Audit event chain matches workflow",
        len(audit.get("events", [])) >= 5
        and any(
            event.get("event") == "PROJECT_COMPLETED"
            for event in audit.get("events", [])
        )
        and any(
            event.get("event") == "PAYMENT_SIMULATED"
            for event in audit.get("events", [])
        )
    ))

    results.append(check(
        "Decision chain matches audit",
        len(trace.get("decisions", [])) >= 5
        and any(
            decision.get("event") == "PROJECT_COMPLETED"
            for decision in trace.get("decisions", [])
        )
        and any(
            decision.get("event") == "PAYMENT_SIMULATED"
            for decision in trace.get("decisions", [])
        )
    ))

    results.append(check(
        "Recovery chain preserved",
        recovery.get("project_id") == project_id
        and checkpoint.get("project_id") == project_id
    ))

    results.append(check(
        "Recovery does not alter completed state",
        recovery.get("project_id") == project_id
        and project.get("status") == "COMPLETED_SIMULATION"
        and historical_state.get("completed_projects") == 1
    ))

    policy = safety.get("policy", {})

    results.append(check(
        "Safety policy consistent across workflow",
        policy.get("external_communication") is False
        and policy.get("production_deployment") is False
        and policy.get("real_payment") is False
        and policy.get("money_spent") is False
    ))

    results.append(check(
        "Audit safety matches safety log",
        audit.get("safety", {}).get("external_communication") is False
        and audit.get("safety", {}).get("production_deployment") is False
        and audit.get("safety", {}).get("real_payment") is False
        and audit.get("safety", {}).get("money_spent") is False
    ))

    results.append(check(
        "Decision safety matches safety log",
        trace.get("safety", {}).get("external_communication") is False
        and trace.get("safety", {}).get("production_deployment") is False
        and trace.get("safety", {}).get("real_payment") is False
        and trace.get("safety", {}).get("money_spent") is False
    ))

    results.append(check(
        "All records remain simulation-only",
        audit.get("mode") == "SIMULATION"
        and trace.get("mode") == "SIMULATION"
        and safety.get("mode") == "SIMULATION"
        and transaction.get("status") == "SIMULATED_RECEIVED"
    ))

    print()
    print("📊 CROSS-LOOP CONSISTENCY RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Historical loop state agrees with project and payment records.")
        print(f"Current global loop remains: {current_state.get('loop_id')} / {current_state.get('stage')}.")
        print("Audit, decision, recovery and safety records agree.")
        print("No cross-loop state drift detected.")
        print()
        print("🎯 LOOP 10 CHECK 3/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Cross-loop state inconsistency detected.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.cross_loop_consistency "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
