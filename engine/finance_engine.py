import json
import sys
from datetime import datetime, timezone

from engine.state_transition import transition_state
from pathlib import Path

from engine.approval_gate import enforce
from engine.safety_policy import Action

ROOT = Path(__file__).resolve().parents[1]
CLIENTS_DIR = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"


def now():
    return datetime.now(timezone.utc).isoformat()


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")


def enforce_real_payment_block():
    """
    Real payment execution is always protected by the central safety gate.

    The current finance engine only supports simulation. Any future
    implementation of real payment processing must explicitly pass
    through this gate.
    """
    enforce(Action.REAL_PAYMENT)


SIMULATION_ONLY = True


def assert_simulation_only():
    """
    Finance engine is currently simulation-only.

    This prevents future changes from silently turning the
    internal payment workflow into real payment processing.
    """
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Finance engine must remain simulation-only."
        )


def process_payment(project_id):
    assert_simulation_only()

    invoice_path = CLIENTS_DIR / f"invoice-{project_id}.json"
    project_path = CLIENTS_DIR / f"{project_id}.json"
    transaction_path = CLIENTS_DIR / f"transaction-{project_id}.json"

    if not invoice_path.exists():
        raise FileNotFoundError(f"Invoice not found: {invoice_path}")

    if not project_path.exists():
        raise FileNotFoundError(f"Project not found: {project_path}")

    invoice = load_json(invoice_path)
    project = load_json(project_path)
    state = load_json(STATE_FILE)

    if invoice["status"] != "READY_FOR_HANIF_PAYMENT_WORKFLOW":
        raise ValueError(
            f"Invoice is not ready for payment workflow: "
            f"{invoice['status']}"
        )

    timestamp = now()

    amount = invoice["amount"]
    currency = invoice["currency"]

    transaction = {
        "transaction_id": f"transaction-{project_id}",
        "project_id": project_id,
        "client_id": invoice["client_id"],
        "invoice_id": invoice["invoice_id"],
        "type": "payment",
        "status": "SIMULATED_RECEIVED",
        "amount": amount,
        "currency": currency,
        "payment_method": "simulation",
        "transaction_reference": f"TEST-PAYMENT-{project_id}",
        "received_at": timestamp,
        "notes": (
            "SIMULATION ONLY. No real payment was processed. "
            "No bank, wallet, or payment provider was contacted."
        ),
    }

    invoice["status"] = "PAID_SIMULATION"
    invoice["paid_at"] = timestamp
    invoice["payment_method"] = "simulation"
    invoice["transaction_reference"] = transaction[
        "transaction_reference"
    ]
    invoice["notes"] = (
        "SIMULATION ONLY. Payment marked received internally. "
        "No real payment was processed."
    )

    project["status"] = "COMPLETED_SIMULATION"
    project["payment_status"] = "paid_simulation"
    project["amount_received"] = amount
    project["payment_method"] = "simulation"
    project["transaction_reference"] = transaction[
        "transaction_reference"
    ]
    project["completed_at"] = timestamp
    project["notes"] = (
        "SIMULATION ONLY. Project completion recorded after "
        "simulated payment."
    )

    previous_revenue = state.get("revenue", 0)
    state["revenue"] = previous_revenue + amount
    state["active_projects"] = max(
        0, state.get("active_projects", 0) - 1
    )
    state["completed_projects"] = (
        state.get("completed_projects", 0) + 1
    )
    state["status"] = "completed_simulation"
    transition_state(state, "finance_complete")
    state["updated_at"] = timestamp

    save_json(invoice_path, invoice)
    save_json(project_path, project)
    save_json(transaction_path, transaction)
    save_json(STATE_FILE, state)

    print()
    print("🏢 3M SOFTWARE HOUSE — FINANCE ENGINE")
    print()
    print("Project:")
    print(f"   {project_id}")
    print()
    print("Invoice:")
    print(f"   {invoice['invoice_id']}")
    print()
    print("💰 PAYMENT")
    print(f"   ${amount:,.2f} {currency}")
    print("   RECEIVED (SIMULATION ONLY)")
    print()
    print("🧾 TRANSACTION")
    print(f"   {transaction['transaction_id']}")
    print("   SIMULATED_RECEIVED")
    print()
    print("💻 PROJECT")
    print("   COMPLETED (SIMULATION ONLY)")
    print()
    print("📊 REVENUE")
    print(f"   ${state['revenue']:,.2f} {currency}")
    print()
    print("🛑 SAFETY")
    print("No real payment processed.")
    print("No bank account contacted.")
    print("No payment provider contacted.")
    print("No client contacted.")
    print("No money actually received.")
    print()
    print("➡️ WORKFLOW")
    print("FINANCE COMPLETE")
    print()
    print("Created/updated files:")
    print(f"  - {transaction_path.relative_to(ROOT)}")
    print(f"  - {invoice_path.relative_to(ROOT)}")
    print(f"  - {project_path.relative_to(ROOT)}")
    print(f"  - {STATE_FILE.relative_to(ROOT)}")


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 engine/finance_engine.py "
            "<project-id>"
        )
        sys.exit(1)

    try:
        process_payment(sys.argv[1])
    except Exception as e:
        print(f"❌ ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
