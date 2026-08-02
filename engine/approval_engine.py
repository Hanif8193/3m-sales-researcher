#!/usr/bin/env python3

import json
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
APPROVAL_DIR = ROOT / "approvals"
STATE_FILE = ROOT / "state" / "loop-state.json"


ALLOWED_STATES = {
    "PENDING_APPROVAL",
    "APPROVED",
    "REJECTED",
    "EDIT_REQUESTED",
    "SENT",
}


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def find_approval(approval_id):
    path = APPROVAL_DIR / f"{approval_id}.json"

    if not path.exists():
        raise FileNotFoundError(
            f"Approval record not found: {path}"
        )

    return path, load_json(path)


def update_state(status):
    if not STATE_FILE.exists():
        return

    state = load_json(STATE_FILE)

    if status == "APPROVED":
        state["status"] = "approved"
        state["stage"] = "project_workflow"
        state["proposals_pending_approval"] = max(
            0, state.get("proposals_pending_approval", 0) - 1
        )

    elif status == "REJECTED":
        state["status"] = "rejected"
        state["stage"] = "research"

        state["proposals_pending_approval"] = max(
            0, state.get("proposals_pending_approval", 0) - 1
        )

    elif status == "EDIT_REQUESTED":
        state["status"] = "waiting_for_hanif"
        state["stage"] = "proposal_edit"

    state["updated_at"] = utc_now()
    save_json(STATE_FILE, state)


def approve(approval_id, decision, notes=""):
    decision = decision.upper()

    if decision not in {
        "APPROVED",
        "REJECTED",
        "EDIT_REQUESTED",
    }:
        raise ValueError(
            "Decision must be APPROVED, REJECTED, "
            "or EDIT_REQUESTED."
        )

    path, approval = find_approval(approval_id)

    current = approval.get("status")

    if current != "PENDING_APPROVAL":
        raise RuntimeError(
            f"Approval cannot be changed. "
            f"Current status: {current}"
        )

    approval["status"] = decision
    approval["reviewed_at"] = utc_now()
    approval["reviewer"] = "Hanif"
    approval["decision_notes"] = notes

    save_json(path, approval)
    update_state(decision)

    print()
    print("🏢 3M SOFTWARE HOUSE — APPROVAL ENGINE")
    print()
    print(f"Approval ID: {approval_id}")
    print(f"Lead ID:     {approval.get('lead_id', '')}")
    print(f"Client:      {approval.get('client', '')}")
    print()
    print(f"Previous:    {current}")
    print(f"Decision:    {decision}")
    print()

    if decision == "APPROVED":
        print("✅ INTERNAL APPROVAL RECORDED")
        print()
        print("🛑 SAFETY")
        print("No proposal was sent.")
        print("No client was contacted.")
        print("No account was created.")
        print("No money was spent.")
        print()
        print("➡️ Next stage: PROJECT WORKFLOW")

    elif decision == "REJECTED":
        print("❌ PROPOSAL REJECTED")
        print("External communication remains blocked.")

    else:
        print("✏️ EDIT REQUESTED")
        print("Proposal must be revised before approval.")

    print()
    print(f"Updated: {path.relative_to(ROOT)}")
    print(f"Updated: {STATE_FILE.relative_to(ROOT)}")


def main():
    if len(sys.argv) < 3:
        print(
            "Usage:\n"
            "  python3 engine/approval_engine.py "
            "<approval-id> <decision> [notes]"
        )
        print()
        print("Decisions:")
        print("  APPROVED")
        print("  REJECTED")
        print("  EDIT_REQUESTED")
        sys.exit(1)

    approval_id = sys.argv[1]
    decision = sys.argv[2]
    notes = " ".join(sys.argv[3:]) if len(sys.argv) > 3 else ""

    try:
        approve(approval_id, decision, notes)
    except Exception as e:
        print(f"❌ ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
