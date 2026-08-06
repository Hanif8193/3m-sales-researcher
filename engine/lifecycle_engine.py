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

    Loop scoping: only leads whose loop_id matches state.loop_id are
    considered. Replied leads from earlier loops are skipped silently so
    a later loop can never resume a project it did not reply to (fail
    closed, replay-safe). A lead with no loop_id is treated as foreign
    and skipped.

    Approval scoping: only approvals whose loop_id matches state.loop_id
    may authorize project creation. A foreign-loop approval is skipped
    silently so a later loop can never create a project from an approval
    it did not generate (fail closed, replay-safe). An approval with no
    loop_id is treated as foreign and skipped.

    The project record may or may not exist yet: advance() creates it
    when missing and otherwise resumes the existing record from the
    current stage (the state.stage field is the resumable cursor).
    A replied lead whose approval is not yet APPROVED is skipped (the
    proposal is still awaiting Hanif's decision). Returns None when
    nothing is pending.
    """
    current_loop = load_json(STATE_FILE).get("loop_id")

    for lead in find_replied_leads():
        if lead.get("loop_id") != current_loop:
            continue

        lead_id = lead["lead_id"]

        try:
            approval = find_approval_for_lead(lead_id)
        except FileNotFoundError:
            continue

        # Fail-closed approval loop scoping: a foreign-loop approval is
        # silently skipped (a missing loop_id counts as foreign).
        if approval.get("loop_id") != current_loop:
            continue

        if approval.get("status") != "APPROVED":
            continue

        return f"project-{lead_id}"

    return None


def advance(project_id=None):
    """
    Advance the lifecycle as far as legally possible. Resumable.

    Loop scoping: when no project_id is given, find_next_pending_project()
    selects ONLY a current-loop replied lead with a current-loop APPROVED
    approval, so previous-loop projects stay inert. When project_id is
    supplied explicitly, the project's lead must belong to state.loop_id
    or advance() raises a fail-closed CROSS-LOOP LIFECYCLE BLOCKED error
    before any mutation. Project creation additionally requires the bound
    approval to belong to state.loop_id, otherwise advance() raises a
    fail-closed CROSS-LOOP APPROVAL BLOCKED error before any mutation.

    Returns a list of (step, project_id) tuples performed. Stops at
    the deployment-approval and delivery-approval human gates.
    """
    assert_simulation_only()

    steps = []

    state = load_json(STATE_FILE)

    if state.get("stage") not in CHAIN_STAGES:
        return steps

    # Fail-closed cross-loop guard: an explicitly supplied project may
    # only be resumed when its lead belongs to the current loop. A lead
    # that cannot be located has no loop provenance and fails closed.
    if project_id is not None:
        lead_id = project_id.removeprefix("project-")

        lead = {}

        for path in sorted(LEADS_DIR.glob("*.json")):
            if path.name in {"lead-schema.json", "index.json"}:
                continue

            try:
                candidate = load_json(path)
            except Exception:
                continue

            if candidate.get("lead_id") == lead_id:
                lead = candidate
                break

        if lead.get("loop_id") != state.get("loop_id"):
            raise RuntimeError(
                "CROSS-LOOP LIFECYCLE BLOCKED: project "
                f"{project_id} belongs to loop "
                f"{lead.get('loop_id')} but the live state is at loop "
                f"{state.get('loop_id')}. A project may only be resumed "
                "within the loop that replied to its lead."
            )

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

        # Fail-closed cross-loop guard: a project may only be created
        # from an approval that belongs to the current loop. A foreign
        # approval must fail closed before any mutation (a missing
        # loop_id counts as foreign).
        if approval.get("loop_id") != state.get("loop_id"):
            raise RuntimeError(
                "CROSS-LOOP APPROVAL BLOCKED: approval "
                f"{approval.get('approval_id')} belongs to loop "
                f"{approval.get('loop_id')} but the live state is at loop "
                f"{state.get('loop_id')}. A project may only be created "
                "from an approval of the current loop."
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
