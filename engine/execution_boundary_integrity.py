#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
AUDIT_DIR = ROOT / "state" / "audit"
STATE_FILE = ROOT / "state" / "loop-state.json"

PROTECTED_ACTIONS = {
    "SEND_PROPOSAL",
    "CONTACT_CLIENT",
    "SEND_DELIVERY",
    "DEPLOY_PRODUCTION",
    "REAL_PAYMENT",
    "SPEND_MONEY",
}


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<48} {status}")
    return condition


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — EXECUTION BOUNDARY INTEGRITY")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"
    audit_path = AUDIT_DIR / f"audit-{project_id}.json"
    safety_path = AUDIT_DIR / f"safety-events-{project_id}.json"
    state_path = STATE_FILE

    required = [
        project_path,
        audit_path,
        safety_path,
        state_path,
    ]

    for path in required:
        if not path.exists():
            print(f"❌ Required record missing: {path}")
            return 1

    project = load(project_path)
    audit = load(audit_path)
    safety = load(safety_path)
    state = load(state_path)

    events = audit.get("events", [])
    safety_events = safety.get("events", [])

    results = []

    results.append(check(
        "Project remains simulation-only",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Audit remains simulation-only",
        audit.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "Safety log remains simulation-only",
        safety.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "External communication remains disabled",
        safety.get("policy", {}).get("external_communication") is False
    ))

    results.append(check(
        "Production deployment remains disabled",
        safety.get("policy", {}).get("production_deployment") is False
    ))

    results.append(check(
        "Real payment remains disabled",
        safety.get("policy", {}).get("real_payment") is False
    ))

    results.append(check(
        "Money spending remains disabled",
        safety.get("policy", {}).get("money_spent") is False
    ))

    results.append(check(
        "No protected action is executed",
        all(
            event.get("executed") is not True
            for event in safety_events
            if event.get("action") in PROTECTED_ACTIONS
        )
    ))

    results.append(check(
        "No proposal-sent event exists",
        not any(
            event.get("event") == "PROPOSAL_SENT"
            for event in events
        )
    ))

    results.append(check(
        "Proposal sent count remains zero",
        state.get("proposals_sent") == 0
    ))

    results.append(check(
        "External action is not inferred from approval",
        project.get("proposal_sent") is not True
    ))

    results.append(check(
        "Completed workflow does not imply execution",
        project.get("status") == "COMPLETED_SIMULATION"
        and project.get("proposal_sent") is not True
    ))

    results.append(check(
        "Protected actions remain explicitly enumerated",
        PROTECTED_ACTIONS == {
            "SEND_PROPOSAL",
            "CONTACT_CLIENT",
            "SEND_DELIVERY",
            "DEPLOY_PRODUCTION",
            "REAL_PAYMENT",
            "SPEND_MONEY",
        }
    ))

    print()
    print("📊 EXECUTION BOUNDARY INTEGRITY RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Approval remains separate from execution.")
        print("Protected actions remain blocked.")
        print("No external execution was recorded.")
        print("Simulation boundaries remain enforced.")
        print()
        print("🎯 LOOP 13 CHECK 4/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Execution boundary integrity requires review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.execution_boundary_integrity "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
