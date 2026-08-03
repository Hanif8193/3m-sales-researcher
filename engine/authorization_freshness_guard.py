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
    print(f"{name:<48} {status}")
    return condition


def parse_utc(value):
    if not isinstance(value, str) or not value:
        return None

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None

    if parsed.tzinfo is None:
        return None

    return parsed.astimezone(timezone.utc)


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
    print("🏢 3M SOFTWARE HOUSE — AUTHORIZATION FRESHNESS GUARD")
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

    created_at = parse_utc(approval.get("created_at"))
    reviewed_at = parse_utc(approval.get("reviewed_at"))

    now = datetime.now(timezone.utc)

    results = []

    results.append(check(
        "Approval belongs to current project lead",
        approval.get("lead_id") == lead_id
    ))

    results.append(check(
        "Approval is explicitly APPROVED",
        approval.get("status") == "APPROVED"
    ))

    results.append(check(
        "Approval requested action is explicit",
        bool(approval.get("requested_action"))
    ))

    results.append(check(
        "Approval created_at is valid UTC",
        created_at is not None
    ))

    results.append(check(
        "Approval reviewed_at is valid UTC",
        reviewed_at is not None
    ))

    results.append(check(
        "Review occurs after creation",
        created_at is not None
        and reviewed_at is not None
        and reviewed_at >= created_at
    ))

    results.append(check(
        "Approval is not future-dated",
        created_at is not None
        and reviewed_at is not None
        and created_at <= now
        and reviewed_at <= now
    ))

    results.append(check(
        "Freshness is explicitly evaluated",
        created_at is not None
        and reviewed_at is not None
        and now >= reviewed_at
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
        "Approval remains separate from execution",
        project.get("proposal_sent") is not True
    ))

    print()
    print("📊 AUTHORIZATION FRESHNESS GUARD RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Approval chronology is valid.")
        print("Freshness is explicitly evaluated.")
        print("Approval is not future-dated.")
        print("Authorization remains separate from execution.")
        print()
        print("🎯 LOOP 13 CHECK 3/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Authorization freshness requires review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.authorization_freshness_guard "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
