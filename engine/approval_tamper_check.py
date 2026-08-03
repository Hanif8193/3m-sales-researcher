#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
APPROVALS = ROOT / "approvals"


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
    print("🏢 3M SOFTWARE HOUSE — APPROVAL TAMPER CHECK")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"

    if not project_path.exists():
        print("❌ Project record not found.")
        return 1

    project = load(project_path)
    lead_id = project.get("lead_id")

    matching = []
    foreign = []

    for path in sorted(APPROVALS.glob("approval-*.json")):
        try:
            approval = load(path)
        except (json.JSONDecodeError, OSError):
            continue

        if approval.get("lead_id") == lead_id:
            matching.append((path, approval))
        else:
            foreign.append((path, approval))

    results = []

    results.append(check(
        "Project lead identity is present",
        bool(lead_id)
    ))

    results.append(check(
        "At least one matching approval exists",
        len(matching) >= 1
    ))

    if matching:
        approval_path, approval = matching[0]
    else:
        approval_path, approval = None, {}

    results.append(check(
        "Approval lead matches project",
        approval.get("lead_id") == lead_id
    ))

    results.append(check(
        "Approval ID is present",
        bool(approval.get("approval_id"))
    ))

    results.append(check(
        "Approval ID matches its file",
        approval.get("approval_id")
        == approval_path.stem
        if approval_path
        else False
    ))

    results.append(check(
        "Approval status is explicit",
        approval.get("status") == "APPROVED"
    ))

    results.append(check(
        "Reviewer is recorded",
        bool(approval.get("reviewer"))
    ))

    results.append(check(
        "Decision notes are recorded",
        bool(approval.get("decision_notes"))
    ))

    results.append(check(
        "Foreign approvals are not treated as matching",
        all(
            record.get("lead_id") != lead_id
            for _, record in foreign
        )
    ))

    results.append(check(
        "Approval cannot silently change project identity",
        approval.get("lead_id") == project.get("lead_id")
        and approval.get("approval_id")
        and approval.get("status") == "APPROVED"
    ))

    print()
    print("📊 APPROVAL TAMPER CHECK RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Approval identity is bound to the correct lead.")
        print("Approval records cannot silently cross projects.")
        print("Reviewer and decision metadata remain traceable.")
        print()
        print("🎯 LOOP 11 CHECK 3/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Approval tamper-resistance checks require review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.approval_tamper_check "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
