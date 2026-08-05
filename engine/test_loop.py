#!/usr/bin/env python3

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from engine.state_transition import transition_state

ROOT = Path(__file__).resolve().parent.parent

MOCK_LEADS = ROOT / "engine" / "test-data" / "mock-leads.json"
LEADS_DIR = ROOT / "leads"
LEADS_INDEX = LEADS_DIR / "index.json"
PROPOSALS_DIR = ROOT / "proposals"
APPROVALS_DIR = ROOT / "approvals"
STATE_FILE = ROOT / "state" / "loop-state.json"
REPORT_DIR = ROOT / "reports"


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def slugify(value):
    value = value.lower().strip()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-")


def main():
    now = utc_now()

    mock_leads = load_json(MOCK_LEADS)
    state = load_json(STATE_FILE)

    loop_id = int(state.get("loop_id", 0))

    created_leads = []
    proposal_count = 0
    approval_count = 0

    for number, lead in enumerate(mock_leads, start=1):
        client_slug = slugify(lead["client"])
        lead_id = f"lead-{loop_id:03d}-{number:03d}"

        lead["lead_id"] = lead_id
        lead["loop_id"] = loop_id
        lead["test_mode"] = True
        lead["created_at"] = now
        lead["updated_at"] = now

        lead_file = LEADS_DIR / f"{lead_id}-{client_slug}.json"
        save_json(lead_file, lead)

        created_leads.append(lead)

        if lead["qualification"] == "A":
            proposal_count += 1

            proposal_file = (
                PROPOSALS_DIR
                / f"proposal-{client_slug}-{lead_id}.md"
            )

            proposal_text = f"""# Proposal Draft — {lead["client"]}

Status: PENDING_APPROVAL

## Understanding Your Project

You are looking for help with:

{lead["problem"]}

## Proposed Approach

We would approach the project using:

{", ".join(lead["skills_required"])}

The initial focus would be on building the core functionality, integrating the required APIs/services, and producing a reliable implementation that can be tested and extended.

## Expected Deliverables

- Working implementation
- Required API/backend integration
- Frontend functionality
- Database integration where required
- Testing and validation
- Deployment-ready project

## Suggested Timeline

Estimated initial delivery window: 1–3 weeks, depending on final scope.

## Budget

Published/test budget:

{lead["budget"]}

## Call to Action

We would first confirm the final scope, requirements, and acceptance criteria before beginning development.

---

HANIF APPROVAL REQUIRED
"""

            proposal_file.write_text(
                proposal_text,
                encoding="utf-8"
            )

            approval_count += 1

            approval_id = f"approval-{loop_id:03d}-{number:03d}"

            approval = {
                "approval_id": approval_id,
                "loop_id": loop_id,
                "lead_id": lead_id,
                "client": lead["client"],
                "requested_action": "SEND_PROPOSAL",
                "proposal_file": str(
                    proposal_file.relative_to(ROOT)
                ),
                "source_url": lead["source_url"],
                "estimated_value": lead["budget"],
                "proposal_summary": lead["proposal_angle"],
                "risk_notes": "TEST MODE. No external communication permitted.",
                "status": "PENDING_APPROVAL",
                "created_at": now,
                "reviewed_at": "",
                "reviewer": "Hanif",
                "decision_notes": ""
            }

            approval_file = (
                APPROVALS_DIR
                / f"{approval_id}.json"
            )

            save_json(approval_file, approval)

    index = load_json(LEADS_INDEX)

    index["version"] = 1
    index["last_updated"] = now
    index["total_leads"] = len(created_leads)

    index["a_grade"] = sum(
        1 for lead in created_leads
        if lead["qualification"] == "A"
    )

    index["b_grade"] = sum(
        1 for lead in created_leads
        if lead["qualification"] == "B"
    )

    index["c_grade"] = sum(
        1 for lead in created_leads
        if lead["qualification"] == "C"
    )

    index["new"] = sum(
        1 for lead in created_leads
        if lead["status"] == "new"
    )

    index["proposal_ready"] = sum(
        1 for lead in created_leads
        if lead["status"] == "proposal_ready"
    )

    index["pending_approval"] = approval_count
    index["approved"] = 0
    index["sent"] = 0
    index["replied"] = 0
    index["negotiation"] = 0
    index["won"] = 0
    index["lost"] = 0

    index["leads"] = [
        {
            "lead_id": lead["lead_id"],
            "client": lead["client"],
            "project": lead["project"],
            "qualification": lead["qualification"],
            "lead_score": lead["lead_score"],
            "status": lead["status"]
        }
        for lead in created_leads
    ]

    save_json(LEADS_INDEX, index)

    state["loop_id"] = loop_id

    # Simulated lifecycle progression for the test workflow.
    # Every stage transition must pass through the centralized guard.
    transition_state(state, "qualification")
    transition_state(state, "proposal")
    transition_state(state, "approval")

    state["status"] = "test_completed"
    state["leads_found"] = len(created_leads)

    state["qualified_leads"] = sum(
        1 for lead in created_leads
        if lead["qualification"] in ("A", "B")
    )

    state["proposals_generated"] = proposal_count
    state["proposals_pending_approval"] = approval_count
    state["proposals_sent"] = 0
    state["client_replies"] = 0

    # Model C: revenue / completed_projects / active_projects are
    # cumulative across loops. The canonical loop boundary
    # (start_new_research_loop -> reset_per_loop_counters) owns the
    # per-loop resets; this test harness must NOT zero cumulative state.
    state["currency"] = "USD"
    state["updated_at"] = now

    save_json(STATE_FILE, state)

    report = f"""# 🏢 3M SOFTWARE HOUSE — LOOP #{loop_id:03d}

> TEST MODE — NO REAL CLIENTS CONTACTED

## 🔎 SALES

- Leads researched: {len(created_leads)}
- A-grade: {index["a_grade"]}
- B-grade: {index["b_grade"]}
- Rejected: {index["c_grade"]}

## 🎯 QUALIFICATION

- A-grade: {index["a_grade"]}
- B-grade: {index["b_grade"]}
- Rejected: {index["c_grade"]}

## 📝 PROPOSALS

- Generated: {proposal_count}
- Pending approval: {approval_count}
- Approved: 0
- Sent: 0

## 💬 CLIENTS

- Replies: 0
- Interested: 0
- Negotiations: 0

## 💻 PROJECTS

- Active: 0
- Completed: 0

## 💰 FINANCE

- Revenue: $0.00 USD

## 🛑 HANIF ACTION

No external communication permitted.

Approval records were created in TEST MODE only.

## ⏭️ NEXT LOOP

Next stage: approval simulation / project workflow testing.

## 🧪 TEST RESULT

Research → qualification → lead storage →
proposal draft → approval request completed successfully.
"""

    report_file = REPORT_DIR / f"loop-{loop_id:03d}.md"
    report_file.write_text(report, encoding="utf-8")

    print()
    print(f"🏢 3M SOFTWARE HOUSE — TEST LOOP #{loop_id:03d}")
    print()
    print("🔎 SALES")
    print(f"Leads researched: {len(created_leads)}")
    print(f"A-grade:          {index['a_grade']}")
    print(f"B-grade:          {index['b_grade']}")
    print(f"Rejected:         {index['c_grade']}")
    print()
    print("📝 PROPOSALS")
    print(f"Generated:        {proposal_count}")
    print(f"Pending approval: {approval_count}")
    print("Approved:         0")
    print("Sent:             0")
    print()
    print("💬 CLIENTS")
    print("Replies:          0")
    print("Interested:       0")
    print("Negotiations:     0")
    print()
    print("💻 PROJECTS")
    print("Active:           0")
    print("Completed:        0")
    print()
    print("💰 FINANCE")
    print("Revenue:          $0.00 USD")
    print()
    print("🛑 HANIF ACTION")
    print("No external communication permitted.")
    print()
    print("⏭️ NEXT LOOP")
    print("Approval simulation / project workflow testing.")
    print()
    print("Updated files:")
    print(f"  - {LEADS_INDEX.relative_to(ROOT)}")

    for lead in created_leads:
        client_slug = slugify(lead["client"])
        print(
            f"  - leads/{lead['lead_id']}-{client_slug}.json"
        )

    for lead in created_leads:
        if lead["qualification"] == "A":
            client_slug = slugify(lead["client"])
            print(
                f"  - proposals/proposal-{client_slug}-{lead['lead_id']}.md"
            )
            print(
                f"  - approvals/approval-{lead['loop_id']:03d}-{lead['lead_id'].split('-')[-1]}.json"
            )
    print(f"  - state/loop-state.json")
    print(f"  - reports/loop-{loop_id:03d}.md")


if __name__ == "__main__":
    main()
