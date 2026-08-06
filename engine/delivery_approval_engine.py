import json
import sys
from datetime import datetime, timezone

from engine.state_transition import transition_state
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLIENTS_DIR = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"


def now():
    return datetime.now(timezone.utc).isoformat()


def find_lead(lead_id):
    for path in (ROOT / "leads").glob("*.json"):
        try:
            lead = load_json(path)
        except Exception:
            continue

        if lead.get("lead_id") == lead_id:
            return path, lead

    raise FileNotFoundError(
        f"Lead not found: {lead_id}"
    )


def resolve_lead_loop_id(project):
    lead_id = project.get("lead_id", "").strip()

    if not lead_id:
        return None

    try:
        _, lead = find_lead(lead_id)
    except Exception:
        return None

    return lead.get("loop_id")


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")


SIMULATION_ONLY = True


def assert_simulation_only():
    """Delivery approval must remain simulation-only and fail closed."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Delivery approval engine must "
            "remain simulation-only."
        )


def approve_delivery(project_id):
    assert_simulation_only()

    delivery_path = CLIENTS_DIR / f"delivery-{project_id}.json"
    invoice_path = CLIENTS_DIR / f"invoice-{project_id}.json"

    if not delivery_path.exists():
        raise FileNotFoundError(f"Delivery not found: {delivery_path}")

    if not invoice_path.exists():
        raise FileNotFoundError(f"Invoice not found: {invoice_path}")

    delivery = load_json(delivery_path)
    invoice = load_json(invoice_path)

    project_path = CLIENTS_DIR / f"{project_id}.json"

    if not project_path.exists():
        raise FileNotFoundError(
            f"Project record not found: {project_path}"
        )

    project = load_json(project_path)

    # Fail-closed delivery approval loop scoping: a delivery may only be
    # approved when its project's lead belongs to the current loop. A
    # missing project lead_id, missing lead record, or missing lead loop_id
    # is treated as foreign, and a missing state file fails closed. The
    # guard runs before any delivery/invoice/state mutation.
    lead_loop_id = resolve_lead_loop_id(project)

    if not STATE_FILE.exists():
        raise RuntimeError(
            "CROSS-LOOP DELIVERY APPROVAL BLOCKED: delivery belongs to "
            f"loop {lead_loop_id} but the current state is missing. A "
            "delivery may only be approved in a loop with live state."
        )

    state = load_json(STATE_FILE)

    if lead_loop_id != state.get("loop_id"):
        raise RuntimeError(
            "CROSS-LOOP DELIVERY APPROVAL BLOCKED: delivery belongs to "
            f"loop {lead_loop_id} but current state is loop "
            f"{state.get('loop_id')}."
        )

    if delivery["status"] != "READY_FOR_HANIF_APPROVAL":
        raise ValueError(
            f"Delivery is not awaiting approval: {delivery['status']}"
        )

    delivery["status"] = "APPROVED_INTERNAL"
    delivery["approved_at"] = now()
    delivery["approved_by"] = "Hanif"
    delivery["client_delivery_authorized"] = False
    delivery["external_communication"] = False
    delivery["notes"] = (
        "TEST APPROVAL ONLY. Client delivery remains blocked."
    )

    invoice["status"] = "READY_FOR_HANIF_PAYMENT_WORKFLOW"
    invoice["notes"] = (
        "TEST ONLY. Invoice approved internally. "
        "No invoice sent and no real payment received."
    )

    state["status"] = "delivery_approved"
    transition_state(state, "payment_workflow")
    state["updated_at"] = now()

    save_json(delivery_path, delivery)
    save_json(invoice_path, invoice)
    save_json(STATE_FILE, state)

    print()
    print("🏢 3M SOFTWARE HOUSE — DELIVERY APPROVAL ENGINE")
    print()
    print("Project:")
    print(f"   {project_id}")
    print()
    print("Previous:")
    print("   READY_FOR_HANIF_APPROVAL")
    print()
    print("Decision:")
    print("   APPROVED (SIMULATION ONLY)")
    print()
    print("✅ INTERNAL DELIVERY APPROVAL RECORDED")
    print()
    print("🛑 SAFETY")
    print("Client delivery NOT performed.")
    print("Invoice NOT sent.")
    print("No external communication.")
    print("No real payment processed.")
    print("No money spent.")
    print()
    print("➡️ NEXT STAGE")
    print("PAYMENT WORKFLOW")
    print()
    print(f"Updated: {delivery_path.relative_to(ROOT)}")
    print(f"Updated: {invoice_path.relative_to(ROOT)}")
    print(f"Updated: {STATE_FILE.relative_to(ROOT)}")


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 engine/delivery_approval_engine.py "
            "<project-id>"
        )
        sys.exit(1)

    try:
        approve_delivery(sys.argv[1])
    except Exception as e:
        print(f"❌ ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
