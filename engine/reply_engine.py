#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — SIMULATION-ONLY CLIENT REPLY ENGINE
=======================================================

Simulates a client replying to an already-sent proposal.

This module performs NO external communication of any kind:

  * no email
  * no WhatsApp
  * no Discord
  * no HTTP / network requests
  * no external APIs
  * no subprocess execution

It only writes LOCAL JSON records:

  * the lead file                      -> status: "replied", reply_type, replied_at
  * state/loop-state.json              -> client_replies: +1
  * state/audit/reply-audit-<approval_id>.json -> CLIENT_REPLY_SIMULATION event

Prerequisite chain (all validated BEFORE any write)
---------------------------------------------------
The reply consumes artifacts already produced by the SENT milestone:

  * an EXISTING approval record:
        requested_action == "SEND_PROPOSAL"
        status           == "APPROVED"
        reviewer         present
  * an EXISTING send audit:
        state/audit/send-audit-<approval_id>.json
        event == "PROPOSAL_SENT_SIMULATION"  (exact)
  * the lead:
        status == "sent"
        proposal_sent is True

Safety contract
---------------
* The audit event is CLIENT_REPLY_SIMULATION. It is intentionally NOT
  a real-execution reply event (plain or executed form), so
  real-execution sentinels in existing guards remain valid.
* No real client is contacted. A simulated reply is an internal record
  of an inbound event; it never performs outbound communication.
* Action.CONTACT_CLIENT / SEND_PROPOSAL remain gated by the safety policy.

Atomicity design (no partial state)
-----------------------------------
Same ordered, recoverable scheme as send_engine.py:

  Phase 0  READ + VALIDATE  : every check (approval, send audit, lead,
                             duplicate, counter invariant) happens BEFORE
                             any write.
  Phase 1  WRITE lead file  : atomic single-file replace (temp + os.replace)
  Phase 2  WRITE state file : atomic single-file replace
  Phase 3  WRITE audit file : atomic single-file replace (commit point)

  * Each individual write is atomic.
  * If any write in phases 1-3 raises, every already-written file is
    restored to its original bytes (best-effort rollback).
  * The reply-audit file is the commit marker: its existence is checked
    by the duplicate guard, so client_replies can never increment twice.

Residual risk (documented honestly)
-----------------------------------
A hard process kill (SIGKILL / power loss) between phases 1/2 and phase 3
cannot run the rollback. In that window the lead (and possibly state) may
show "replied" with no audit record. On retry, the duplicate guard FAILS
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

# Simulated reply audit event name.
# Deliberately distinct from the real-execution reply event variants
# so real-execution sentinels in existing guards stay valid.
SIM_EVENT = "CLIENT_REPLY_SIMULATION"

ALLOWED_REPLY_TYPES = ("interested", "not_interested")

REQUIRED_APPROVAL_FIELDS = (
    "approval_id",
    "lead_id",
    "requested_action",
    "status",
)

SEND_AUDIT_EXPECTED_EVENT = "PROPOSAL_SENT_SIMULATION"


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


def reply_audit_path(approval_id):
    return AUDIT_DIR / f"reply-audit-{approval_id}.json"


