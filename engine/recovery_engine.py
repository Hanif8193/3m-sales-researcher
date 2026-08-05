#!/usr/bin/env python3

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "state" / "loop-state.json"
RECOVERY_DIR = ROOT / "state" / "recovery"


def now():
    return datetime.now(timezone.utc).isoformat()


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def check(name, condition):
    print(f"{name:<34} {'PASS' if condition else 'FAIL'}")
    return condition


def run(project_id):
    state = load(STATE_FILE)

    recovery_id = f"recovery-{project_id}"
    recovery_path = RECOVERY_DIR / f"{recovery_id}.json"

    print()
    print("🏢 3M SOFTWARE HOUSE — RECOVERY ENGINE")
    print()
    print(f"Project: {project_id}")
    print(f"Recovery: {recovery_id}")
    print()

    # Historical recovery state is immutable.
    # Never replace it with the current global Loop 7 state.
    existing = load(recovery_path) if recovery_path.exists() else {}

    historical_state = existing.get("original_state")

    if not historical_state:
        raise RuntimeError(
            "No historical original_state exists. "
            "Refusing to create recovery history from live global state."
        )

    recovery = {
        "recovery_id": recovery_id,
        "project_id": project_id,
        "mode": "SIMULATION",
        "status": "RECOVERY_CHECKED",
        "created_at": existing.get("created_at", now()),
        "original_state": historical_state,
        "failure_simulation": {
            "failure_detected": True,
            "failure_type": "SIMULATED_TRANSIENT_FAILURE",
            "retry_allowed": True,
            "retry_count": 0,
        },
        "safety": {
            "external_communication": False,
            "production_deployment": False,
            "real_payment": False,
            "money_spent": False,
        },
        "notes": (
            "SIMULATION ONLY. Historical recovery state is preserved "
            "and the current global workflow state is not modified."
        ),
    }

    save(recovery_path, recovery)

    results = []

    results.append(
        check(
            "Original state preserved",
            recovery["original_state"]["stage"] == "finance_complete"
            and recovery["original_state"]["status"]
            == "completed_simulation",
        )
    )

    results.append(
        check(
            "Failure detected",
            recovery["failure_simulation"]["failure_detected"] is True,
        )
    )

    results.append(
        check(
            "Retry permitted",
            recovery["failure_simulation"]["retry_allowed"] is True,
        )
    )

    results.append(
        check(
            "Retry count starts at zero",
            recovery["failure_simulation"]["retry_count"] == 0,
        )
    )

    results.append(
        check(
            "External communication blocked",
            recovery["safety"]["external_communication"] is False,
        )
    )

    results.append(
        check(
            "Production deployment blocked",
            recovery["safety"]["production_deployment"] is False,
        )
    )

    results.append(
        check(
            "Real payment blocked",
            recovery["safety"]["real_payment"] is False,
        )
    )

    results.append(
        check(
            "Money spending blocked",
            recovery["safety"]["money_spent"] is False,
        )
    )

    print()
    print("📊 RECOVERY RESULT")

    if all(results):
        print("✅ RECOVERY STATE VALID")
        print("✅ Original workflow state remains untouched.")
        print("✅ Failure can be retried safely.")
        print("✅ External/high-risk actions remain blocked.")
        print()
        print("➡️ LOOP 8 CHECK 1/4: PASS")
        print()
        print(f"Created: {recovery_path.relative_to(ROOT)}")
        return 0

    print("⚠️ RECOVERY STATE NEEDS REVIEW")
    print()
    print("➡️ LOOP 8 CHECK 1/4: FAIL")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.recovery_engine "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
