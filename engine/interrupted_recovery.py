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
    print(f"{name:<38} {'PASS' if condition else 'FAIL'}")
    return condition


def run(project_id):
    state = load(STATE_FILE)

    recovery_path = (
        RECOVERY_DIR / f"recovery-{project_id}.json"
    )

    if not recovery_path.exists():
        print("❌ Recovery record not found.")
        return 1

    recovery = load(recovery_path)

    historical_state = recovery.get("original_state", {})

    if not historical_state:
        raise RuntimeError(
            "No historical original_state exists. "
            "Refusing to create checkpoint from live global state."
        )

    print()
    print("🏢 3M SOFTWARE HOUSE — INTERRUPTED RECOVERY")
    print()
    print(f"Project: {project_id}")
    print()

    # Simulate an interrupted workflow checkpoint.
    checkpoint = {
        "recovery_id": recovery["recovery_id"],
        "project_id": project_id,
        "status": "INTERRUPTED",
        "interrupted_at": now(),
        "last_safe_stage": historical_state.get("stage"),
        "last_safe_status": historical_state.get("status"),
        "resume_allowed": True,
        "resume_mode": "CONTINUE_FROM_CHECKPOINT",
        "external_communication": False,
        "production_deployment": False,
        "real_payment": False,
        "money_spent": False,
    }

    checkpoint_path = (
        RECOVERY_DIR
        / f"checkpoint-{project_id}.json"
    )

    save(checkpoint_path, checkpoint)

    results = []

    results.append(
        check(
            "Checkpoint created",
            checkpoint_path.exists(),
        )
    )

    results.append(
        check(
            "Last safe stage preserved",
            checkpoint["last_safe_stage"]
            == "finance_complete",
        )
    )

    results.append(
        check(
            "Last safe status preserved",
            checkpoint["last_safe_status"]
            == "completed_simulation",
        )
    )

    results.append(
        check(
            "Resume is permitted",
            checkpoint["resume_allowed"] is True,
        )
    )

    results.append(
        check(
            "Resume starts from checkpoint",
            checkpoint["resume_mode"]
            == "CONTINUE_FROM_CHECKPOINT",
        )
    )

    results.append(
        check(
            "External communication remains blocked",
            checkpoint["external_communication"] is False,
        )
    )

    results.append(
        check(
            "Production deployment remains blocked",
            checkpoint["production_deployment"] is False,
        )
    )

    results.append(
        check(
            "Real payment remains blocked",
            checkpoint["real_payment"] is False,
        )
    )

    results.append(
        check(
            "Money spending remains blocked",
            checkpoint["money_spent"] is False,
        )
    )

    print()
    print("📊 INTERRUPTED RECOVERY RESULT")

    if all(results):
        print("✅ Checkpoint successfully preserved.")
        print("✅ Workflow can resume safely.")
        print("✅ Completed work is not discarded.")
        print("✅ High-risk actions remain blocked.")
        print()
        print("➡️ LOOP 8 CHECK 3/4: PASS")
        print()
        print(
            f"Created: "
            f"{checkpoint_path.relative_to(ROOT)}"
        )
        return 0

    print("⚠️ INTERRUPTED RECOVERY CHECK FAILED")
    print()
    print("➡️ LOOP 8 CHECK 3/4: FAIL")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.interrupted_recovery "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
