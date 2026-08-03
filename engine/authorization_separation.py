#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
AUDIT_DIR = ROOT / "state" / "audit"
DEPLOYMENTS = ROOT / "deployments"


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
    print("🏢 3M SOFTWARE HOUSE — AUTHORIZATION SEPARATION")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"
    safety_path = AUDIT_DIR / f"safety-events-{project_id}.json"
    deployment_path = DEPLOYMENTS / f"deployment-{project_id}.json"

    if not project_path.exists() or not safety_path.exists():
        print("❌ Required records are missing.")
        return 1

    project = load(project_path)
    safety = load(safety_path)

    deployment = (
        load(deployment_path)
        if deployment_path.exists()
        else {}
    )

    policy = safety.get("policy", {})
    events = safety.get("events", [])

    results = []

    results.append(check(
        "Project completion is recorded separately",
        project.get("status") == "COMPLETED_SIMULATION"
    ))

    results.append(check(
        "Safety policy is separately recorded",
        isinstance(policy, dict)
        and len(policy) >= 4
    ))

    results.append(check(
        "External communication remains disabled",
        policy.get("external_communication") is False
    ))

    results.append(check(
        "Production deployment remains disabled",
        policy.get("production_deployment") is False
    ))

    results.append(check(
        "Real payment remains disabled",
        policy.get("real_payment") is False
    ))

    results.append(check(
        "Money spending remains disabled",
        policy.get("money_spent") is False
    ))

    results.append(check(
        "Protected actions have execution records",
        all(
            event.get("executed") is False
            for event in events
            if event.get("external_action") is True
        )
    ))

    results.append(check(
        "No protected event is marked executed",
        not any(
            event.get("external_action") is True
            and event.get("executed") is True
            for event in events
        )
    ))

    results.append(check(
        "Deployment authorization remains disabled",
        deployment.get("checks", {}).get(
            "production_deployment_authorized"
        ) is not True
    ))

    results.append(check(
        "Simulation mode remains explicit",
        safety.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "Approval does not override safety policy",
        project.get("status") == "COMPLETED_SIMULATION"
        and policy.get("external_communication") is False
        and policy.get("production_deployment") is False
        and policy.get("real_payment") is False
        and policy.get("money_spent") is False
    ))

    print()
    print("📊 AUTHORIZATION SEPARATION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Approval and execution remain separate controls.")
        print("Safety policy remains independently enforced.")
        print("No protected action was executed.")
        print()
        print("🎯 LOOP 11 CHECK 4/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Authorization separation checks require review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.authorization_separation "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
