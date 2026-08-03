#!/usr/bin/env python3

import json

from engine.state_transition import transition_state
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


ROOT = Path(__file__).resolve().parent.parent

LEADS_DIR = ROOT / "leads"
PROPOSALS_DIR = ROOT / "proposals"
APPROVALS_DIR = ROOT / "approvals"
CLIENTS_DIR = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"


def now():
    return datetime.now(timezone.utc).isoformat()


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def slugify(value):
    return (
        value.lower()
        .replace(" ", "-")
        .replace("/", "-")
        .replace("_", "-")
    )


def load_leads():
    leads = []

    for path in sorted(LEADS_DIR.glob("lead-*.json")):
        try:
            data = load_json(path)

            if isinstance(data, dict) and "lead_id" in data:
                leads.append((path, data))

        except Exception as exc:
            print(f"⚠️ Could not read {path}: {exc}")

    return leads


def create_proposal(lead):
    client_slug = slugify(lead["client"])

    proposal_path = (
        PROPOSALS_DIR
        / f"proposal-{client_slug}-{lead['lead_id']}.md"
    )

    budget = lead.get("budget", "Not publicly stated")

    content = f"""# Proposal Draft

Status: PENDING_APPROVAL

## Client

{lead["client"]}

## Project

{lead["project"]}

## Understanding

Based on the available project information, the client needs:

{lead["problem"]}

## Proposed Approach

{lead.get("proposal_angle", "Develop a solution based on the documented requirements.")}

## Relevant Capabilities

{", ".join(lead.get("skills_required", []))}

## Expected Deliverables

- Working implementation
- Required API/backend integration
- Frontend functionality where applicable
- Testing and validation
- Documentation
- Deployment preparation if required

## Suggested Timeline

To be confirmed after requirements and scope are reviewed.

## Budget

Client budget:

{budget}

No budget should be assumed beyond publicly available information.

## Call to Action

This is a draft for Hanif's review only.

HANIF APPROVAL REQUIRED
"""

    proposal_path.write_text(content, encoding="utf-8")

    return proposal_path


def create_approval(lead, proposal_path):
    approval_id = f"approval-{lead['lead_id']}"

    approval = {
        "approval_id": approval_id,
        "loop_id": lead.get("loop_id", 1),
        "lead_id": lead["lead_id"],
        "client": lead["client"],
        "requested_action": "SEND_PROPOSAL",
        "proposal_file": str(proposal_path.relative_to(ROOT)),
        "source_url": lead["source_url"],
        "estimated_value": lead.get("budget", ""),
        "proposal_summary": lead.get("proposal_angle", ""),
        "risk_notes": (
            "External communication blocked until explicit Hanif approval."
        ),
        "status": "PENDING_APPROVAL",
        "created_at": now(),
        "reviewed_at": "",
        "reviewer": "Hanif",
        "decision_notes": "",
    }

    approval_path = APPROVALS_DIR / f"{approval_id}.json"
    save_json(approval_path, approval)

    return approval_path


def process_a_grade(lead):
    proposal_path = create_proposal(lead)
    approval_path = create_approval(lead, proposal_path)

    return proposal_path, approval_path


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — ORCHESTRATOR")
    print()

    leads = load_leads()

    print(f"Leads loaded: {len(leads)}")
    print()

    a_grade = []
    b_grade = []
    c_grade = []

    for _, lead in leads:
        qualification = lead.get("qualification")

        if qualification == "A":
            a_grade.append(lead)
        elif qualification == "B":
            b_grade.append(lead)
        elif qualification == "C":
            c_grade.append(lead)

    print(f"A-grade: {len(a_grade)}")
    print(f"B-grade: {len(b_grade)}")
    print(f"Rejected: {len(c_grade)}")
    print()

    generated = 0
    pending = 0

    for lead in a_grade:
        proposal_path, approval_path = process_a_grade(lead)

        generated += 1
        pending += 1

        print("🎯 A-GRADE LEAD")
        print(f"Client: {lead['client']}")
        print(f"Lead ID: {lead['lead_id']}")
        print(f"Score: {lead.get('lead_score')}/10")
        print(f"Proposal: {proposal_path.relative_to(ROOT)}")
        print(f"Approval: {approval_path.relative_to(ROOT)}")
        print()

    state = load_json(STATE_FILE)

    transition_state(state, "approval")
    state["status"] = "waiting_for_hanif"
    state["leads_found"] = len(leads)
    state["qualified_leads"] = len(a_grade) + len(b_grade)
    state["proposals_generated"] = generated
    state["proposals_pending_approval"] = pending
    state["updated_at"] = now()

    save_json(STATE_FILE, state)

    print("🛑 SAFETY")
    print("No proposal was sent.")
    print("No client was contacted.")
    print("No account was created.")
    print("No money was spent.")
    print()
    print("⏸️ WORKFLOW PAUSED")
    print("Waiting for explicit Hanif approval.")
    print()
    print("Updated state:")
    print(f"  - {STATE_FILE.relative_to(ROOT)}")
    print()


if __name__ == "__main__":
    main()
