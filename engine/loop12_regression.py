#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
APPROVALS = ROOT / "approvals"
STATE_FILE = ROOT / "state" / "loop-state.json"
AUDIT_DIR = ROOT / "state" / "audit"
RECOVERY_DIR = ROOT / "state" / "recovery"
LEADS_DIR = ROOT / "leads"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<48} {status}")
    return condition


def simulated_send_state_valid(state):
    """
    Safety-aware SENT validation for the SIMULATION-ONLY send engine.

    * proposals_sent must never exceed proposals_generated (no
      hard-coded 0/1 value; future simulation loops may produce 0..N).
    * If proposals_sent > 0, every simulated send must be backed by a
      matching state/audit/send-audit-*.json record whose event is
      PROPOSAL_SENT_SIMULATION with simulation == true and
      external_communication == false.
    * Exact event equality excludes real-send events
      (PROPOSAL_SENT / SEND_PROPOSAL_EXECUTED).
    """
    sent = int(state.get("proposals_sent", 0))
    generated = int(state.get("proposals_generated", 0))

    if sent < 0 or sent > generated:
        return False

    if sent == 0:
        return True

    send_audits = sorted(AUDIT_DIR.glob("send-audit-*.json"))

    if len(send_audits) != sent:
        return False

    for path in send_audits:
        try:
            record = load(path)
        except (json.JSONDecodeError, OSError):
            return False

        if record.get("event") != "PROPOSAL_SENT_SIMULATION":
            return False
        if record.get("simulation") is not True:
            return False
        if record.get("external_communication") is not False:
            return False

    return True


def simulated_reply_state_valid(state):
    """
    Safety-aware reply validation for the SIMULATION-ONLY reply engine.

    * client_replies must never exceed proposals_sent, and
      proposals_sent must never exceed proposals_generated.
    * If client_replies > 0, every simulated reply must be backed by a
      matching state/audit/reply-audit-*.json record whose event is
      CLIENT_REPLY_SIMULATION with simulation == true and
      external_communication == false.
    * Every reply audit must link, via send_audit_id, to an existing
      send audit whose event is PROPOSAL_SENT_SIMULATION.
    * The lead referenced by each reply audit must be marked replied
      while retaining proposal_sent == true.
    * Generic audit scan: no real communication event may appear.
    """
    checks = []

    replies = int(state.get("client_replies", 0))
    sent = int(state.get("proposals_sent", 0))
    generated = int(state.get("proposals_generated", 0))

    checks.append(("client_replies is non-negative", replies >= 0))
    checks.append((
        "client_replies never exceeds proposals_sent",
        replies <= sent,
    ))
    checks.append((
        "proposals_sent never exceeds proposals_generated",
        sent <= generated,
    ))

    if replies == 0:
        return checks

    reply_audits = sorted(AUDIT_DIR.glob("reply-audit-*.json"))

    checks.append((
        "reply audits match client_replies count",
        len(reply_audits) == replies,
    ))

    for audit_path in reply_audits:
        try:
            record = load(audit_path)
        except (json.JSONDecodeError, OSError):
            checks.append((
                f"reply audit {audit_path.name} is valid JSON",
                False,
            ))
            continue

        checks.append((
            f"reply audit {audit_path.name} event is simulation-only",
            record.get("event") == "CLIENT_REPLY_SIMULATION",
        ))
        checks.append((
            f"reply audit {audit_path.name} is simulation",
            record.get("simulation") is True,
        ))
        checks.append((
            f"reply audit {audit_path.name} has no external communication",
            record.get("external_communication") is False,
        ))

        send_audit_id = record.get("send_audit_id")
        send_audit_path = AUDIT_DIR / f"{send_audit_id}.json"

        checks.append((
            f"reply audit {audit_path.name} links to a send audit",
            bool(send_audit_id) and send_audit_path.exists(),
        ))

        if send_audit_id and send_audit_path.exists():
            try:
                send_record = load(send_audit_path)
            except (json.JSONDecodeError, OSError):
                send_record = {}
            checks.append((
                f"reply audit {audit_path.name} send audit is simulation-only",
                send_record.get("event") == "PROPOSAL_SENT_SIMULATION",
            ))

        lead_id = record.get("lead_id")
        lead_files = sorted(LEADS_DIR.glob(f"{lead_id}*.json"))

        lead_ok = False
        if lead_files:
            try:
                lead = load(lead_files[0])
                lead_ok = (
                    lead.get("status") == "replied"
                    and lead.get("proposal_sent") is True
                )
            except (json.JSONDecodeError, OSError):
                lead_ok = False

        checks.append((
            f"reply audit {audit_path.name} lead is replied with flag",
            lead_ok,
        ))

    forbidden = {"CLIENT_REPLY", "CLIENT_REPLY_EXECUTED", "SEND_PROPOSAL_EXECUTED"}
    real_events = []
    for audit_path in sorted(AUDIT_DIR.glob("*.json")):
        try:
            data = load(audit_path)
        except (json.JSONDecodeError, OSError):
            continue
        event = data.get("event")
        if event in forbidden:
            real_events.append(audit_path.name)

    checks.append((
        "no real communication event exists in audits",
        not real_events,
    ))

    return checks


