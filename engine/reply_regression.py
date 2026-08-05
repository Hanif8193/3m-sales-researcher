#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — REPLY ENGINE REGRESSION (ISOLATED)
======================================================

Validates engine/reply_engine.py WITHOUT touching any live project data.

Strategy
--------
All fixtures (approval, lead, send audit, state) are created inside a
temporary directory. The engine's module-level path constants are
monkeypatched to point at that temp tree, so every success/failure path
is exercised against disposable files. Nothing in leads/, approvals/,
state/, or clients/ is read or written.

Covers (minimum):
  1.  success: sent -> replied, client_replies increments exactly once
  2.  audit:   event == CLIENT_REPLY_SIMULATION, simulation == true,
               external_communication == false
  3.  missing approval        -> blocked
  4.  unapproved approval     -> blocked
  5.  missing send audit      -> blocked
  6.  wrong send audit event  -> blocked
  7.  lead not sent           -> blocked
  8.  proposal_sent != true   -> blocked
  9.  duplicate reply         -> blocked
  10. invariant replies <= sent <= generated
  11. static no-network scan (no smtplib/socket/requests/urllib/http/
      subprocess/discord/whatsapp/telegram)
  12. no CLIENT_REPLY / CLIENT_REPLY_EXECUTED real events
  13. state_transition.STAGES unchanged (no new lifecycle stage)
