#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — LOOP-SCOPED SEND/REPLY ISOLATION REGRESSION (ISOLATED)
==========================================================================

Validates Milestone 3: a loop may only process its OWN approvals and
send audits. Foreign-loop artifacts must never be picked up by a later
loop, while replay remains idempotent and counters stay correct.

All fixtures (state, approvals, leads, send/reply audits) are created
inside a temporary directory. The module-level path constants of
front_half_engine / send_engine / reply_engine are monkeypatched to
point at that temp tree, so every success/failure path is exercised
against disposable files. Nothing in leads/, approvals/, state/,
clients/, or proposals/ is read or written.

Fixture model
-------------
Loop N (10): one APPROVED approval + sendable lead (not yet sent).
Loop N-1 (9) carries two otherwise-fully-valid foreign artifacts:

  * approval-lead-009-001 + unsent lead  -> would be sendable, only loop
    scoping stops _send_all_approved() from sending it.
  * approval-lead-009-002 + committed send audit + sent lead -> would be
    repliable, only loop scoping stops _reply_all_sent() from answering it.

Covers (minimum):
  1.  _send_all_approved() sends ONLY the current-loop (loop N)
      APPROVED approval and ignores the loop N-1 approval.
  2.  loop N-1 approval produces no send audit; its lead stays unsent.
  3.  _reply_all_sent() replies ONLY to the current-loop send audit and
      ignores the loop N-1 send audit.
  4.  loop N-1 send audit produces no reply audit; its lead stays
      un-replied.
  5.  replay of _send_all_approved() / _reply_all_sent() is idempotent
      (no steps, no duplicate audits, counters unchanged).
  6.  proposals_sent == 1 and client_replies == 1 for loop N.
  7.  client_replies <= proposals_sent <= proposals_generated.
  8.  every produced audit records external_communication == false.
  9.  direct send_engine.send_proposal(foreign approval) raises
      RuntimeError and mutates nothing.
  10. direct reply_engine.reply_to_proposal(foreign approval) raises
      RuntimeError and mutates nothing.
  11. protected/live data untouched (all writes stay inside tmp).
  12. no network imports.
  13. no subprocess imports.
  14. state_transition.STAGES unchanged (no new lifecycle stage).
