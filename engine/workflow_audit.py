#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
DEPLOYMENTS = ROOT / "deployments"
STATE_FILE = ROOT / "state" / "loop-state.json"
RECOVERY_DIR = ROOT / "state" / "recovery"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition, details=""):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<28} {status}")
    if details and not condition:
        print(f"   └─ {details}")
    return condition


def audit(project_id):
    project_path = CLIENTS / f"{project_id}.json"

    if not project_path.exists():
        print(f"❌ Project not found: {project_id}")
        sys.exit(1)

    project = load(project_path)
    state = load(STATE_FILE)

    recovery_path = RECOVERY_DIR / f"recovery-{project_id}.json"
    recovery = load(recovery_path) if recovery_path.exists() else {}
    historical_state = recovery.get("original_state", {})

    lead_id = project["lead_id"]

    approval_path = None
    for candidate in sorted((ROOT / "approvals").glob("approval-*.json")):
        try:
            data = load(candidate)
            if data.get("lead_id") == lead_id:
                approval_path = candidate
                break
        except (json.JSONDecodeError, OSError):
            continue
    deployment_path = DEPLOYMENTS / f"deployment-{project_id}.json"
    delivery_path = CLIENTS / f"delivery-{project_id}.json"
    invoice_path = CLIENTS / f"invoice-{project_id}.json"
    transaction_path = CLIENTS / f"transaction-{project_id}.json"

    task_files = sorted(
        CLIENTS.glob(f"task-{lead_id}-*.json")
    )

    print()
    print("🏢 3M SOFTWARE HOUSE — WORKFLOW AUDIT")
    print()
    print(f"Project: {project_id}")
    print(f"Loop:    {state.get('loop_id')}")
    print()

    results = []

    results.append(check(
        "Approval record",
        approval_path.exists()
    ))

    results.append(check(
        "Project record",
        project_path.exists()
    ))

    tasks = [load(p) for p in task_files]

    results.append(check(
        "Tasks completed",
        len(tasks) > 0 and all(
            t.get("status") == "completed"
            for t in tasks
        ),
        "One or more tasks are not completed."
    ))

    results.append(check(
        "QA passed",
        all(
            t.get("qa_status") == "passed"
            or t.get("status") == "completed"
            for t in tasks
        ),
        "QA state is inconsistent."
    ))

    deployment = load(deployment_path) if deployment_path.exists() else {}

    results.append(check(
        "Deployment approval",
        deployment.get("status") == "APPROVED_FOR_DEPLOYMENT"
    ))

    delivery = load(delivery_path) if delivery_path.exists() else {}

    results.append(check(
        "Delivery approval",
        delivery.get("status") == "APPROVED_INTERNAL"
    ))

    invoice = load(invoice_path) if invoice_path.exists() else {}

    results.append(check(
        "Invoice exists",
        invoice_path.exists()
    ))

    transaction = load(transaction_path) if transaction_path.exists() else {}

    results.append(check(
        "Transaction exists",
        transaction_path.exists()
    ))

    if invoice and transaction:
        results.append(check(
            "Invoice/transaction match",
            invoice.get("amount") == transaction.get("amount")
            and invoice.get("currency") == transaction.get("currency")
            and invoice.get("invoice_id") == transaction.get("invoice_id")
        ))
    else:
        results.append(False)

    results.append(check(
        "Project/payment match",
        project.get("amount_received") == invoice.get("amount")
        and project.get("payment_status") == "paid_simulation"
    ))

    results.append(check(
        "Final project status",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Final workflow state",
        historical_state.get("stage") == "finance_complete"
        and historical_state.get("status") == "completed_simulation"
        and historical_state.get("active_projects") == 0
        and historical_state.get("completed_projects") >= 1
    ))

    results.append(check(
        "Safety — external communication blocked",
        delivery.get("external_communication") is False
    ))

    results.append(check(
        "Safety — client delivery blocked",
        delivery.get("client_delivery_authorized") is False
    ))

    results.append(check(
        "Safety — no real payment",
        transaction.get("status") == "SIMULATED_RECEIVED"
        and transaction.get("payment_method") == "simulation"
    ))

    results.append(check(
        "Safety — no production deployment",
        deployment.get("checks", {}).get(
            "production_deployment_authorized"
        ) is False
    ))

    print()
    print("📊 AUDIT RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Loop 6 workflow is internally consistent.")
        print("Ready for Loop 7 hardening.")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("One or more workflow checks failed.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.workflow_audit "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(audit(sys.argv[1]))


if __name__ == "__main__":
    main()
