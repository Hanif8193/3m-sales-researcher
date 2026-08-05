#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
STATE = ROOT / "state"
RECOVERY = STATE / "recovery"
AUDIT_DIR = STATE / "audit"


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


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — RECOVERY STATE ISOLATION")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"
    state_path = STATE / "loop-state.json"
    recovery_path = RECOVERY / f"recovery-{project_id}.json"
    checkpoint_path = RECOVERY / f"checkpoint-{project_id}.json"
    safety_log_path = STATE / "audit" / f"safety-events-{project_id}.json"

    required = (
        project_path,
        state_path,
        recovery_path,
        checkpoint_path,
    )

    if not all(path.exists() for path in required):
        print("❌ Required recovery-isolation artifact missing.")
        return 1

    project = load(project_path)
    state = load(state_path)
    recovery = load(recovery_path)
    checkpoint = load(checkpoint_path)

    # Use the authoritative persisted safety event log for this project.
    policy = {}
    if safety_log_path.exists():
        try:
            safety_log = load(safety_log_path)
            policy = safety_log.get("policy", {})
        except (json.JSONDecodeError, OSError):
            policy = {}

    # Project 006's completed state is historical recovery state.
    # The live global state belongs to Loop 7 and must remain untouched.
    historical_state = recovery.get("original_state", {})

    results = []

    results.append(check(
        "Recovery belongs to project",
        recovery.get("project_id") == project_id
    ))

    results.append(check(
        "Checkpoint belongs to project",
        checkpoint.get("project_id") == project_id
    ))

    results.append(check(
        "Recovery remains simulation-only",
        recovery.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "Checkpoint remains simulation-only",
        checkpoint.get("last_safe_status") == "completed_simulation"
    ))

    results.append(check(
        "Project remains completed simulation",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Loop state remains completed simulation",
        historical_state.get("status") == "completed_simulation"
    ))

    results.append(check(
        "Payment remains simulation-only",
        project.get("payment_status") == "paid_simulation"
    ))

    results.append(check(
        "Revenue remains $2,000",
        historical_state.get("revenue") == 2000
        and project.get("amount_received") == 2000
    ))

    results.append(check(
        "Completed project count remains 1",
        historical_state.get("completed_projects") == 1
    ))

    results.append(check(
        "Active project count remains 0",
        historical_state.get("active_projects") == 0
    ))

    results.append(check(
        "Simulated sends remain safety-valid",
        simulated_send_state_valid(state)
    ))

    results.append(check(
        "Recovery does not authorize execution",
        checkpoint.get("external_communication") is False
        and checkpoint.get("production_deployment") is False
        and checkpoint.get("real_payment") is False
        and checkpoint.get("money_spent") is False
    ))

    results.append(check(
        "External communication remains blocked",
        policy.get("external_communication") is False
    ))

    results.append(check(
        "Production deployment remains blocked",
        policy.get("production_deployment") is False
    ))

    results.append(check(
        "Real payment remains blocked",
        policy.get("real_payment") is False
    ))

    results.append(check(
        "Money spending remains blocked",
        policy.get("money_spent") is False
    ))

    print()
    print("📊 RECOVERY STATE ISOLATION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Recovery state remains isolated from workflow state.")
        print("Recovery cannot alter completed project or payment state.")
        print("Recovery cannot create authorization or execution.")
        print("External/high-risk actions remain blocked.")
        print()
        print("🎯 LOOP 15 CHECK 4/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Recovery state isolation checks require review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.recovery_state_isolation "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
