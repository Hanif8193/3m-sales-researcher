#!/usr/bin/env python3

import json
import sys
from datetime import datetime, timezone

from engine.state_transition import transition_state
from pathlib import Path

from engine.safety_policy import enforce
from engine.safety_policy import Action

ROOT = Path(__file__).resolve().parent.parent
DEPLOYMENTS = ROOT / "deployments"
CLIENTS = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def now():
    return datetime.now(timezone.utc).isoformat()


def enforce_delivery_block():
    """
    Client delivery is protected by the central safety gate.

    The current delivery engine only prepares an internal test package.
    Any future external delivery must explicitly pass through this gate.
    """
    enforce(Action.SEND_DELIVERY)


def enforce_production_deployment_block():
    """
    Production deployment remains protected by the central safety gate.
    """
    enforce(Action.DEPLOY_PRODUCTION)


def enforce_client_contact_block():
    """
    Client communication remains protected by the central safety gate.
    """
    enforce(Action.CONTACT_CLIENT)


SIMULATION_ONLY = True


def assert_simulation_only():
    """
    Delivery engine must remain internal/test-only.

    Fail closed if the flag is ever flipped off: no client delivery,
    no invoice dispatch, and no external communication may ever occur.
    """
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Delivery engine must remain "
            "simulation-only."
        )


def deliver(project_id):
    assert_simulation_only()

    deployment_path = DEPLOYMENTS / f"deployment-{project_id}.json"

    if not deployment_path.exists():
        raise FileNotFoundError(
            f"Deployment record not found: {deployment_path}"
        )

    deployment = load(deployment_path)

    if deployment["status"] != "APPROVED_FOR_DEPLOYMENT":
        raise ValueError(
            f"Deployment is not approved. "
            f"Current status: {deployment['status']}"
        )

    if deployment["checks"]["production_deployment_authorized"]:
        raise ValueError(
            "Production deployment authorization unexpectedly enabled."
        )

    delivery_path = CLIENTS / f"delivery-{project_id}.json"

    if delivery_path.exists():
        print(
            f"⏭️ Skipped: delivery {delivery_path.name} already exists."
        )
        print("   Existing delivery/invoice preserved (never reset")
        print("   to PENDING on replay).")
        return

    timestamp = now()

    project_path = CLIENTS / f"{project_id}.json"
    project = load(project_path)

    invoice = {
        "invoice_id": f"invoice-{project_id}",
        "project_id": project_id,
        "client_id": project.get("client_id", ""),
        "status": "PENDING",
        "amount": 2000,
        "currency": "USD",
        "description": "TEST ONLY — simulated project invoice.",
        "issued_at": timestamp,
        "due_date": "",
        "paid_at": "",
        "payment_method": "",
        "transaction_reference": "",
        "notes": (
            "INTERNAL TEST ONLY. No real invoice was sent "
            "and no real payment was received."
        ),
    }

    invoice_path = CLIENTS / f"invoice-{project_id}.json"
    save(invoice_path, invoice)

    delivery = {
        "delivery_id": f"delivery-{project_id}",
        "project_id": project_id,
        "status": "READY_FOR_HANIF_APPROVAL",
        "environment": "test",
        "created_at": timestamp,
        "deployment_id": deployment["deployment_id"],
        "deployment_url": "",
        "invoice_id": invoice["invoice_id"],
        "client_delivery_authorized": False,
        "external_communication": False,
        "notes": (
            "TEST ONLY. Delivery package prepared. "
            "Client delivery remains blocked."
        ),
    }

    delivery_path = CLIENTS / f"delivery-{project_id}.json"
    save(delivery_path, delivery)

    project["status"] = "DELIVERY_READY"
    project["delivery_id"] = delivery["delivery_id"]
    project["invoice_id"] = invoice["invoice_id"]
    project["updated_at"] = timestamp
    save(project_path, project)

    state = load(STATE_FILE)
    state["status"] = "waiting_for_hanif"
    transition_state(state, "delivery_approval")
    state["updated_at"] = timestamp
    save(STATE_FILE, state)

    print()
    print("🏢 3M SOFTWARE HOUSE — DELIVERY ENGINE")
    print()
    print("Project:")
    print(f"   {project_id}")
    print()
    print("📦 DELIVERY")
    print("   Delivery package prepared")
    print("   Status: READY_FOR_HANIF_APPROVAL")
    print()
    print("🧾 INVOICE")
    print("   Invoice created")
    print("   Status: PENDING")
    print("   Amount: $2,000 USD")
    print()
    print("💰 PAYMENT")
    print("   No real payment received")
    print("   Revenue remains $0")
    print()
    print("🛑 SAFETY")
    print("No client contacted.")
    print("No delivery sent.")
    print("No invoice sent.")
    print("No real payment processed.")
    print("No production deployment.")
    print()
    print("➡️ NEXT STAGE")
    print("HANIF DELIVERY APPROVAL")
    print()
    print("Created files:")
    print(f"  - {delivery_path.relative_to(ROOT)}")
    print(f"  - {invoice_path.relative_to(ROOT)}")
    print(f"  - {project_path.relative_to(ROOT)}")
    print(f"  - {STATE_FILE.relative_to(ROOT)}")
    print()


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 engine/delivery_engine.py "
            "<project-id>"
        )
        sys.exit(1)

    try:
        deliver(sys.argv[1])
    except Exception as e:
        print(f"❌ ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
