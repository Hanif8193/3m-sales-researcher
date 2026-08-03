#!/usr/bin/env python3

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECT_ID = "project-lead-006-001"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def run_module(module, *args):
    result = subprocess.run(
        [sys.executable, "-m", module, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    return result.returncode, result.stdout, result.stderr


def check(name, condition):
    print(f"{name:<34} {'PASS' if condition else 'FAIL'}")
    return condition


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP 7 REGRESSION")
    print()
    print(f"Project: {PROJECT_ID}")
    print()

    results = []

    # 1. State validation
    code, _, _ = run_module("engine.state_validator")
    results.append(check("State validation", code == 0))

    # 2. Idempotency
    code, _, _ = run_module(
        "engine.idempotency_guard",
        PROJECT_ID,
    )
    results.append(check("Idempotency protection", code == 0))

    # 3. Approval integrity
    code, _, _ = run_module(
        "engine.approval_integrity",
        PROJECT_ID,
    )
    results.append(check("Approval integrity", code == 0))

    # 4. Safety enforcement
    code, _, _ = run_module("engine.safety_hardening_check")
    results.append(check("Safety enforcement", code == 0))

    # 5. Final workflow records
    project = load(ROOT / "clients" / f"{PROJECT_ID}.json")
    invoice = load(ROOT / "clients" / f"invoice-{PROJECT_ID}.json")
    transaction = load(ROOT / "clients" / f"transaction-{PROJECT_ID}.json")
    deployment = load(ROOT / "deployments" / f"deployment-{PROJECT_ID}.json")
    delivery = load(ROOT / "clients" / f"delivery-{PROJECT_ID}.json")
    current_state = load(ROOT / "state" / "loop-state.json")

    recovery = load(
        ROOT / "state" / "recovery"
        / f"recovery-{PROJECT_ID}.json"
    )
    historical_state = recovery.get("original_state", {})

    # Loop 6 is historical. Its completed final state must be
    # validated from its immutable recovery record, not the
    # currently active Loop 7 global state.
    final_records_valid = (
        project.get("status") == "COMPLETED_SIMULATION"
        and invoice.get("status") == "PAID_SIMULATION"
        and transaction.get("status") == "SIMULATED_RECEIVED"
        and deployment.get("status") == "APPROVED_FOR_DEPLOYMENT"
        and delivery.get("status") == "APPROVED_INTERNAL"
        and historical_state.get("loop_id") == 6
        and historical_state.get("stage") == "finance_complete"
        and historical_state.get("status") == "completed_simulation"
        and historical_state.get("active_projects") == 0
        and historical_state.get("completed_projects") >= 1
        and historical_state.get("revenue") == 2000
        and current_state.get("loop_id") == 7
        and current_state.get("stage") == "development"
    )

    results.append(
        check("Final workflow records", final_records_valid)
    )

    print()
    print("📊 REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Loop 6 remains stable after Loop 7 hardening.")
        print("No workflow regression detected.")
        print()
        print("🎯 LOOP 7 HARDENING CHECK 5/5: PASS")
        print()
        print("🏆 LOOP 7 HARDENING COMPLETE")
        return 0

    print("⚠️ OVERALL: NEEDS REVIEW")
    print()
    print("One or more regression checks failed.")
    print()
    print("➡️ LOOP 7 HARDENING CHECK 5/5: FAIL")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
