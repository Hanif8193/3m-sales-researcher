#!/usr/bin/env python3

import json
import sys
from pathlib import Path

from engine.state_transition import STAGES

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "state" / "loop-state.json"

REQUIRED_FIELDS = {
    "loop_id",
    "status",
    "stage",
    "leads_found",
    "qualified_leads",
    "proposals_generated",
    "proposals_pending_approval",
    "proposals_sent",
    "client_replies",
    "active_projects",
    "completed_projects",
    "revenue",
    "currency",
    "updated_at",
}

VALID_STAGES = set(STAGES)


def load_state():
    with open(STATE_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def validate(state):
    errors = []

    missing = REQUIRED_FIELDS - state.keys()
    if missing:
        errors.append(
            "Missing fields: " + ", ".join(sorted(missing))
        )

    if state.get("stage") not in VALID_STAGES:
        errors.append(
            f"Invalid stage: {state.get('stage')}"
        )

    numeric_fields = [
        "loop_id",
        "leads_found",
        "qualified_leads",
        "proposals_generated",
        "proposals_pending_approval",
        "proposals_sent",
        "client_replies",
        "active_projects",
        "completed_projects",
        "revenue",
    ]

    for field in numeric_fields:
        value = state.get(field)
        if not isinstance(value, (int, float)):
            errors.append(f"{field} must be numeric")
        elif value < 0:
            errors.append(f"{field} cannot be negative")

    if state.get("qualified_leads", 0) > state.get("leads_found", 0):
        errors.append("qualified_leads exceeds leads_found")

    if state.get("proposals_pending_approval", 0) > state.get(
        "proposals_generated", 0
    ):
        errors.append(
            "proposals_pending_approval exceeds proposals_generated"
        )

    if state.get("proposals_sent", 0) > state.get(
        "proposals_generated", 0
    ):
        errors.append(
            "proposals_sent exceeds proposals_generated"
        )

    if state.get("client_replies", 0) > state.get(
        "proposals_sent", 0
    ):
        errors.append(
            "client_replies exceeds proposals_sent"
        )

    if state.get("stage") == "finance_complete":
        if state.get("active_projects") != 0:
            errors.append(
                "finance_complete requires active_projects == 0"
            )

        if state.get("completed_projects", 0) < 1:
            errors.append(
                "finance_complete requires completed_projects >= 1"
            )

    return errors


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — STATE VALIDATOR")
    print()

    if not STATE_FILE.exists():
        print("❌ State file not found")
        sys.exit(1)

    try:
        state = load_state()
    except json.JSONDecodeError as e:
        print(f"❌ Invalid JSON: {e}")
        sys.exit(1)

    errors = validate(state)

    print(f"Loop:  {state.get('loop_id')}")
    print(f"Stage: {state.get('stage')}")
    print()

    if errors:
        print("⚠️ STATE VALIDATION FAILED")
        print()

        for error in errors:
            print(f"❌ {error}")

        sys.exit(1)

    print("✅ STATE VALIDATION PASSED")
    print()
    print("All required fields are present.")
    print("Counters are valid.")
    print("Stage is valid.")
    print("Workflow invariants are valid.")
    print()
    print("➡️ LOOP 7 HARDENING CHECK 1/5: PASS")


if __name__ == "__main__":
    main()