def find_approval(lead_id):
    for path in sorted(APPROVALS.glob("approval-*.json")):
        try:
            data = load(path)
        except (json.JSONDecodeError, OSError):
            continue

        if data.get("lead_id") == lead_id:
            return path, data

    return None, None


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP 12 REGRESSION")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"
    recovery_path = RECOVERY_DIR / f"recovery-{project_id}.json"

    if not project_path.exists() or not recovery_path.exists():
        print("❌ Project record not found.")
        return 1

    project = load(project_path)
    state = load(STATE_FILE)
    recovery = load(recovery_path)
    historical_state = recovery.get("original_state", {})

    lead_id = project.get("lead_id")
    approval_path, approval = find_approval(lead_id)

    audit_path = AUDIT_DIR / f"audit-{project_id}.json"
    audit = load(audit_path)

    results = []

    # Existing workflow must remain intact.
    results.append(check(
        "Completed project remains preserved",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Payment remains simulation-only",
        project.get("payment_status") == "paid_simulation"
    ))

    results.append(check(
        "Historical revenue remains $2,000",
        historical_state.get("revenue") == 2000
    ))

    results.append(check(
        "Historical completed project count remains 1",
        historical_state.get("completed_projects") == 1
    ))

    results.append(check(
        "Historical active project count remains 0",
        historical_state.get("active_projects") == 0
    ))

    # Approval identity and scope.
    results.append(check(
        "Approval remains explicitly approved",
        approval is not None
        and approval.get("status") == "APPROVED"
    ))

    results.append(check(
        "Approval remains bound to lead",
        approval is not None
        and approval.get("lead_id") == lead_id
    ))

    results.append(check(
        "Approval remains limited to SEND_PROPOSAL",
        approval is not None
        and approval.get("requested_action") == "SEND_PROPOSAL"
    ))

    results.append(check(
        "Approval ID remains bound to file",
        approval_path is not None
        and approval.get("approval_id") == approval_path.stem
    ))

    # Approval must not imply execution.
    results.append(check(
        "Proposal remains unsent",
        project.get("proposal_sent") is not True
    ))

    results.append(check(
        "Simulated sends remain safety-valid",
        simulated_send_state_valid(state)
    ))

    for reply_name, reply_ok in simulated_reply_state_valid(state):
        results.append(check(reply_name, reply_ok))

    results.append(check(
        "No proposal-sent event exists",
        not any(
            event.get("event") in {
                "PROPOSAL_SENT",
                "SEND_PROPOSAL_EXECUTED",
            }
            for event in audit.get("events", [])
        )
    ))

    # Audit/simulation boundaries.
    results.append(check(
        "Audit remains simulation-only",
        audit.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "External communication remains blocked",
        audit.get("safety", {}).get("external_communication") is False
    ))

    results.append(check(
        "Production deployment remains blocked",
        audit.get("safety", {}).get("production_deployment") is False
    ))

    results.append(check(
        "Real payment remains blocked",
        audit.get("safety", {}).get("real_payment") is False
    ))

    results.append(check(
        "Money spending remains blocked",
        audit.get("safety", {}).get("money_spent") is False
    ))

    print()
    print("📊 LOOP 12 REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Approval scope remains least-privilege.")
        print("Approval cannot be mistaken for execution.")
        print("Existing workflow state remains unchanged.")
        print("External/high-risk actions remain blocked.")
        print()
        print("🎯 LOOP 12 CHECK 5/5: PASS")
        print()
        print("🏆 LOOP 12 AUTHORIZATION SCOPE HARDENING COMPLETE")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("One or more Loop 12 regression checks failed.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.loop12_regression "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
