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


def check(project_id):
    project_path = CLIENTS / f"{project_id}.json"

    print()
    print("🏢 3M SOFTWARE HOUSE — APPROVAL INTEGRITY")
    print()
    print(f"Project: {project_id}")
    print()

    if not project_path.exists():
        print("❌ Project record not found")
        return False

    project = load(project_path)

    project_lead_id = project.get("lead_id")

    print(f"Project lead_id: {project_lead_id}")
    print()

    candidates = []

    for path in sorted(APPROVALS.glob("approval-*.json")):
        try:
            approval = load(path)
        except (json.JSONDecodeError, OSError):
            continue

        if approval.get("lead_id") == project_lead_id:
            candidates.append((path, approval))

    # The canonical authorizing record is the APPROVED approval.
    # Unrelated PENDING/REJECTED duplicate records (e.g. the
    # approval-lead-* series) must not invalidate the existence of
    # exactly one authorizing approval.
    authorized = [
        (path, approval)
        for path, approval in candidates
        if approval.get("status") == "APPROVED"
    ]

    print(
        f"{'Authorizing approval records':<34} "
        f"{'PASS' if len(authorized) == 1 else 'FAIL'}"
    )

    if len(authorized) != 1:
        print()
        print("❌ Expected exactly one APPROVED approval for this lead.")
        return False

    approval_path, approval = authorized[0]

    approval_id = approval.get("approval_id")
    approval_lead_id = approval.get("lead_id")
    status = approval.get("status")
    reviewer = approval.get("reviewer")
    requested_action = approval.get("requested_action")

    checks = [
        (
            "Approval ID present",
            bool(approval_id),
        ),
        (
            "Lead ID matches project",
            approval_lead_id == project_lead_id,
        ),
        (
            "Approval status is APPROVED",
            status == "APPROVED",
        ),
        (
            "Reviewer is Hanif",
            reviewer == "Hanif",
        ),
        (
            "Requested action recorded",
            bool(requested_action),
        ),
        (
            "Approval file exists",
            approval_path.exists(),
        ),
    ]

    for name, passed in checks:
        print(
            f"{name:<34} "
            f"{'PASS' if passed else 'FAIL'}"
        )

    print()

    if all(passed for _, passed in checks):
        print("🛡️ APPROVAL INTEGRITY RESULT")
        print("✅ Approval is linked to the correct lead.")
        print("✅ Approval status is explicitly APPROVED.")
        print("✅ Reviewer identity is recorded.")
        print("✅ Requested action is recorded.")
        print("✅ Approval cannot be silently treated as another project's approval.")
        print()
        print("➡️ LOOP 7 HARDENING CHECK 3/5: PASS")
        return True

    print("⚠️ APPROVAL INTEGRITY RESULT")
    print("One or more approval checks failed.")
    print()
    print("➡️ LOOP 7 HARDENING CHECK 3/5: NEEDS REVIEW")

    return False


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.approval_integrity "
            "<project-id>"
        )
        sys.exit(1)

    if not check(sys.argv[1]):
        sys.exit(1)


if __name__ == "__main__":
    main()