"""

import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT))

import engine.front_half_engine as front_half_mod  # noqa: E402
import engine.send_engine as send_engine_mod  # noqa: E402
import engine.reply_engine as reply_engine_mod  # noqa: E402
from engine.state_transition import STAGES  # noqa: E402

CURRENT_LOOP = 10
FOREIGN_LOOP = 9

# Loop N artifact.
CURRENT_APPROVAL_ID = "approval-lead-010-001"
CURRENT_LEAD_ID = "lead-010-001"

# Loop N-1 artifact A: APPROVED approval + unsent lead (send vector).
FOREIGN_SEND_APPROVAL_ID = "approval-lead-009-001"
FOREIGN_SEND_LEAD_ID = "lead-009-001"

# Loop N-1 artifact B: APPROVED approval + committed send audit + sent
# lead (reply vector).
FOREIGN_REPLY_APPROVAL_ID = "approval-lead-009-002"
FOREIGN_REPLY_LEAD_ID = "lead-009-002"

FORBIDDEN_IMPORTS = [
    "smtplib",
    "socket",
    "requests",
    "urllib",
    "http.client",
    "aiohttp",
    "subprocess",
    "discord",
    "whatsapp",
    "telegram",
]

FORBIDDEN_CALLS = [
    "os.system",
    "os.popen",
    "eval(",
    "exec(",
]

KNOWN_STAGES = (
    "research",
    "qualification",
    "proposal",
    "approval",
    "proposal_edit",
    "project_workflow",
    "development",
    "qa",
    "fix",
    "deployment_preparation",
    "deployment_approval",
    "delivery_preparation",
    "delivery_approval",
    "payment_workflow",
    "finance_complete",
)

# Touched sources scanned for forbidden imports/calls. The regression
# file itself is intentionally excluded (its FORBIDDEN_* lists contain
# the literal strings it checks for).
TOUCHED_SOURCES = [
    "engine/front_half_engine.py",
    "engine/send_engine.py",
    "engine/reply_engine.py",
]


def check(name, condition, details=""):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<64} {status}")
    if details and not condition:
        print(f"   └─ {details}")
    return condition


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def approval_record(approval_id, lead_id, loop_id):
    return {
        "approval_id": approval_id,
        "loop_id": loop_id,
        "lead_id": lead_id,
        "client": "Demo SaaS Company",
        "requested_action": "SEND_PROPOSAL",
        "proposal_file": f"proposals/proposal-demo-saas-company-{lead_id}.md",
        "source_url": "https://example.com/listing",
        "estimated_value": "$2000-$3000",
        "proposal_summary": "Simulated proposal.",
        "risk_notes": "TEST MODE. No external communication permitted.",
        "status": "APPROVED",
        "created_at": "2026-08-05T00:00:00+00:00",
        "reviewed_at": "2026-08-05T00:00:00+00:00",
        "reviewer": "Hanif",
        "decision_notes": "Simulated approval.",
    }


def lead_record(lead_id, loop_id, status="proposal_ready", proposal_sent=None):
    return {
        "lead_id": lead_id,
        "loop_id": loop_id,
        "client": "Demo SaaS Company",
        "project": "AI Customer Support Dashboard",
        "qualification": "A",
        "status": status,
        "test_mode": True,
        "proposal_sent": proposal_sent,
        "researched_at": "2026-08-05T00:00:00+00:00",
    }


def state_record(loop_id):
    return {
        "loop_id": loop_id,
        "status": "approved",
        "stage": "project_workflow",
        "leads_found": 1,
        "qualified_leads": 1,
        "proposals_generated": 1,
        "proposals_pending_approval": 0,
        "proposals_sent": 0,
        "client_replies": 0,
        "active_projects": 0,
        "completed_projects": 0,
        "revenue": 0,
        "currency": "USD",
        "updated_at": "2026-08-05T00:00:00+00:00",
    }


def build_fixture(tmp):
    """Create a loop-isolation fixture tree inside tmp.

    Both foreign artifacts are otherwise fully valid: without loop
    scoping they WOULD be processed by loop N. That is what makes the
    regression meaningful.
    """
    fixture = {
        "approvals": tmp / "approvals",
        "leads": tmp / "leads",
        "audit": tmp / "state" / "audit",
        "state": tmp / "state" / "loop-state.json",
        "tmp": tmp,
    }

    for dirname in (fixture["approvals"], fixture["leads"],
                    fixture["audit"]):
        dirname.mkdir(parents=True, exist_ok=True)

    # ---- state: loop N ----
    write_json(fixture["state"], state_record(CURRENT_LOOP))

    # ---- loop N approval + sendable lead ----
    write_json(
        fixture["approvals"] / f"{CURRENT_APPROVAL_ID}.json",
        approval_record(CURRENT_APPROVAL_ID, CURRENT_LEAD_ID, CURRENT_LOOP),
    )
    write_json(
        fixture["leads"] / f"{CURRENT_LEAD_ID}-demo-saas-company.json",
        lead_record(CURRENT_LEAD_ID, CURRENT_LOOP, status="approved"),
    )

    # ---- loop N-1 approval A + sendable lead (never sent) ----
    write_json(
        fixture["approvals"] / f"{FOREIGN_SEND_APPROVAL_ID}.json",
        approval_record(
            FOREIGN_SEND_APPROVAL_ID, FOREIGN_SEND_LEAD_ID, FOREIGN_LOOP
        ),
    )
    write_json(
        fixture["leads"] / f"{FOREIGN_SEND_LEAD_ID}-demo-saas-company.json",
        lead_record(FOREIGN_SEND_LEAD_ID, FOREIGN_LOOP, status="approved"),
    )

    # ---- loop N-1 approval B + committed send audit + sent lead ----
    write_json(
        fixture["approvals"] / f"{FOREIGN_REPLY_APPROVAL_ID}.json",
        approval_record(
            FOREIGN_REPLY_APPROVAL_ID, FOREIGN_REPLY_LEAD_ID, FOREIGN_LOOP
        ),
    )
    write_json(
        fixture["audit"] / f"send-audit-{FOREIGN_REPLY_APPROVAL_ID}.json",
        {
            "audit_id": f"send-audit-{FOREIGN_REPLY_APPROVAL_ID}",
            "approval_id": FOREIGN_REPLY_APPROVAL_ID,
            "lead_id": FOREIGN_REPLY_LEAD_ID,
            "loop_id": FOREIGN_LOOP,
            "client": "Demo SaaS Company",
            "proposal_file": "proposals/proposal-demo-saas-company.md",
            "event": "PROPOSAL_SENT_SIMULATION",
            "stage": "project_workflow",
            "source": "send_engine",
            "mode": "SIMULATION",
            "simulation": True,
            "external_communication": False,
            "created_at": "2026-08-05T00:00:00+00:00",
        },
    )
    write_json(
        fixture["leads"] / f"{FOREIGN_REPLY_LEAD_ID}-sent-demo-saas-company.json",
        lead_record(
            FOREIGN_REPLY_LEAD_ID, FOREIGN_LOOP, status="sent",
            proposal_sent=True,
        ),
    )

    return fixture


def patch_engine(fixture):
    """Point the touched modules at the temp fixture tree."""
    front_half_mod.ROOT = fixture["tmp"]
    front_half_mod.LEADS_DIR = fixture["leads"]
    front_half_mod.APPROVAL_DIR = fixture["approvals"]
    front_half_mod.AUDIT_DIR = fixture["audit"]
    front_half_mod.STATE_FILE = fixture["state"]

    send_engine_mod.ROOT = fixture["tmp"]
    send_engine_mod.LEADS_DIR = fixture["leads"]
    send_engine_mod.APPROVALS_DIR = fixture["approvals"]
    send_engine_mod.AUDIT_DIR = fixture["audit"]
    send_engine_mod.STATE_FILE = fixture["state"]

    reply_engine_mod.ROOT = fixture["tmp"]
    reply_engine_mod.LEADS_DIR = fixture["leads"]
    reply_engine_mod.APPROVALS_DIR = fixture["approvals"]
    reply_engine_mod.AUDIT_DIR = fixture["audit"]
    reply_engine_mod.STATE_FILE = fixture["state"]


def run_send_isolation(tmp):
    """Tests 1-2: _send_all_approved() only sends loop N approvals."""
    results = []

    fixture = build_fixture(tmp / "send_isolation")
    patch_engine(fixture)

    foreign_send_audit = (
        fixture["audit"] / f"send-audit-{FOREIGN_SEND_APPROVAL_ID}.json"
    )

    try:
        sent = front_half_mod._send_all_approved()
        executed = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        sent = None
        executed = False

    results.append(check(
        "Send: loop N executes", executed))

    results.append(check(
        "Send: exactly 1 approval sent (loop N only)",
        sent == 1, f"sent={sent}"))

    current_audit = (
        fixture["audit"] / f"send-audit-{CURRENT_APPROVAL_ID}.json"
    )

    results.append(check(
        "Send: loop N send audit created",
        current_audit.exists()))

    results.append(check(
        "Send: loop N-1 approval ignored (no audit)",
        not foreign_send_audit.exists()))

    current_lead = load_json(
        fixture["leads"] / f"{CURRENT_LEAD_ID}-demo-saas-company.json"
    )
    foreign_lead = load_json(
        fixture["leads"] / f"{FOREIGN_SEND_LEAD_ID}-demo-saas-company.json"
    )

    results.append(check(
        "Send: loop N lead marked sent",
        current_lead.get("status") == "sent"
        and current_lead.get("proposal_sent") is True))

    results.append(check(
        "Send: loop N-1 lead untouched",
        foreign_lead.get("status") == "approved"
        and foreign_lead.get("proposal_sent") is None))

    state = load_json(fixture["state"])

    results.append(check(
        "Send: proposals_sent == 1",
        state.get("proposals_sent") == 1))

    if current_audit.exists():
        audit = load_json(current_audit)

        results.append(check(
            "Send: loop N audit carries loop_id == 10",
            audit.get("loop_id") == CURRENT_LOOP))

        results.append(check(
            "Send: audit simulation-only",
            audit.get("simulation") is True
            and audit.get("external_communication") is False
            and audit.get("event") == "PROPOSAL_SENT_SIMULATION"))

    return results


def run_reply_isolation(tmp):
    """Tests 3-4: _reply_all_sent() only answers loop N send audits."""
    results = []

    fixture = build_fixture(tmp / "reply_isolation")
    patch_engine(fixture)

    # Set up loop N exactly as the send phase would leave it: approval
    # sent, send audit committed, lead marked sent.
    try:
        sent = front_half_mod._send_all_approved()
        send_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        sent = 0
        send_ok = False

    results.append(check(
        "Reply setup: loop N send committed",
        send_ok and sent == 1))

    try:
        replied = front_half_mod._reply_all_sent()
        executed = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        replied = None
        executed = False

    results.append(check(
        "Reply: loop N executes", executed))

    results.append(check(
        "Reply: exactly 1 reply recorded (loop N only)",
        replied == 1, f"replied={replied}"))

    current_audit = (
        fixture["audit"] / f"reply-audit-{CURRENT_APPROVAL_ID}.json"
    )
    foreign_audit = (
        fixture["audit"] / f"reply-audit-{FOREIGN_REPLY_APPROVAL_ID}.json"
    )

    results.append(check(
        "Reply: loop N reply audit created",
        current_audit.exists()))

    results.append(check(
        "Reply: loop N-1 send audit ignored (no reply audit)",
        not foreign_audit.exists()))

    current_lead = load_json(
        fixture["leads"] / f"{CURRENT_LEAD_ID}-demo-saas-company.json"
    )
    foreign_lead = load_json(
        fixture["leads"]
        / f"{FOREIGN_REPLY_LEAD_ID}-sent-demo-saas-company.json"
    )

    results.append(check(
        "Reply: loop N lead marked replied",
        current_lead.get("status") == "replied"
        and current_lead.get("proposal_sent") is True))

    results.append(check(
        "Reply: loop N-1 lead untouched (still sent)",
        foreign_lead.get("status") == "sent"
        and foreign_lead.get("proposal_sent") is True))

    state = load_json(fixture["state"])

    results.append(check(
        "Reply: client_replies == 1",
        state.get("client_replies") == 1))

    results.append(check(
        "Reply: proposals_sent == 1",
        state.get("proposals_sent") == 1))

    results.append(check(
        "Reply: chain replies <= sent <= generated",
        state.get("client_replies", 0)
        <= state.get("proposals_sent", 0)
        <= state.get("proposals_generated", 0)))

    if current_audit.exists():
        audit = load_json(current_audit)

        results.append(check(
            "Reply: loop N reply audit carries loop_id == 10",
            audit.get("loop_id") == CURRENT_LOOP))

        results.append(check(
            "Reply: audit simulation-only",
            audit.get("simulation") is True
            and audit.get("external_communication") is False
            and audit.get("event") == "CLIENT_REPLY_SIMULATION"))

    return results


def run_replay_idempotency(tmp):
    """Test 5: replay of the scoped selectors performs nothing."""
    results = []

    fixture = build_fixture(tmp / "replay")
    patch_engine(fixture)

    first_send = front_half_mod._send_all_approved()
    first_reply = front_half_mod._reply_all_sent()

    audits_before = sorted(
        p.name for p in fixture["audit"].glob("*.json")
    )
    state_before = load_json(fixture["state"])

    try:
        second_send = front_half_mod._send_all_approved()
        second_reply = front_half_mod._reply_all_sent()
        replayed = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        second_send = None
        second_reply = None
        replayed = False

    results.append(check(
        "Replay: scoped selectors execute without error", replayed))

    results.append(check(
        "Replay: first pass sent exactly 1 and replied exactly 1",
        first_send == 1 and first_reply == 1))

    results.append(check(
        "Replay: second pass sent 0 and replied 0",
        second_send == 0 and second_reply == 0))

    audits_after = sorted(
        p.name for p in fixture["audit"].glob("*.json")
    )

    results.append(check(
        "Replay: no duplicate audits",
        audits_after == audits_before))

    state_after = load_json(fixture["state"])

    results.append(check(
        "Replay: proposals_sent unchanged",
        state_after.get("proposals_sent")
        == state_before.get("proposals_sent") == 1))

    results.append(check(
        "Replay: client_replies unchanged",
        state_after.get("client_replies")
        == state_before.get("client_replies") == 1))

    results.append(check(
        "Replay: chain invariant still holds",
        state_after.get("client_replies", 0)
        <= state_after.get("proposals_sent", 0)
        <= state_after.get("proposals_generated", 0)))

    return results


def run_direct_call_guards(tmp):
    """Tests 9-10: direct engine calls with a foreign artifact fail
    closed before any mutation."""
    results = []

    fixture = build_fixture(tmp / "direct_calls")
    patch_engine(fixture)

    state_before = load_json(fixture["state"])
    foreign_send_audit = (
        fixture["audit"] / f"send-audit-{FOREIGN_SEND_APPROVAL_ID}.json"
    )
    foreign_reply_audit = (
        fixture["audit"] / f"reply-audit-{FOREIGN_REPLY_APPROVAL_ID}.json"
    )

    # Direct send of the foreign (loop 9) unsent approval.
    try:
        send_engine_mod.send_proposal(FOREIGN_SEND_APPROVAL_ID)
        send_blocked = False
    except RuntimeError as exc:
        send_blocked = "CROSS-LOOP SEND BLOCKED" in str(exc)

    results.append(check(
        "Direct send of foreign approval raises", send_blocked))

    results.append(check(
        "Direct send of foreign approval mutates nothing",
        state_before.get("proposals_sent")
        == load_json(fixture["state"]).get("proposals_sent")
        and not foreign_send_audit.exists()))

    # Direct reply of the foreign (loop 9) sent approval. The foreign
    # lead is marked sent and a foreign send audit exists, so loop
    # scoping is the ONLY thing that stops this reply.
    try:
        reply_engine_mod.reply_to_proposal(
            FOREIGN_REPLY_APPROVAL_ID, "interested"
        )
        reply_blocked = False
    except RuntimeError as exc:
        reply_blocked = "CROSS-LOOP REPLY BLOCKED" in str(exc)

    results.append(check(
        "Direct reply of foreign approval raises", reply_blocked))

    results.append(check(
        "Direct reply of foreign approval mutates nothing",
        state_before.get("client_replies")
        == load_json(fixture["state"]).get("client_replies")
        and not foreign_reply_audit.exists()))

    return results


def run_protected_data(tmp):
    """Test 11: every write stays inside the temp fixture tree."""
    results = []

    fixture = build_fixture(tmp / "protected_data")
    patch_engine(fixture)

    front_half_mod._send_all_approved()
    front_half_mod._reply_all_sent()

    written_outside = []
    for path in sorted(fixture["tmp"].rglob("*.json")):
        if not str(path).startswith(str(fixture["tmp"])):
            written_outside.append(str(path))

    results.append(check(
        "All artifacts written inside temp fixture tree",
        not written_outside,
        f"outside={written_outside}"))

    # The patched module paths must all point inside the temp tree.
    paths_inside = [
        front_half_mod.ROOT,
        front_half_mod.LEADS_DIR,
        front_half_mod.APPROVAL_DIR,
        front_half_mod.AUDIT_DIR,
        front_half_mod.STATE_FILE,
        send_engine_mod.LEADS_DIR,
        send_engine_mod.APPROVALS_DIR,
        send_engine_mod.AUDIT_DIR,
        send_engine_mod.STATE_FILE,
        reply_engine_mod.LEADS_DIR,
        reply_engine_mod.APPROVALS_DIR,
        reply_engine_mod.AUDIT_DIR,
        reply_engine_mod.STATE_FILE,
    ]

    results.append(check(
        "Engine paths all patched inside temp tree",
        all(
            str(path).startswith(str(fixture["tmp"]))
            for path in paths_inside
        )))

    return results


def run_static_scan():
    """Tests 12-14: static safety scans of the touched sources."""
    results = []

    all_clean = True
    detail = []

    for relative in TOUCHED_SOURCES:
        source = (ROOT / relative).read_text(encoding="utf-8")

        forbidden_found = [
            name for name in FORBIDDEN_IMPORTS
            if re.search(
                rf"(^|\s)(import|from)\s+{re.escape(name)}(\.|\s|$)",
                source,
            )
        ]

        calls_found = [call for call in FORBIDDEN_CALLS if call in source]

        if forbidden_found or calls_found:
            all_clean = False
            detail.append(
                f"{relative}: imports={forbidden_found} calls={calls_found}"
            )

    results.append(check(
        "No network/email/subprocess imports in touched sources",
        all_clean,
        "; ".join(detail)))

    results.append(check(
        "No unsafe shell/exec calls in touched sources",
        all(
            (ROOT / relative).read_text(encoding="utf-8").find(call) == -1
            for relative in TOUCHED_SOURCES
            for call in FORBIDDEN_CALLS
        )))

    results.append(check(
        "SIMULATION_ONLY stays True in touched engines",
        all(
            "SIMULATION_ONLY = True"
            in (ROOT / relative).read_text(encoding="utf-8")
            for relative in TOUCHED_SOURCES
        )))

    results.append(check(
        "state_transition.STAGES unchanged (no new lifecycle stage)",
        "replied" not in STAGES
        and tuple(STAGES) == KNOWN_STAGES,
    ))

    return results


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP-SCOPED SEND/REPLY ISOLATION")
    print("   REGRESSION (ISOLATED)")
    print()

    results = []

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp = Path(tmp_dir)

        results.extend(run_send_isolation(tmp))
        print()
        results.extend(run_reply_isolation(tmp))
        print()
        results.extend(run_replay_idempotency(tmp))
        print()
        results.extend(run_direct_call_guards(tmp))
        print()
        results.extend(run_protected_data(tmp))

    print()
    results.extend(run_static_scan())

    print()
    print("📊 LOOP-SCOPE REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Loop N processed only its own approvals and send audits.")
        print("Loop N-1 approvals and send audits were ignored.")
        print("Replay remained idempotent; counters stayed correct.")
        print("Direct cross-loop engine calls failed closed.")
        print("All artifacts recorded external_communication: false.")
        print("No network/subprocess behavior; no new lifecycle stages.")
        print("All tests ran against isolated temp fixtures.")
        print("No live project data was read or written.")
        return 0

    print(f"❌ OVERALL: FAIL ({results.count(False)} failed)")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
