#!/usr/bin/env python3

import json
import sys
from datetime import datetime, timezone

from engine.state_transition import transition_state
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
APPROVAL_DIR = ROOT / "approvals"
LEADS_DIR = ROOT / "leads"
STATE_FILE = ROOT / "state" / "loop-state.json"


ALLOWED_DECISIONS = {
    "APPROVED",
    "REJECTED",
    "EDIT_REQUESTED",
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


def find_lead(lead_id):
    matches = list(LEADS_DIR.glob(f"{lead_id}-*.json"))

    if not matches:
        raise FileNotFoundError(
            f"Lead record not found for: {lead_id}"
        )

    if len(matches) > 1:
        raise RuntimeError(
            f"Multiple lead records found for {lead_id}: {matches}"
        )

    path = matches[0]
    return path, load_json(path)


def update_lead_status(approval, decision):
    lead_id = approval.get("lead_id", "").strip()

    if not lead_id:
        return

    path, lead = find_lead(lead_id)

    if decision == "APPROVED":
        lead["status"] = "approved"

    elif decision == "REJECTED":
        lead["status"] = "lost"

    elif decision == "EDIT_REQUESTED":
        lead["status"] = "proposal_edit_requested"

    lead["updated_at"] = utc_now()

    save_json(path, lead)


def update_proposal_status(approval, status):
    proposal_file = approval.get("proposal_file", "").strip()

    if not proposal_file:
        return

    proposal_path = ROOT / proposal_file

    if not proposal_path.exists():
        raise FileNotFoundError(
            f"Proposal file not found: {proposal_path}"
        )

    content = proposal_path.read_text(encoding="utf-8")

    lines = content.splitlines()

    found = False

    for i, line in enumerate(lines):
        if line.startswith("Status: "):
            lines[i] = f"Status: {status}"
            found = True
            break

    if not found:
        raise ValueError(
            f"Proposal status field not found: {proposal_path}"
        )

    proposal_path.write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8",
    )


def update_state(status):
    if not STATE_FILE.exists():
        return

    state = load_json(STATE_FILE)

    if status == "APPROVED":
        state["status"] = "approved"
        transition_state(state, "project_workflow")

        state["proposals_pending_approval"] = max(
            0,
            state.get("proposals_pending_approval", 0) - 1,
        )

    elif status == "REJECTED":
        state["status"] = "rejected"
        transition_state(state, "research")

        state["proposals_pending_approval"] = max(
            0,
            state.get("proposals_pending_approval", 0) - 1,
        )

    elif status == "EDIT_REQUESTED":
        state["status"] = "waiting_for_hanif"
        transition_state(state, "proposal_edit")

    state["updated_at"] = utc_now()

    save_json(STATE_FILE, state)


def approve(approval_id, decision, notes=""):
    decision = decision.upper()

    if decision not in ALLOWED_DECISIONS:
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

    # Validate related records before changing approval state.
    lead_id = approval.get("lead_id", "").strip()

    if lead_id:
        find_lead(lead_id)

    proposal_file = approval.get("proposal_file", "").strip()

    if proposal_file:
        proposal_path = ROOT / proposal_file

        if not proposal_path.exists():
            raise FileNotFoundError(
                f"Proposal file not found: {proposal_path}"
            )

    # All validation passed. Now perform the state transition.
    approval["status"] = decision
    approval["reviewed_at"] = utc_now()
    approval["reviewer"] = "Hanif"
    approval["decision_notes"] = notes

    save_json(path, approval)

    update_proposal_status(approval, decision)
    update_lead_status(approval, decision)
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
    print("Updated records:")
    print(f"  - {path.relative_to(ROOT)}")

    if proposal_file:
        print(f"  - {Path(proposal_file)}")

    if lead_id:
        lead_path, _ = find_lead(lead_id)
        print(f"  - {lead_path.relative_to(ROOT)}")

    print(f"  - {STATE_FILE.relative_to(ROOT)}")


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