"""

import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT))

import engine.reply_engine as reply_engine  # noqa: E402
from engine.state_transition import STAGES  # noqa: E402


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


def check(name, condition, details=""):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<52} {status}")
    if details and not condition:
        print(f"   └─ {details}")
    return condition


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def build_fixture(tmp):
    """Create a standard valid fixture tree inside tmp.

    Returns dict of paths.
    """
    fixture = {
        "approvals": tmp / "approvals",
        "leads": tmp / "leads",
        "audit": tmp / "state" / "audit",
        "state": tmp / "state" / "loop-state.json",
    }

    write_json(
        fixture["approvals"] / "approval-test-001.json",
        {
            "approval_id": "approval-test-001",
            "loop_id": 8,
            "lead_id": "lead-test-001",
            "client": "Demo SaaS Company",
            "requested_action": "SEND_PROPOSAL",
            "proposal_file": "proposals/proposal-demo-saas-company-lead-008-001.md",
            "status": "APPROVED",
            "reviewer": "Hanif",
            "decision_notes": "Simulated approval.",
        },
    )

    write_json(
        fixture["leads"] / "lead-test-001-demo-saas-company.json",
        {
            "lead_id": "lead-test-001",
            "client": "Demo SaaS Company",
            "status": "sent",
            "proposal_sent": True,
            "test_mode": True,
            "loop_id": 8,
        },
    )

    write_json(
        fixture["audit"] / "send-audit-approval-test-001.json",
        {
            "audit_id": "send-audit-approval-test-001",
            "approval_id": "approval-test-001",
            "lead_id": "lead-test-001",
            "loop_id": 8,
            "event": "PROPOSAL_SENT_SIMULATION",
            "mode": "SIMULATION",
            "simulation": True,
            "external_communication": False,
        },
    )

    write_json(
        fixture["state"],
        {
            "loop_id": 8,
            "stage": "research",
            "status": "ready",
            "proposals_generated": 1,
            "proposals_sent": 1,
            "client_replies": 0,
        },
    )

    return fixture


def patch_engine(fixture):
    """Point reply_engine module constants at the temp fixture tree."""
    reply_engine.APPROVALS_DIR = fixture["approvals"]
    reply_engine.LEADS_DIR = fixture["leads"]
    reply_engine.AUDIT_DIR = fixture["audit"]
    reply_engine.STATE_FILE = fixture["state"]
    reply_engine.ROOT = fixture["state"].parent.parent


def run_success_case(tmp):
    """Test 1-2: successful simulation + audit contents."""
    fixture = build_fixture(tmp)
    patch_engine(fixture)

    results = []

    try:
        reply_engine.reply_to_proposal("approval-test-001", "interested")
        succeeded = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        succeeded = False

    results.append(check(
        "Success: reply_to_proposal executes", succeeded
    ))

    lead = json.loads(
        (fixture["leads"] / "lead-test-001-demo-saas-company.json").read_text()
    )
    state = json.loads(fixture["state"].read_text())
    audit_path = fixture["audit"] / "reply-audit-approval-test-001.json"

    results.append(check(
        "Lead status becomes replied", lead.get("status") == "replied"
    ))

    results.append(check(
        "Reply type recorded", lead.get("reply_type") == "interested"
    ))

    results.append(check(
        "Replied_at recorded", bool(lead.get("replied_at"))
    ))

    results.append(check(
        "proposal_sent remains true",
        lead.get("proposal_sent") is True,
    ))

    results.append(check(
        "test_mode preserved", lead.get("test_mode") is True,
    ))

    results.append(check(
        "client_replies increments exactly once",
        state.get("client_replies") == 1,
    ))

    results.append(check(
        "proposals_sent unchanged", state.get("proposals_sent") == 1,
    ))

    results.append(check(
        "proposals_generated unchanged",
        state.get("proposals_generated") == 1,
    ))

    results.append(check(
        "Reply audit created", audit_path.exists(),
    ))

    audit = json.loads(audit_path.read_text())

    results.append(check(
        "Audit event is CLIENT_REPLY_SIMULATION",
        audit.get("event") == "CLIENT_REPLY_SIMULATION",
    ))

    results.append(check(
        "Audit simulation == true",
        audit.get("simulation") is True,
    ))

    results.append(check(
        "Audit external_communication == false",
        audit.get("external_communication") is False,
    ))

    results.append(check(
        "Audit send_audit_id links send audit",
        audit.get("send_audit_id") == "send-audit-approval-test-001",
    ))

    results.append(check(
        "Audit approval_id / lead_id / loop_id present",
        audit.get("approval_id") == "approval-test-001"
        and audit.get("lead_id") == "lead-test-001"
        and audit.get("loop_id") == 8,
    ))

    results.append(check(
        "Invariant replies <= sent <= generated",
        state.get("client_replies", 0) <= state.get("proposals_sent", 0)
        <= state.get("proposals_generated", 0),
    ))

    # No real-reply events in the produced audit.
    raw_audit = audit_path.read_text()
    results.append(check(
        "No real CLIENT_REPLY event in audit",
        '"CLIENT_REPLY"' not in raw_audit
        and '"CLIENT_REPLY_EXECUTED"' not in raw_audit,
    ))

    # Duplicate test (Test 9) — second invocation must block and not
    # increment the counter.
    before = json.loads(fixture["state"].read_text())["client_replies"]

    try:
        reply_engine.reply_to_proposal("approval-test-001", "interested")
        duplicate_blocked = False
    except RuntimeError:
        duplicate_blocked = True

    results.append(check(
        "Duplicate reply blocked", duplicate_blocked,
    ))

    after = json.loads(fixture["state"].read_text())["client_replies"]
    results.append(check(
        "client_replies did not increment on duplicate",
        after == before,
    ))

    audits = sorted(fixture["audit"].glob("reply-audit-*.json"))
    results.append(check(
        "No second reply audit created", len(audits) == 1,
    ))

    return results


def run_blocked_cases(tmp):
    """Tests 3-8: each invalid condition must fail closed with no mutation."""
    results = []

    scenarios = [
        ("missing approval", lambda f: (
            (f["approvals"] / "approval-test-001.json").unlink()
        )),
        ("unapproved approval", lambda f: write_json(
            f["approvals"] / "approval-test-001.json",
            {
                "approval_id": "approval-test-001",
                "lead_id": "lead-test-001",
                "requested_action": "SEND_PROPOSAL",
                "status": "PENDING_APPROVAL",
                "reviewer": "Hanif",
            },
        )),
        ("missing send audit", lambda f: (
            (f["audit"] / "send-audit-approval-test-001.json").unlink()
        )),
        ("wrong send audit event", lambda f: write_json(
            f["audit"] / "send-audit-approval-test-001.json",
            {
                "audit_id": "send-audit-approval-test-001",
                "event": "PROPOSAL_SENT",
                "simulation": True,
                "external_communication": False,
            },
        )),
        ("lead not sent", lambda f: write_json(
            f["leads"] / "lead-test-001-demo-saas-company.json",
            {
                "lead_id": "lead-test-001",
                "status": "new",
                "proposal_sent": True,
                "test_mode": True,
            },
        )),
        ("proposal_sent != true", lambda f: write_json(
            f["leads"] / "lead-test-001-demo-saas-company.json",
            {
                "lead_id": "lead-test-001",
                "status": "sent",
                "proposal_sent": False,
                "test_mode": True,
            },
        )),
    ]

    for name, mutate in scenarios:
        fixture = build_fixture(tmp / name.replace(" ", "_"))
        mutate(fixture)
        patch_engine(fixture)

        try:
            reply_engine.reply_to_proposal("approval-test-001", "interested")
            blocked = False
        except (FileNotFoundError, RuntimeError, ValueError):
            blocked = True

        results.append(check(
            f"{name} blocked", blocked,
        ))

        # No reply audit may have been produced.
        audits = list(fixture["audit"].glob("reply-audit-*.json"))
        results.append(check(
            f"{name} leaves no reply audit", len(audits) == 0,
        ))

    return results


def run_invariant_case(tmp):
    """Test 10: counter invariant violated -> blocked."""
    fixture = build_fixture(tmp / "invariant_violation")
    # client_replies already at proposals_sent (1) -> +1 would exceed.
    write_json(
        fixture["state"],
        {
            "loop_id": 8,
            "stage": "research",
            "status": "ready",
            "proposals_generated": 1,
            "proposals_sent": 1,
            "client_replies": 1,
        },
    )
    patch_engine(fixture)

    try:
        reply_engine.reply_to_proposal("approval-test-001", "interested")
        blocked = False
    except RuntimeError:
        blocked = True

    return [check(
        "Counter invariant violation blocked", blocked,
    )]


def run_static_scan():
    """Tests 11-13: static safety scans of the engine source."""
    source = (ROOT / "engine" / "reply_engine.py").read_text(
        encoding="utf-8"
    )

    results = []

    forbidden_found = [
        name for name in FORBIDDEN_IMPORTS
        if re.search(rf"(^|\s)(import|from)\s+{re.escape(name)}(\.|\s|$)",
                     source)
    ]

    results.append(check(
        "No network/email/subprocess imports in source",
        not forbidden_found,
        f"found: {forbidden_found}",
    ))

    call_found = [c for c in FORBIDDEN_CALLS if c in source]
    results.append(check(
        "No unsafe shell/exec calls in source",
        not call_found,
        f"found: {call_found}",
    ))

    results.append(check(
        "SIMULATION_ONLY stays True",
        "SIMULATION_ONLY = True" in source,
    ))

    results.append(check(
        "SIM_EVENT is exactly CLIENT_REPLY_SIMULATION",
        'SIM_EVENT = "CLIENT_REPLY_SIMULATION"' in source,
    ))

    results.append(check(
        "No real CLIENT_REPLY event string emitted",
        '"CLIENT_REPLY"' not in source.replace(
            '"CLIENT_REPLY_SIMULATION"', ""
        )
        and '"CLIENT_REPLY_EXECUTED"' not in source,
    ))

    results.append(check(
        "No SEND_PROPOSAL_EXECUTED emitted",
        '"SEND_PROPOSAL_EXECUTED"' not in source,
    ))

    results.append(check(
        "state_transition.STAGES unchanged (no 'replied' stage)",
        "replied" not in STAGES
        and tuple(STAGES) == KNOWN_STAGES,
    ))

    return results


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — REPLY ENGINE REGRESSION (ISOLATED)")
    print()

    results = []

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp = Path(tmp_dir)

        results.extend(run_success_case(tmp))
        print()
        results.extend(run_blocked_cases(tmp))
        print()
        results.extend(run_invariant_case(tmp))
        print()
        results.extend(run_static_scan())

    print()
    print("📊 REPLY REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("All reply-engine safety and correctness checks passed.")
        print("All tests ran against isolated temp fixtures.")
        print("No live project data was read or written.")
        return 0

    print(f"❌ OVERALL: FAIL ({results.count(False)} failed)")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
