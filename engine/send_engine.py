#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — SIMULATION-ONLY SEND ENGINE
===============================================

Simulates the act of "sending" an approved proposal to a client.

This module performs NO external communication of any kind:

  * no email
  * no WhatsApp
  * no Discord
  * no HTTP / network requests
  * no external APIs
  * no subprocess execution

It only writes LOCAL JSON records:

  * the lead file           -> status: "sent", proposal_sent: true
  * state/loop-state.json   -> proposals_sent: +1
  * state/audit/send-audit-<approval_id>.json  -> PROPOSAL_SENT_SIMULATION event

Safety contract
---------------
* Action.SEND_PROPOSAL remains protected by the central approval gate
  (engine/safety_policy.py). Nothing here bypasses or weakens it.
* The simulation may only proceed when an EXISTING approval record is:
      requested_action == "SEND_PROPOSAL"
      status           == "APPROVED"
      reviewer         present
* The audit event is PROPOSAL_SENT_SIMULATION. It is intentionally NOT
  "PROPOSAL_SENT" and NOT "SEND_PROPOSAL_EXECUTED", so existing guards
  that scan for those exact real-execution strings remain valid.

Atomicity design (no partial state)
-----------------------------------
The operation mutates three files. They cannot be committed as one
transaction in this architecture, so we use an ordered, recoverable
scheme instead:

  Phase 0  READ + VALIDATE  : every check (approval, lead, duplicate,
                             counter invariant) happens BEFORE any write.
  Phase 1  WRITE lead file  : atomic single-file replace (temp + os.replace)
  Phase 2  WRITE state file : atomic single-file replace
  Phase 3  WRITE audit file : atomic single-file replace (commit point)

  * Each individual write is atomic, so a crash never leaves a
    half-written JSON file.
  * If any write in phases 1-3 raises, every already-written file is
    restored to its original bytes (best-effort rollback).
  * If the rollback itself fails, a loud MANUAL RECONCILIATION error is
    raised listing the exact files.
  * The audit file is the commit marker: its existence is checked by the
    duplicate guard, so the counter can never increment twice.

Residual risk (documented honestly)
-----------------------------------
A hard process kill (SIGKILL / power loss) between phases 1/2 and phase 3
cannot run the rollback. In that window the lead (and possibly state) may
show "sent" with no audit record. On retry, the duplicate guard FAILS
CLOSED and refuses to proceed (no double increment), reporting that
manual reconciliation is required. This is the safe direction: the
counter can never increment twice.
"""

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

LEADS_DIR = ROOT / "leads"
APPROVALS_DIR = ROOT / "approvals"
AUDIT_DIR = ROOT / "state" / "audit"
STATE_FILE = ROOT / "state" / "loop-state.json"

# Fail-closed simulation mode. If this flag is ever flipped off,
# the engine refuses to run entirely.
SIMULATION_ONLY = True

# Simulated audit event name.
# Deliberately distinct from "PROPOSAL_SENT" / "SEND_PROPOSAL_EXECUTED"
# so real-execution sentinels in existing guards stay valid.
SIM_EVENT = "PROPOSAL_SENT_SIMULATION"

REQUIRED_APPROVAL_FIELDS = (
    "approval_id",
    "lead_id",
    "requested_action",
    "status",
)


def now():
    return datetime.now(timezone.utc).isoformat()


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json_atomic(path, data):
    """
    Write JSON via temp file + os.replace so the destination file is
    never observed in a half-written state (single-file atomicity).
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    tmp = path.with_name(path.name + ".tmp")

    try:
        tmp.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        os.replace(tmp, path)
    finally:
        # One-line stale-temp cleanup: never leave *.tmp behind, whether
        # the replace succeeded (tmp already moved) or failed (tmp removed).
        tmp.unlink(missing_ok=True)


def send_audit_path(approval_id):
    return AUDIT_DIR / f"send-audit-{approval_id}.json"


