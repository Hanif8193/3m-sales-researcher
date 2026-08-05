#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — FAIL-CLOSED LIFECYCLE ORCHESTRATION DRIVER
==============================================================

Canonical in-process, resumable driver for the post-reply lifecycle:

    replied -> project -> tasks -> QA -> deployment preparation
        -> [HALT: deployment approval (Hanif)]
        -> delivery preparation
        -> [HALT: delivery approval (Hanif)]
        -> payment -> finance_complete

Design rules
------------
* SIMULATION-ONLY. No external communication, no real payment, no
  network, no subprocess. assert_simulation_only() is fail-closed.
* The state.stage field is the resumable cursor: advance() moves the
  chain as far as legally possible and then stops at every
  waiting_for_hanif human gate. Hanif decisions are made by the
  dedicated approval engines (deployment_approval_engine,
  delivery_approval_engine), which advance the stage; a later
  advance() call resumes from there.
* Every step is idempotent: replay never double-counts counters,
  never overwrites completed artifacts, and never reverts approved
  states.
* Preconditions are fail-closed:
    - a replied lead must carry proposal_sent exactly True
      (reply-implies-sent invariant)
    - project creation requires an APPROVED approval record
    - every stage transition is validated by engine.state_transition
* advance() processes one project at a time through the chain.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from engine import deployment_engine
from engine import delivery_engine
from engine import finance_engine
from engine import project_engine
from engine import qa_engine
from engine import task_engine

ROOT = Path(__file__).resolve().parent.parent

LEADS_DIR = ROOT / "leads"
APPROVAL_DIR = ROOT / "approvals"
CLIENTS_DIR = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"

SIMULATION_ONLY = True

# Lifecycle stages in which project work can advance. advance() is a
# no-op outside this window (research/qualification/proposal/approval).
CHAIN_STAGES = (
    "project_workflow",
    "development",
    "qa",
    "fix",
    "deployment_preparation",
    "deployment_approval",
    "delivery_preparation",
    "delivery_approval",
    "payment_workflow",
)


def assert_simulation_only():
    """Fail closed unless the lifecycle driver is in simulation mode."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Lifecycle engine must remain "
            "simulation-only."
        )


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def find_replied_leads():
    """
    Return replied leads (status == "replied") with proposal_sent True.

    Fail closed: a replied lead without proposal_sent True is state
    corruption and raises immediately (reply-implies-sent invariant,
    identical to loop.py's derivation gate).
    """
    replied = []

    for path in sorted(LEADS_DIR.glob("*.json")):
        if path.name in {"lead-schema.json", "index.json"}:
            continue

        try:
            lead = load_json(path)
        except Exception:
            continue

        if lead.get("status") != "replied":
            continue

        if lead.get("proposal_sent") is not True:
            raise RuntimeError(
                "LIFECYCLE BLOCKED: lead "
                f"{lead.get('lead_id', '?')} is marked 'replied' without "
                "proposal_sent == true. A reply may only follow a sent "
                "proposal."
            )

        replied.append(lead)

    return replied


def find_approval_for_lead(lead_id):
    """
    Locate the approval record for a lead (by lead_id or id pattern).

    Raises FileNotFoundError when no record exists. Callers must check
    status == APPROVED before acting on it.
    """
    lead_patterns = {
        f"approval-{lead_id}",
        f"approval-lead-{lead_id}",
    }

    for path in sorted(APPROVAL_DIR.glob("*.json")):
        if path.name == "approval-schema.json":
            continue

        try:
            approval = load_json(path)
        except Exception:
            continue

        if approval.get("lead_id") == lead_id:
            return approval

        if approval.get("approval_id") in lead_patterns:
            return approval

    raise FileNotFoundError(
        f"No approval record found for lead {lead_id}"
    )


def find_next_pending_project():
    """
    Return the project_id of the first replied lead with an APPROVED
    approval.

    The project record may or may not exist yet: advance() creates it
    when missing and otherwise resumes the existing record from the
    current stage (the state.stage field is the resumable cursor).
    A replied lead whose approval is not yet APPROVED is skipped (the
    proposal is still awaiting Hanif's decision). Returns None when
    nothing is pending.
    """
    for lead in find_replied_leads():
        lead_id = lead["lead_id"]

        try:
            approval = find_approval_for_lead(lead_id)
        except FileNotFoundError:
            continue

        if approval.get("status") != "APPROVED":
            continue

        return f"project-{lead_id}"

    return None


def advance(project_id=None):
    """
    Advance the lifecycle as far as legally possible. Resumable.

    Returns a list of (step, project_id) tuples performed. Stops at
    the deployment-approval and delivery-approval human gates.
    """
    assert_simulation_only()

    steps = []

    state = load_json(STATE_FILE)

    if state.get("stage") not in CHAIN_STAGES:
        return steps

    if project_id is None:
        project_id = find_next_pending_project()

    if project_id is None:
        return steps

    project_path = CLIENTS_DIR / f"{project_id}.json"

    # ---- replied -> project (automatic, idempotent) ----
    if not project_path.exists():
        lead_id = project_id.removeprefix("project-")
        approval = find_approval_for_lead(lead_id)

        if approval.get("status") != "APPROVED":
            raise RuntimeError(
                "PROJECT CREATION BLOCKED: approval for lead "
                f"{lead_id} is {approval.get('status')}, not APPROVED."
            )

        project_engine.create_project(approval["approval_id"])
        steps.append(("project_created", project_id))

    # ---- tasks (development -> qa) ----
    state = load_json(STATE_FILE)

    if state.get("stage") == "development":
        task_engine.run_tasks(project_id)
        steps.append(("tasks_completed", project_id))

    # ---- QA (qa -> deployment_preparation) ----
    state = load_json(STATE_FILE)

    if state.get("stage") == "qa":
        qa_engine.run_qa(project_id)
        steps.append(("qa_passed", project_id))

    # ---- deployment preparation (-> deployment_approval) ----
    state = load_json(STATE_FILE)

    if state.get("stage") == "deployment_preparation":
        deployment_engine.prepare_deployment(project_id)
        steps.append(("deployment_prepared", project_id))

    # ---- deployment approval gate: HALT (Hanif decision) ----
    state = load_json(STATE_FILE)

    if state.get("stage") == "deployment_approval":
        return steps

    # ---- delivery preparation (delivery_preparation -> delivery_approval) ----
    if state.get("stage") == "delivery_preparation":
        delivery_engine.deliver(project_id)
        steps.append(("delivery_prepared", project_id))

    # ---- delivery approval gate: HALT (Hanif decision) ----
    state = load_json(STATE_FILE)

    if state.get("stage") == "delivery_approval":
        return steps

    # ---- payment (payment_workflow -> finance_complete) ----
    if state.get("stage") == "payment_workflow":
        finance_engine.process_payment(project_id)
        steps.append(("payment_completed", project_id))

    return steps


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — LIFECYCLE ORCHESTRATION DRIVER")
    print()

    steps = advance()

    if not steps:
        print("No lifecycle steps performed (nothing pending).")
        return 0

    for step, project_id in steps:
        print(f"✅ {step}: {project_id}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
