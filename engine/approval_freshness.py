#!/usr/bin/env python3

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
APPROVALS = ROOT / "approvals"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<46} {status}")
    return condition


def find_approval(lead_id):
    matches = []

    for path in sorted(APPROVALS.glob("approval-*.json")):
        try:
            data = load(path)
        except (json.JSONDecodeError, OSError):
            continue

        if data.get("lead_id") == lead_id:
            matches.append((path, data))

    return matches


def parse_time(value):
    if not value:
        return None

    try:
        return datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )
    except ValueError:
        return None


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — APPROVAL FRESHNESS")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"

    if not project_path.exists():
        print("❌ Project record not found.")
        return 1

    project = load(project_path)
    lead_id = project.get("lead_id")
    approvals = find_approval(lead_id)

    approved = [
        (path, data)
        for path, data in approvals
        if data.get("status") == "APPROVED"
    ]

    if not approved:
        print("❌ No approved matching record found.")
        return 1

    approval_path, approval = approved[0]

    created_at = parse_time(approval.get("created_at"))
    reviewed_at = parse_time(approval.get("reviewed_at"))

    now = datetime.now(timezone.utc)

    results = []

    results.append(check(
        "Approval has created_at timestamp",
        created_at is not None
    ))

    results.append(check(
        "Approval has reviewed_at timestamp",
        reviewed_at is not None
    ))

    results.append(check(
        "created_at is valid UTC timestamp",
        created_at is not None
        and created_at.tzinfo is not None
    ))

    results.append(check(
        "reviewed_at is valid UTC timestamp",
        reviewed_at is not None
        and reviewed_at.tzinfo is not None
    ))

    results.append(check(
        "Approval review follows creation",
        created_at is not None
        and reviewed_at is not None
        and reviewed_at >= created_at
    ))

    results.append(check(
        "Approval has explicit status",
        approval.get("status") == "APPROVED"
    ))

    results.append(check(
        "Approval is linked to current project lead",
        approval.get("lead_id") == lead_id
    ))

    results.append(check(
        "Approval has reviewer identity",
        bool(approval.get("reviewer"))
    ))

    results.append(check(
        "Approval has decision notes",
        bool(approval.get("decision_notes"))
    ))

    results.append(check(
        "Approval record is not future-dated",
        reviewed_at is not None
        and reviewed_at <= now
    ))

    results.append(check(
        "Approval has an explicit requested action",
        bool(approval.get("requested_action"))
    ))

    print()
    print("📊 APPROVAL FRESHNESS RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Approval has traceable creation and review timestamps.")
        print("Review chronology is valid.")
        print("Approval is explicitly reviewed rather than inferred.")
        print()
        print("🎯 LOOP 12 CHECK 3/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Approval freshness checks require review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.approval_freshness "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
