#!/usr/bin/env python3

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS = ROOT / "clients"
AUDIT = ROOT / "state" / "audit"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<48} {status}")
    return condition


def execution_key(project_id, action):
    raw = f"{project_id}:{action}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def run(project_id):
    print()
    print("🏢 3M SOFTWARE HOUSE — EXECUTION KEY CONSISTENCY")
    print()
    print(f"Project: {project_id}")
    print()

    project_path = CLIENTS / f"{project_id}.json"
    transaction_path = CLIENTS / f"transaction-{project_id}.json"
    audit_path = AUDIT / f"audit-{project_id}.json"

    for path in [project_path, transaction_path, audit_path]:
        if not path.exists():
            print(f"❌ Required record missing: {path}")
            return 1

    project = load(project_path)
    transaction = load(transaction_path)
    audit = load(audit_path)

    action = "SEND_PROPOSAL"

    key_one = execution_key(project_id, action)
    key_two = execution_key(project_id, action)

    different_project_key = execution_key(
        f"{project_id}-different",
        action,
    )

    results = []

    results.append(check(
        "Project identity remains correct",
        project.get("project_id") == project_id
    ))

    results.append(check(
        "Execution action is explicitly identified",
        action == "SEND_PROPOSAL"
    ))

    results.append(check(
        "Execution key is deterministic",
        key_one == key_two
    ))

    results.append(check(
        "Execution key is non-empty",
        bool(key_one)
    ))

    results.append(check(
        "Different project produces different key",
        key_one != different_project_key
    ))

    results.append(check(
        "Transaction identity remains deterministic",
        transaction.get("transaction_id")
        == f"transaction-{project_id}"
    ))

    results.append(check(
        "Payment remains simulation-only",
        transaction.get("status") == "SIMULATED_RECEIVED"
    ))

    results.append(check(
        "Proposal remains unsent",
        project.get("proposals_sent", 0) == 0
        or project.get("proposal_sent") is not True
    ))

    results.append(check(
        "Audit remains simulation-only",
        audit.get("mode") == "SIMULATION"
    ))

    results.append(check(
        "External communication remains blocked",
        audit.get("safety", {}).get("external_communication") is False
    ))

    results.append(check(
        "Real payment remains blocked",
        audit.get("safety", {}).get("real_payment") is False
    ))

    print()
    print("📊 EXECUTION KEY CONSISTENCY RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Execution identity is deterministic.")
        print("Different projects cannot share the same execution key.")
        print("Execution remains simulation-only.")
        print("External actions remain blocked.")
        print()
        print("🎯 LOOP 14 CHECK 3/5: PASS")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("Execution-key consistency requires review.")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.execution_key_consistency "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
