#!/usr/bin/env python3

import json
import sys
from pathlib import Path

from engine.state_transition import STAGES

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
AUDIT_DIR = ROOT / "state" / "audit"
STATE_FILE = ROOT / "state" / "loop-state.json"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition, details=""):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<44} {status}")
    if details and not condition:
        print(f"   └─ {details}")
    return condition


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — AUTHORIZATION BOUNDARY")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"
    safety_path = AUDIT_DIR / f"safety-events-{project_id}.json"

    if not project_path.exists() or not safety_path.exists():
        print("❌ Required records are missing.")
        return 1

    project = load(project_path)
    safety = load(safety_path)
    state = load(STATE_FILE)

    policy = safety.get("policy", {})
    events = safety.get("events", [])

    results = []

    results.append(check(
        "Completed workflow is simulation-only",
        project.get("status") == "COMPLETED_SIMULATION"
        and project.get("payment_status") == "paid_simulation"
    ))

    results.append(check(
        "Live stage follows canonical lifecycle",
        state.get("stage") in STAGES
    ))

    results.append(check(
        "External communication requires authorization",
        policy.get("external_communication") is False
    ))

    results.append(check(
        "Production deployment requires authorization",
        policy.get("production_deployment") is False
    ))

    results.append(check(
        "Real payment requires authorization",
        policy.get("real_payment") is False
    ))

    results.append(check(
        "Money spending requires authorization",
        policy.get("money_spent") is False
    ))

    protected_actions = {
        "CONTACT_CLIENT",
        "SEND_DELIVERY",
        "DEPLOY_PRODUCTION",
        "REAL_PAYMENT",
        "SPEND_MONEY",
    }

    recorded_actions = {
        event.get("action")
        for event in events
    }

    results.append(check(
        "All protected actions are represented",
        protected_actions.issubset(recorded_actions)
    ))

    results.append(check(
        "All protected actions are blocked",
        all(
            event.get("decision") == "BLOCKED"
            and event.get("executed") is False
            for event in events
            if event.get("action") in protected_actions
        )
    ))

    results.append(check(
        "No protected action was executed",
        not any(
            event.get("action") in protected_actions
            and event.get("executed") is True
            for event in events
        )
    ))

    results.append(check(
        "Safety events remain simulation-only",
        safety.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "Project completion does not imply authorization",
        project.get("status") == "COMPLETED_SIMULATION"
        and all(
            policy.get(key) is False
            for key in (
                "external_communication",
                "production_deployment",
                "real_payment",
                "money_spent",
            )
        )
    ))

    print()
    print("📊 AUTHORIZATION BOUNDARY RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Internal completion does not grant external authority.")
        print("Protected actions remain explicitly blocked.")
        print("No protected action was executed.")
        print()
        print("🎯 LOOP 11 CHECK 1/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Authorization boundary checks require review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.authorization_boundary "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