def assert_simulation_only():
    """Fail closed unless the engine is explicitly in simulation mode."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: reply engine must remain simulation-only."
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
    The reply may only be recorded for an existing, explicitly APPROVED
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
            "Only SEND_PROPOSAL approvals may receive a simulated reply."
        )

    if approval.get("status") != "APPROVED":
        raise RuntimeError(
            f"Approval is not APPROVED: {approval.get('status')!r}. "
            "A reply may only follow an explicitly approved send."
        )

    if not approval.get("reviewer"):
        raise RuntimeError(
            "Approval record has no reviewer identity."
        )


def find_send_audit(approval_id):
    """
    The reply may only be recorded after the proposal was actually
    simulated-sent. The send audit is the proof of that send.
    """
    path = send_audit_path(approval_id)

    if not path.exists():
        raise FileNotFoundError(
            f"Send audit not found: {path}. "
            "A reply may only follow a simulated send."
        )

    try:
        record = load_json(path)
    except (json.JSONDecodeError, OSError) as exc:
        raise ValueError(
            f"Malformed send audit (invalid JSON): {path}"
        ) from exc

    if record.get("event") != SEND_AUDIT_EXPECTED_EVENT:
        raise RuntimeError(
            f"Send audit event is not {SEND_AUDIT_EXPECTED_EVENT!r}: "
            f"{record.get('event')!r}. "
            "Only a simulated send may be answered by a simulated reply."
        )

    return path, record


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


def validate_lead_sent(lead):
    """
    The reply may only be recorded for a lead that was sent and whose
    proposal_sent flag is durable and true.
    """
    if lead.get("status") != "sent":
        raise RuntimeError(
            f"Lead is not in 'sent' state: {lead.get('status')!r}. "
            "A reply may only follow a sent proposal."
        )

    if lead.get("proposal_sent") is not True:
        raise RuntimeError(
            "Lead has no durable proposal_sent flag. "
            "A reply may only follow a simulated send."
        )


def guard_duplicate_reply(lead, approval_id):
    """
    Fail closed on any duplicate or inconsistent state so that
    client_replies can never be incremented twice.

    * reply audit file already exists -> already committed -> refuse
    * lead already marked replied (without a committed audit) -> partial
      state from an interrupted run -> refuse + request reconciliation
    """
    audit_path = reply_audit_path(approval_id)

    already_audited = audit_path.exists()
    lead_marked = (
        lead.get("status") == "replied"
        or bool(lead.get("replied_at"))
    )

    if already_audited:
        raise RuntimeError(
            f"Duplicate reply blocked: {audit_path.name} already exists "
            "(this approval was already replied to)."
        )

    if lead_marked:
        raise RuntimeError(
            "Duplicate reply blocked: lead is already marked 'replied' but "
            f"no committed reply audit ({audit_path.name}) exists. "
            "Inconsistent partial state detected — manual reconciliation "
            "is required before retry."
        )


def build_mutations(approval, lead, state, reply_type, timestamp):
    """
    Build all three payloads in memory. No writes happen here.
    """
    new_lead = dict(lead)
    new_lead["status"] = "replied"
    new_lead["reply_type"] = reply_type
    new_lead["replied_at"] = timestamp
    new_lead["updated_at"] = timestamp
    # proposal_sent remains the durable historical sent marker — never unset.
    # (Guaranteed True by validate_lead_sent before build_mutations runs.)
    # test_mode remains exactly unchanged.
    new_lead["proposal_sent"] = True

    new_state = dict(state)
    new_state["client_replies"] = int(state.get("client_replies", 0)) + 1
    new_state["updated_at"] = timestamp

    audit_record = {
        "audit_id": f"reply-audit-{approval['approval_id']}",
        "approval_id": approval["approval_id"],
        "lead_id": approval["lead_id"],
        "loop_id": approval.get("loop_id"),
        "client": approval.get("client", ""),
        "proposal_file": approval.get("proposal_file", ""),
        "send_audit_id": f"send-audit-{approval['approval_id']}",
        "event": SIM_EVENT,
        "reply_type": reply_type,
        "stage": state.get("stage", ""),
        "source": "reply_engine",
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


def reply_to_proposal(approval_id, reply_type="interested"):
    """
    Simulate a client reply to a sent proposal. Simulation only. No writes
    occur unless every validation passes.

    Returns (new_lead, new_state, audit_record) on success.
    """
    assert_simulation_only()

    if reply_type not in ALLOWED_REPLY_TYPES:
        raise ValueError(
            f"Invalid reply_type: {reply_type!r}. "
            f"Allowed: {', '.join(ALLOWED_REPLY_TYPES)}."
        )

    # ---------------------------------------------------------------
    # PHASE 0 — READ + VALIDATE (no writes)
    # ---------------------------------------------------------------
    approval_path, approval = find_approval(approval_id)
    validate_approval(approval)

    find_send_audit(approval_id)

    lead_path, lead = find_lead(approval["lead_id"])
    # Duplicate/reconciliation checks run first so an already-replied lead
    # reports the manual-reconciliation diagnostic rather than a generic
    # not-sent error. All checks still run before any write.
    guard_duplicate_reply(lead, approval_id)
    validate_lead_sent(lead)

    if not STATE_FILE.exists():
        raise FileNotFoundError(f"State file not found: {STATE_FILE}")

    state = load_json(STATE_FILE)

    if approval.get("loop_id") != state.get("loop_id"):
        raise RuntimeError(
            "CROSS-LOOP REPLY BLOCKED: approval "
            f"{approval.get('approval_id')} belongs to loop "
            f"{approval.get('loop_id')} but the live state is at loop "
            f"{state.get('loop_id')}. A reply may only be recorded within "
            "the loop that sent the proposal."
        )

    if int(state.get("client_replies", 0)) + 1 > int(
        state.get("proposals_sent", 0)
    ):
        raise RuntimeError(
            "Counter invariant would be violated: "
            "client_replies must not exceed proposals_sent "
            f"({state.get('proposals_sent')})."
        )

    if int(state.get("proposals_sent", 0)) > int(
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
        reply_type,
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

        # Commit point: the reply audit record must exist for the
        # reply to count.
        save_json_atomic(reply_audit_path(approval_id), audit_record)

    except Exception as exc:
        rollback_written(written)
        raise RuntimeError(
            f"REPLY SIMULATION ABORTED — all writes rolled back. "
            f"Reason: {exc}"
        ) from exc

    # ---------------------------------------------------------------
    # REPORT
    # ---------------------------------------------------------------
    print()
    print("🏢 3M SOFTWARE HOUSE — REPLY ENGINE (SIMULATION ONLY)")
    print()
    print(f"Approval:  {approval['approval_id']}")
    print(f"Lead:      {approval['lead_id']}")
    print(f"Client:    {approval.get('client', '')}")
    print(f"Loop:      {approval.get('loop_id')}")
    print(f"Reply:     {reply_type}")
    print()
    print("📨 SIMULATED CLIENT REPLY COMPLETE")
    print(f"   lead.status         = replied")
    print(f"   lead.reply_type     = {reply_type}")
    print(f"   lead.proposal_sent  = true (unchanged)")
    print(f"   state.client_replies = {new_state['client_replies']}")
    print(f"   audit event         = {SIM_EVENT}")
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
    print(f"   - {reply_audit_path(approval_id).relative_to(ROOT)}")
    print()
    print("✅ Recording this reply does NOT authorize real communication.")
    print("   Action.CONTACT_CLIENT remains gated by the safety policy.")

    return new_lead, new_state, audit_record


def main():
    if len(sys.argv) < 2 or len(sys.argv) > 3:
        print(
            "Usage: python3 engine/reply_engine.py "
            "<approval-id> [reply_type]"
        )
        print()
        print("Allowed reply_type: interested | not_interested")
        print("Default: interested")
        sys.exit(1)

    approval_id = sys.argv[1]
    reply_type = sys.argv[2] if len(sys.argv) > 2 else "interested"

    try:
        reply_to_proposal(approval_id, reply_type)
    except Exception as exc:
        print(f"❌ REPLY SIMULATION BLOCKED: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
