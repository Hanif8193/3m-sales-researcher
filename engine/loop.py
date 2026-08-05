#!/usr/bin/env python3

import json
from datetime import datetime, timezone
from pathlib import Path

from engine.state_transition import start_new_research_loop


ROOT = Path(__file__).resolve().parent.parent

STATE_FILE = ROOT / "state" / "loop-state.json"
LEADS_INDEX = ROOT / "leads" / "index.json"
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


def build_report(state, leads):
    loop_id = state["loop_id"]

    a_grade = sum(
        1 for lead in leads
        if lead.get("qualification") == "A"
    )

    b_grade = sum(
        1 for lead in leads
        if lead.get("qualification") == "B"
    )

    c_grade = sum(
        1 for lead in leads
        if lead.get("qualification") == "C"
    )

    report = f"""# 🏢 3M SOFTWARE HOUSE — LOOP #{loop_id:03d}

## 🔎 SALES

- Leads researched: {state["leads_found"]}
- A-grade: {a_grade}
- B-grade: {b_grade}
- Rejected: {c_grade}

## 🎯 QUALIFICATION

- A-grade: {a_grade}
- B-grade: {b_grade}
- Rejected: {c_grade}

## 📝 PROPOSALS

- Generated: {state["proposals_generated"]}
- Awaiting Hanif approval: {state["proposals_pending_approval"]}
- Approved: 0
- Sent: {state["proposals_sent"]}

## 💬 CLIENTS

- Replies: {state["client_replies"]}
- Interested: 0
- Negotiations: 0

## 💻 PROJECTS

- Active: {state["active_projects"]}
- Completed: {state["completed_projects"]}

## 💰 FINANCE

- Revenue: ${state["revenue"]:.2f} {state["currency"]}

## 🛑 HANIF ACTION

No external communication is permitted without Hanif approval.

## ⏭️ NEXT LOOP

Ready for research.
"""

    return report


def validate_derived_reply_counters(
    leads,
    proposals_sent,
    client_replies,
    proposals_generated,
):
    """
    Fail-closed validation of the derived reply-state counters.

    Enforced BEFORE any state write so the state file can never be
    produced in a way that violates the central invariant:

        client_replies <= proposals_sent <= proposals_generated

    * Replied-implies-sent: every lead with status == "replied" must
      carry proposal_sent exactly True — the same prerequisite the
      reply engine enforces at write time.
    * Counter chain: the derived counters must preserve the chain
      above.

    Raises RuntimeError on the first violation. Performs no writes.
    """
    for lead in leads:
        if (
            lead.get("status") == "replied"
            and lead.get("proposal_sent") is not True
        ):
            raise RuntimeError(
                "REPLY DERIVATION BLOCKED: lead "
                f"{lead.get('lead_id', '?')} is marked 'replied' without "
                "proposal_sent == true. A reply may only follow a sent "
                "proposal. Derived state was not written."
            )

    if client_replies > proposals_sent:
        raise RuntimeError(
            "COUNTER INVARIANT VIOLATION: client_replies "
            f"({client_replies}) exceeds proposals_sent "
            f"({proposals_sent}). Derived state was not written."
        )

    if proposals_sent > proposals_generated:
        raise RuntimeError(
            "COUNTER INVARIANT VIOLATION: proposals_sent "
            f"({proposals_sent}) exceeds proposals_generated "
            f"({proposals_generated}). Derived state was not written."
        )


def main():
    state = load_json(STATE_FILE)
    leads_index = load_json(LEADS_INDEX)

    leads = leads_index.get("leads", [])

    # This controller only manages state/reporting.
    # It does NOT perform research or external communication.
    if state.get("stage") == "finance_complete":
        start_new_research_loop(state)
    elif state.get("stage") != "research":
        raise RuntimeError(
            "LOOP INITIALIZATION BLOCKED: "
            f"unexpected stage {state.get('stage')!r}; "
            "expected 'research' or 'finance_complete'."
        )

    state["status"] = "ready"
    state["leads_found"] = len(leads)

    state["qualified_leads"] = sum(
        1 for lead in leads
        if lead.get("qualification") in ("A", "B")
    )

    state["proposals_generated"] = sum(
        1 for lead in leads
        if lead.get("status") == "proposal_ready"
    )

    state["proposals_pending_approval"] = sum(
        1 for lead in leads
        if lead.get("status") == "pending_approval"
    )

    state["proposals_sent"] = sum(
        1 for lead in leads
        if lead.get("proposal_sent") is True
    )

    state["client_replies"] = sum(
        1 for lead in leads
        if lead.get("status") == "replied"
    )

    # ---------------------------------------------------------------
    # FAIL-CLOSED REPLY-STATE DERIVATION
    #
    # The derived counters must preserve:
    #     client_replies <= proposals_sent <= proposals_generated
    # and a replied lead must also be a sent lead (proposal_sent True).
    # On any violation the derived state is NOT written.
    # ---------------------------------------------------------------
    validate_derived_reply_counters(
        leads,
        proposals_sent=state["proposals_sent"],
        client_replies=state["client_replies"],
        proposals_generated=state["proposals_generated"],
    )

    state["updated_at"] = utc_now()

    leads_index["last_updated"] = state["updated_at"]
    leads_index["total_leads"] = len(leads)

    leads_index["a_grade"] = sum(
        1 for lead in leads
        if lead.get("qualification") == "A"
    )

    leads_index["b_grade"] = sum(
        1 for lead in leads
        if lead.get("qualification") == "B"
    )

    leads_index["c_grade"] = sum(
        1 for lead in leads
        if lead.get("qualification") == "C"
    )

    save_json(STATE_FILE, state)
    save_json(LEADS_INDEX, leads_index)

    report_path = REPORT_DIR / f"loop-{state['loop_id']:03d}.md"
    report_path.write_text(
        build_report(state, leads),
        encoding="utf-8"
    )

    print()
    print(f"🏢 3M SOFTWARE HOUSE — LOOP #{state['loop_id']:03d}")
    print()
    print("🔎 SALES")
    print(f"Leads researched: {state['leads_found']}")
    print(f"A-grade:          {leads_index['a_grade']}")
    print(f"B-grade:          {leads_index['b_grade']}")
    print(f"Rejected:         {leads_index['c_grade']}")
    print()
    print("📝 PROPOSALS")
    print(f"Generated:        {state['proposals_generated']}")
    print(f"Pending approval: {state['proposals_pending_approval']}")
    print(f"Sent:             {state['proposals_sent']}")
    print()
    print("💬 CLIENTS")
    print(f"Replies:          {state['client_replies']}")
    print()
    print("💻 PROJECTS")
    print(f"Active:           {state['active_projects']}")
    print(f"Completed:        {state['completed_projects']}")
    print()
    print("💰 FINANCE")
    print(f"Revenue:          ${state['revenue']:.2f} {state['currency']}")
    print()
    print("🛑 HANIF ACTION")
    print("No external communication without explicit approval.")
    print()
    print("⏭️ NEXT LOOP")
    print("Ready for research.")
    print()
    print("Updated files:")
    print(f"  - {STATE_FILE.relative_to(ROOT)}")
    print(f"  - {LEADS_INDEX.relative_to(ROOT)}")
    print(f"  - {report_path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
