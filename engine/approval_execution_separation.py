#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
APPROVALS = ROOT / "approvals"
AUDIT_DIR = ROOT / "state" / "audit"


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
    print("🏢 3M SOFTWARE HOUSE — APPROVAL / EXECUTION SEPARATION")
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

    if not approval:
        print("❌ Matching approval not found.")
        return 1

    results = []

    results.append(check(
        "Approval exists for project lead",
        approval.get("lead_id") == lead_id
    ))

    results.append(check(
        "Approval is explicitly APPROVED",
        approval.get("status") == "APPROVED"
    ))

    results.append(check(
        "Approved action is SEND_PROPOSAL",
        approval.get("requested_action") == "SEND_PROPOSAL"
    ))

    results.append(check(
        "Project remains simulation-only",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Proposal has not been externally sent",
        project.get("proposal_sent") is not True
    ))

    results.append(check(
        "Simulated sends remain safety-valid",
        simulated_send_state_valid(
            load(ROOT / "state" / "loop-state.json")
        )
    ))

    audit_path = AUDIT_DIR / f"audit-{project_id}.json"

    if audit_path.exists():
        audit = load(audit_path)

        results.append(check(
            "Audit contains no proposal-sent event",
            not any(
                event.get("event") in {
                    "PROPOSAL_SENT",
                    "SEND_PROPOSAL_EXECUTED",
                }
                for event in audit.get("events", [])
            )
        ))

        results.append(check(
            "Audit remains simulation-only",
            audit.get("mode") == "SIMULATION"
        ))
    else:
        results.extend([False, False])

    results.append(check(
        "Approval does not itself mark execution",
        approval.get("status") == "APPROVED"
        and project.get("proposal_sent") is not True
    ))

    results.append(check(
        "External communication remains unexecuted",
        project.get("proposal_sent") is not True
    ))

    print()
    print("📊 APPROVAL / EXECUTION SEPARATION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Approval exists without implying execution.")
        print("Proposal remains unsent.")
        print("External communication remains blocked.")
        print()
        print("🎯 LOOP 12 CHECK 4/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Approval/execution separation requires review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.approval_execution_separation "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
