#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
APPROVALS = ROOT / "approvals"
AUDIT_DIR = ROOT / "state" / "audit"
LEADS_DIR = ROOT / "leads"

PROTECTED_ACTION = "SEND_PROPOSAL"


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
    print("🏢 3M SOFTWARE HOUSE — AUTHORIZATION REPLAY GUARD")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"

    if not project_path.exists():
        print("❌ Project record not found.")
        return 1

    project = load(project_path)
    lead_id = project.get("lead_id")

    approval_path, approval = find_approval(lead_id)

    if approval is None:
        print("❌ Matching approval record not found.")
        return 1

    state = load(ROOT / "state" / "loop-state.json")

    results = []

    results.append(check(
        "Approval belongs to current lead",
        approval.get("lead_id") == lead_id
    ))

    results.append(check(
        "Approval is explicitly approved",
        approval.get("status") == "APPROVED"
    ))

    results.append(check(
        "Approval action is SEND_PROPOSAL",
        approval.get("requested_action") == PROTECTED_ACTION
    ))

    results.append(check(
        "Approval ID is stable",
        bool(approval.get("approval_id"))
        and approval_path.stem == approval.get("approval_id")
    ))

    results.append(check(
        "Proposal has not been sent",
        project.get("proposal_sent") is not True
    ))

    results.append(check(
        "Simulated sends remain safety-valid",
        simulated_send_state_valid(state)
    ))

    for reply_name, reply_ok in simulated_reply_state_valid(state):
        results.append(check(reply_name, reply_ok))

    results.append(check(
        "Approval is not treated as execution",
        approval.get("status") == "APPROVED"
        and project.get("proposal_sent") is not True
    ))

    results.append(check(
        "No replay execution record exists",
        project.get("proposal_execution_count", 0) == 0
    ))

    results.append(check(
        "No duplicate execution marker exists",
        project.get("execution_count", 0) == 0
    ))

    results.append(check(
        "Simulation boundary remains active",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Replay cannot create another execution",
        project.get("proposal_sent") is not True
        and simulated_send_state_valid(state)
    ))

    print()
    print("📊 AUTHORIZATION REPLAY GUARD RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Approval remains uniquely identifiable.")
        print("No execution has been created from the approval.")
        print("Replay cannot create duplicate execution.")
        print("Proposal remains unsent.")
        print()
        print("🎯 LOOP 13 CHECK 2/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Authorization replay protection requires review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.authorization_replay_guard "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
