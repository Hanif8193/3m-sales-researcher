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


def derive_cumulative_counters(clients_dir):
    """
    Model C artifact-derived cumulative counters (I1-I3).

    Documented definition — used identically by every validator and by
    state_continuity_regression.py:

        revenue            = sum of amount_received over project records
                             whose status == "COMPLETED_SIMULATION"
        completed_projects = count of those records
        active_projects    = count of project records whose status is
                             NOT "COMPLETED_SIMULATION" (in-flight)

    Only production project records (clients/project-lead-*.json,
    created by project_engine from an approved lead) are counted.
    Legacy test records such as project-001.json (created by
    project_workflow_test.py) are excluded by the ratified Model C
    definition. Every counted record is therefore either completed or
    active: completed_projects + active_projects == total production
    project records.
    """
    revenue = 0
    completed = 0
    active = 0

    for path in sorted(clients_dir.glob("project-lead-*.json")):

        try:
            record = load(path)
        except (OSError, json.JSONDecodeError):
            continue

        if record.get("status") == "COMPLETED_SIMULATION":
            completed += 1
            revenue += int(record.get("amount_received") or 0)
        else:
            active += 1

    return revenue, completed, active


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — ARTIFACT INTEGRITY")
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
        "All required files exist",
        all(path.exists() for path in required)
    ))

    if not all(results):
        print()
        print("📊 ARTIFACT INTEGRITY RESULT")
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
        "Project ID consistent",
        project.get("project_id") == project_id
    ))

    results.append(check(
        "Invoice project linkage",
        invoice.get("project_id") == project_id
    ))

    results.append(check(
        "Transaction project linkage",
        transaction.get("project_id") == project_id
    ))

    results.append(check(
        "Invoice ID linkage",
        transaction.get("invoice_id") == invoice.get("invoice_id")
    ))

    results.append(check(
        "Client ID consistent",
        project.get("client_id")
        == invoice.get("client_id")
        == transaction.get("client_id")
    ))

    results.append(check(
        "Amount consistent",
        project.get("amount_received") == invoice.get("amount")
        == transaction.get("amount")
    ))

    results.append(check(
        "Currency consistent",
        project.get("currency")
        == invoice.get("currency")
        == transaction.get("currency")
    ))

    results.append(check(
        "Audit project linkage",
        audit.get("project_id") == project_id
    ))

    results.append(check(
        "Decision trace linkage",
        trace.get("project_id") == project_id
    ))

    results.append(check(
        "Safety log linkage",
        safety.get("project_id") == project_id
    ))

    results.append(check(
        "Recovery project linkage",
        recovery.get("project_id") == project_id
    ))

    results.append(check(
        "Checkpoint project linkage",
        checkpoint.get("project_id") == project_id
    ))

    derived_revenue, derived_completed, derived_active = \
        derive_cumulative_counters(CLIENTS)

    results.append(check(
        "State revenue matches derived payments",
        state.get("revenue") == derived_revenue,
        f"state={state.get('revenue')} derived={derived_revenue}",
    ))

    results.append(check(
        "State completed count matches derived",
        state.get("completed_projects") == derived_completed,
    ))

    results.append(check(
        "State active count matches derived",
        state.get("active_projects") == derived_active,
    ))

    results.append(check(
        "Transaction ID unique",
        transaction.get("transaction_id")
        == f"transaction-{project_id}"
    ))

    results.append(check(
        "Simulation markers consistent",
        invoice.get("status") == "PAID_SIMULATION"
        and transaction.get("status") == "SIMULATED_RECEIVED"
        and project.get("status") == "COMPLETED_SIMULATION"
        and audit.get("mode") == "SIMULATION"
        and trace.get("mode") == "SIMULATION"
        and safety.get("mode") == "SIMULATION"
    ))

    print()
    print("📊 ARTIFACT INTEGRITY RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("All workflow artifacts are correctly linked.")
        print("Project, payment, audit, recovery and state records agree.")
        print("No inconsistent identifiers or payment values detected.")
        print()
        print("🎯 LOOP 10 CHECK 2/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("One or more artifact integrity checks failed.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.artifact_integrity "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
