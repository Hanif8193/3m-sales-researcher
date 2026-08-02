import json
from pathlib import Path
from datetime import datetime, timezone


ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "state" / "loop-state.json"
LEADS_INDEX = ROOT / "leads" / "index.json"


STAGES = [
    "research",
    "qualification",
    "proposal",
    "approval",
    "project_workflow",
    "development",
    "qa",
    "deployment_preparation",
    "deployment_approval",
    "delivery_preparation",
    "delivery_approval",
    "payment_workflow",
    "finance_complete",
]


def load_json(path):
    return json.loads(path.read_text())


def save_json(path, data):
    path.write_text(
        json.dumps(data, indent=2) + "\n"
    )


def now():
    return datetime.now(timezone.utc).isoformat()


def get_state():
    return load_json(STATE_FILE)


def get_next_action(state):
    stage = state.get("stage")
    status = state.get("status")

    if stage == "approval":
        return {
            "stage": stage,
            "status": status,
            "action": "WAIT_FOR_HANIF_APPROVAL",
            "allowed": [
                "read proposal",
                "review lead",
                "review approval request",
            ],
            "blocked": [
                "send proposal",
                "contact client",
                "create external account",
                "spend money",
            ],
        }

    if stage == "deployment_approval":
        return {
            "stage": stage,
            "status": status,
            "action": "WAIT_FOR_HANIF_DEPLOYMENT_APPROVAL",
            "allowed": [
                "review deployment package",
                "inspect QA results",
                "inspect deployment configuration",
            ],
            "blocked": [
                "production deployment",
                "client delivery",
                "external communication",
            ],
        }

    if stage == "delivery_approval":
        return {
            "stage": stage,
            "status": status,
            "action": "WAIT_FOR_HANIF_DELIVERY_APPROVAL",
            "allowed": [
                "review delivery package",
                "review invoice",
            ],
            "blocked": [
                "send delivery",
                "send invoice",
                "contact client",
            ],
        }

    if stage == "payment_workflow":
        return {
            "stage": stage,
            "status": status,
            "action": "SIMULATION_PAYMENT_ONLY",
            "allowed": [
                "record simulated payment",
                "update internal finance records",
            ],
            "blocked": [
                "charge real client",
                "access bank account",
                "access wallet",
                "use payment provider",
            ],
        }

    if stage == "finance_complete":
        return {
            "stage": stage,
            "status": status,
            "action": "LOOP_COMPLETE",
            "allowed": [
                "generate report",
                "start next research loop",
            ],
            "blocked": [],
        }

    return {
        "stage": stage,
        "status": status,
        "action": "CONTINUE_INTERNAL_WORKFLOW",
        "allowed": [
            "internal processing",
            "state updates",
            "test execution",
        ],
        "blocked": [
            "external communication",
            "real payment",
            "production deployment",
            "account creation",
        ],
    }


def main():
    state = get_state()
    decision = get_next_action(state)

    print()
    print("🏢 3M SOFTWARE HOUSE — STATE MACHINE")
    print()
    print(f"Loop:       {state.get('loop_id')}")
    print(f"Status:     {state.get('status')}")
    print(f"Stage:      {state.get('stage')}")
    print()
    print("➡️ NEXT ACTION")
    print(f"   {decision['action']}")
    print()
    print("✅ ALLOWED")

    for item in decision["allowed"]:
        print(f"   • {item}")

    print()
    print("🛑 BLOCKED")

    for item in decision["blocked"]:
        print(f"   • {item}")

    print()

    if decision["action"].startswith("WAIT_FOR_HANIF"):
        print("⏸️ WORKFLOW PAUSED")
        print("Explicit Hanif approval is required.")

    elif decision["action"] == "LOOP_COMPLETE":
        print("✅ LOOP COMPLETE")
        print("Ready to begin the next research loop.")

    else:
        print("🤖 INTERNAL WORKFLOW MAY CONTINUE")

    print()
    print("Safety policy:")
    print("External communication: BLOCKED")
    print("Real payments: BLOCKED")
    print("Production deployment: BLOCKED")
    print("Account creation: BLOCKED")
    print()


if __name__ == "__main__":
    main()