def assert_simulation_only():
    """Fail closed unless the engine is explicitly in simulation mode."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: send engine must remain simulation-only."
        )


def find_approval(approval_id):
    """Locate and load an approval record by its id."""
    path = APPROVALS_DIR / f"{approval_id}.json"

    if not path.exists():
        raise FileNotFoundError(f"Approval record not found: {path}")

    try:
        return path, load_json(path)
    except (json.JSONDecodeError, OSError) as exc:
        raise ValueError(
            f"Malformed approval record (invalid JSON): {path}"
        ) from exc


def validate_approval(approval):
    """
    The simulation may only proceed for an existing, explicitly APPROVED
    approval scoped to SEND_PROPOSAL. Nothing may bypass this.
    """
    missing = [
        field
        for field in REQUIRED_APPROVAL_FIELDS
        if not approval.get(field)
    ]

    if missing:
        raise ValueError(
            "Malformed approval record — missing fields: "
            + ", ".join(missing)
        )

    if approval.get("requested_action") != "SEND_PROPOSAL":
        raise RuntimeError(
            f"Wrong requested_action: {approval.get('requested_action')!r}. "
            "Only SEND_PROPOSAL approvals may be simulated-sent."
        )

    if approval.get("status") != "APPROVED":
        raise RuntimeError(
            f"Approval is not APPROVED: {approval.get('status')!r}. "
            "Explicit Hanif approval is required before any send."
        )

    if not approval.get("reviewer"):
        raise RuntimeError(
            "Approval record has no reviewer identity."
        )


def find_lead(lead_id):
    """Locate the single lead file for a lead id."""
    matches = list(LEADS_DIR.glob(f"{lead_id}-*.json"))

    if not matches:
        raise FileNotFoundError(f"Lead record not found for: {lead_id}")

    if len(matches) > 1:
        raise RuntimeError(
            f"Multiple lead records found for {lead_id}: {matches}"
        )

    path = matches[0]

    try:
        return path, load_json(path)
    except (json.JSONDecodeError, OSError) as exc:
        raise ValueError(
            f"Malformed lead record (invalid JSON): {path}"
        ) from exc


def guard_duplicate_send(lead, approval_id):
    """
    Fail closed on any duplicate or inconsistent state so that
    proposals_sent can never be incremented twice.

    * audit file already exists -> already committed -> refuse
    * lead already marked sent (without a committed audit) -> partial
      state from an interrupted run -> refuse + request reconciliation
    """
    audit_path = send_audit_path(approval_id)

    already_audited = audit_path.exists()
    lead_marked = (
        lead.get("status") == "sent"
        or lead.get("proposal_sent") is True
    )

    if already_audited:
        raise RuntimeError(
            f"Duplicate send blocked: {audit_path.name} already exists "
            "(this approval was already simulated-sent)."
        )

    if lead_marked:
        raise RuntimeError(
            "Duplicate send blocked: lead is already marked 'sent' but no "
            f"committed send audit ({audit_path.name}) exists. "
            "Inconsistent partial state detected — manual reconciliation "
            "is required before retry."
        )


def build_mutations(approval, lead, state, timestamp):
    """
    Build all three payloads in memory. No writes happen here.
    """
    new_lead = dict(lead)
    new_lead["status"] = "sent"
    new_lead["proposal_sent"] = True
    new_lead["simulated_send_at"] = timestamp
    new_lead["updated_at"] = timestamp
    # Preserve the lead's existing test_mode value exactly.
    # (Defaults to True only if the field is absent, so simulation
    # enforcement can never be silently weakened.)
    new_lead["test_mode"] = lead.get("test_mode", True)

    new_state = dict(state)
    new_state["proposals_sent"] = int(state.get("proposals_sent", 0)) + 1
    new_state["updated_at"] = timestamp

    audit_record = {
        "audit_id": f"send-audit-{approval['approval_id']}",
        "approval_id": approval["approval_id"],
        "lead_id": approval["lead_id"],
        "loop_id": approval.get("loop_id"),
        "client": approval.get("client", ""),
        "proposal_file": approval.get("proposal_file", ""),
        "event": SIM_EVENT,
        "stage": state.get("stage", ""),
        "source": "send_engine",
        "mode": "SIMULATION",
        "simulation": True,
        "external_communication": False,
        "created_at": timestamp,
        "notes": (
            "SIMULATION ONLY. No email, WhatsApp, Discord, HTTP request, "
            "or any other external communication was performed."
        ),
    }

    return new_lead, new_state, audit_record


def rollback_written(written):
    """Restore original bytes of any file already written this run."""
    failures = []

    for path, original_bytes in written:
        try:
            path.write_bytes(original_bytes)
        except OSError as exc:
            failures.append(f"{path}: {exc}")

    if failures:
        raise RuntimeError(
            "ROLLBACK FAILED — MANUAL RECONCILIATION REQUIRED for: "
            + "; ".join(failures)
        )


def send_proposal(approval_id):
    """Simulate sending an approved proposal. Simulation only. No writes
    occur unless every validation passes."""
    assert_simulation_only()

    # ---------------------------------------------------------------
    # PHASE 0 — READ + VALIDATE (no writes)
    # ---------------------------------------------------------------
    approval_path, approval = find_approval(approval_id)
    validate_approval(approval)

    lead_path, lead = find_lead(approval["lead_id"])
    guard_duplicate_send(lead, approval_id)

    if not STATE_FILE.exists():
        raise FileNotFoundError(f"State file not found: {STATE_FILE}")

    state = load_json(STATE_FILE)

    if approval.get("loop_id") != state.get("loop_id"):
        raise RuntimeError(
            "CROSS-LOOP SEND BLOCKED: approval "
            f"{approval.get('approval_id')} belongs to loop "
            f"{approval.get('loop_id')} but the live state is at loop "
            f"{state.get('loop_id')}. A proposal may only be sent within "
            "the loop that generated it."
        )

    if int(state.get("proposals_sent", 0)) + 1 > int(
        state.get("proposals_generated", 0)
    ):
        raise RuntimeError(
            "Counter invariant would be violated: "
            "proposals_sent must not exceed proposals_generated "
            f"({state.get('proposals_generated')})."
        )

    # Build everything in memory before touching disk.
    timestamp = now()
    new_lead, new_state, audit_record = build_mutations(
        approval,
        lead,
        state,
        timestamp,
    )

    # Capture originals for rollback.
    original_lead = lead_path.read_bytes()
    original_state = STATE_FILE.read_bytes()

    # ---------------------------------------------------------------
    # PHASES 1-3 — WRITE with rollback (audit file is the commit point)
    # ---------------------------------------------------------------
    written = []

    try:
        save_json_atomic(lead_path, new_lead)
        written.append((lead_path, original_lead))

        save_json_atomic(STATE_FILE, new_state)
        written.append((STATE_FILE, original_state))

        # Commit point: the audit record must exist for the send to count.
        save_json_atomic(send_audit_path(approval_id), audit_record)

    except Exception as exc:
        rollback_written(written)
        raise RuntimeError(
            f"SEND SIMULATION ABORTED — all writes rolled back. "
            f"Reason: {exc}"
        ) from exc

    # ---------------------------------------------------------------
    # REPORT
    # ---------------------------------------------------------------
    print()
    print("🏢 3M SOFTWARE HOUSE — SEND ENGINE (SIMULATION ONLY)")
    print()
    print(f"Approval:  {approval['approval_id']}")
    print(f"Lead:      {approval['lead_id']}")
    print(f"Client:    {approval.get('client', '')}")
    print(f"Loop:      {approval.get('loop_id')}")
    print()
    print("📨 SIMULATED SEND COMPLETE")
    print(f"   lead.status        = sent")
    print(f"   lead.proposal_sent = true")
    print(f"   state.proposals_sent = {new_state['proposals_sent']}")
    print(f"   audit event        = {SIM_EVENT}")
    print()
    print("🛑 SAFETY")
    print("   No email was sent.")
    print("   No WhatsApp message was sent.")
    print("   No Discord message was sent.")
    print("   No HTTP request was made.")
    print("   No external API was called.")
    print("   No client was contacted.")
    print("   simulation: true")
    print("   external_communication: false")
    print()
    print("Updated files:")
    print(f"   - {lead_path.relative_to(ROOT)}")
    print(f"   - {STATE_FILE.relative_to(ROOT)}")
    print(f"   - {send_audit_path(approval_id).relative_to(ROOT)}")
    print()
    print("✅ Approving this record does NOT authorize real sending.")
    print("   Action.SEND_PROPOSAL remains gated by the safety policy.")


def main():
    if len(sys.argv) != 2:
        print("Usage: python3 engine/send_engine.py <approval-id>")
        sys.exit(1)

    try:
        send_proposal(sys.argv[1])
    except Exception as exc:
        print(f"❌ SEND SIMULATION BLOCKED: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
