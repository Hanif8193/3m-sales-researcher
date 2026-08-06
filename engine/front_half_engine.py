#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — CANONICAL FRONT-HALF PIPELINE DRIVER
=========================================================

Canonical in-process, resumable driver for the front half of the sales
lifecycle:

    research -> qualification -> proposal -> approval
        -> [HALT: approval (Hanif)]
        -> simulation-only send -> simulated client reply
        -> handoff to lifecycle_engine (project -> ... -> finance_complete)

Design rules
------------
* SIMULATION-ONLY. No external communication, no real payment, no
  network, no subprocess. assert_simulation_only() is fail-closed.
* The state.stage field is the resumable cursor. advance() moves the
  front half as far as legally possible and stops at the Hanif approval
  gate; after approval_engine records a decision (stage becomes
  project_workflow), a later advance() simulates send + reply and hands
  off to lifecycle_engine.
* Every step is idempotent: replay never duplicates leads, proposals,
  approvals, send audits or reply audits, and never redoes a reviewed
  decision.
* Approval naming is standardized on approval-<lead_id> (the canonical
  orchestrator scheme).
* Preconditions are fail-closed and validated by the underlying
  engines (research hard gate, proposal/approval generation, send and
  reply duplicate guards, lifecycle reply-implies-sent invariant).

The simulated client reply is approved ONLY as an internal step of the
test/simulation pipeline. It never performs outbound communication.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from engine import lifecycle_engine
from engine import orchestrator
from engine import reply_engine
from engine import research_engine
from engine import send_engine
from engine.state_transition import transition_state

ROOT = Path(__file__).resolve().parent.parent

LEADS_DIR = ROOT / "leads"
APPROVAL_DIR = ROOT / "approvals"
AUDIT_DIR = ROOT / "state" / "audit"
CLIENTS_DIR = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"

# Canonical simulated candidate source (dev fixture; the regression
# patches this to a temp file).
CANDIDATES_FILE = ROOT / "engine" / "test-data" / "candidates.json"

SIMULATION_ONLY = True


def assert_simulation_only():
    """Fail closed unless the front-half driver is in simulation mode."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Front-half engine must remain "
            "simulation-only."
        )


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def load_candidates():
    """Load the simulated candidate list from the canonical source file."""
    data = load_json(CANDIDATES_FILE)

    if isinstance(data, dict):
        return data.get("candidates", [])

    return list(data)


def _load_approvals():
    """Return every approval record in the approvals directory."""
    approvals = []

    for path in sorted(APPROVAL_DIR.glob("*.json")):
        if path.name == "approval-schema.json":
            continue

        try:
            approvals.append(load_json(path))
        except Exception:
            continue

    return approvals


def _send_all_approved():
    """
    Simulation-only send for every APPROVED SEND_PROPOSAL approval of
    the CURRENT loop that has no committed send audit. send_engine's
    duplicate guard is the fail-closed backstop.

    Loop scoping: only approvals whose loop_id matches state.loop_id are
    processed. Approvals from earlier loops are skipped silently so a
    later loop can never send a proposal it did not generate (fail
    closed, replay-safe).
    """
    sent = 0

    current_loop = load_json(STATE_FILE).get("loop_id")

    for approval in _load_approvals():
        if approval.get("status") != "APPROVED":
            continue

        if approval.get("requested_action") != "SEND_PROPOSAL":
            continue

        if approval.get("loop_id") != current_loop:
            continue

        approval_id = approval.get("approval_id")

        if not approval_id:
            continue

        if (AUDIT_DIR / f"send-audit-{approval_id}.json").exists():
            continue

        send_engine.send_proposal(approval_id)
        sent += 1

    return sent


def _reply_all_sent():
    """
    Simulated client reply (simulation-only, approved internal step) for
    every CURRENT-loop sent proposal that has no committed reply audit.
    reply_engine's duplicate guard is the fail-closed backstop.

    Loop scoping: only send audits whose loop_id matches state.loop_id are
    answered. Send audits recorded in earlier loops are skipped silently so
    a later loop can never answer a proposal it did not send (fail closed,
    replay-safe). A malformed audit still propagates and fails closed.
    """
    replied = 0

    current_loop = load_json(STATE_FILE).get("loop_id")

    for audit_path in sorted(AUDIT_DIR.glob("send-audit-*.json")):
        approval_id = audit_path.stem.removeprefix("send-audit-")

        if (AUDIT_DIR / f"reply-audit-{approval_id}.json").exists():
            continue

        record = load_json(audit_path)

        if record.get("loop_id") != current_loop:
            continue

        reply_engine.reply_to_proposal(approval_id, reply_type="interested")
        replied += 1

    return replied


def advance(candidates=None):
    """
    Advance the front half as far as legally possible. Resumable.

    Returns a list of (step, count_or_project) tuples performed. Stops
    at the Hanif approval gate; after approval, performs simulation-only
    send + simulated reply and hands off to lifecycle_engine.
    """
    assert_simulation_only()

    steps = []

    state = load_json(STATE_FILE)
    stage = state.get("stage")

    # ---- research -> qualification -> proposal -> approval ----
    if stage == "research":
        if candidates is None:
            candidates = load_candidates()

        leads = research_engine.run_research(
            candidates,
            loop_id=state.get("loop_id", 0),
        )

        transition_state(state, "qualification")
        transition_state(state, "proposal")

        steps.append(("research_completed", len(leads)))

        a_leads = [
            lead for lead in leads
            if lead.get("qualification") == "A"
        ]

        generated, _ = orchestrator.generate_proposals(a_leads)

        state["leads_found"] = len(leads)
        state["qualified_leads"] = sum(
            1 for lead in leads
            if lead.get("qualification") in ("A", "B")
        )
        state["proposals_generated"] = len(a_leads)
        state["proposals_pending_approval"] = (
            orchestrator.count_pending_approvals(a_leads)
        )
        state["status"] = "waiting_for_hanif"
        transition_state(state, "approval")
        state["updated_at"] = utc_now()

        save_json(STATE_FILE, state)

        steps.append(("proposals_generated", generated))

        return steps  # HALT — Hanif approval gate

    # ---- approval gate: HALT ----
    if stage == "approval":
        return steps

    # ---- post-approval: send + simulated reply + lifecycle handoff ----
    if stage in lifecycle_engine.CHAIN_STAGES:
        # Send + simulated reply happen exactly once, at project_workflow,
        # before the first project is created. On later resumes the leads
        # are already sent/replied and these are skipped.
        if stage == "project_workflow":
            sent = _send_all_approved()
            steps.append(("send_completed", sent))

            replied = _reply_all_sent()
            steps.append(("reply_completed", replied))

        lifecycle_steps = lifecycle_engine.advance()

        steps.extend(
            (f"lifecycle:{step}", project)
            for step, project in lifecycle_steps
        )

        return steps

    return steps


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — FRONT-HALF PIPELINE DRIVER")
    print()

    steps = advance()

    if not steps:
        print("No front-half steps performed (nothing pending).")
        return 0

    for step, value in steps:
        print(f"✅ {step}: {value}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
