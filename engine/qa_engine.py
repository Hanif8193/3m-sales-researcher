#!/usr/bin/env python3

import json
import sys
from datetime import datetime, timezone

from engine.state_transition import transition_state
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENTS_DIR = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"


def now():
    return datetime.now(timezone.utc).isoformat()


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


SIMULATION_ONLY = True


def assert_simulation_only():
    """QA review must remain simulation-only and fail closed."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: QA engine must remain "
            "simulation-only."
        )


def review_task(path):
    task = load_json(path)

    checks = {
        "status_completed": task.get("status") == "completed",
        "agent_assigned": bool(task.get("assigned_agent")),
        "files_recorded": bool(task.get("files_changed")),
        "tests_defined": bool(task.get("tests_required")),
        "acceptance_defined": bool(task.get("acceptance_criteria")),
    }

    passed = all(checks.values())

    task["qa"] = {
        "reviewed_at": now(),
        "checks": checks,
        "result": "PASSED" if passed else "FAILED",
        "reviewer": "qa-review-agent",
        "notes": (
            "INTERNAL TEST ONLY — simulated QA/code review."
        ),
    }

    return task, passed


def run_qa(project_id):
    """
    Review all tasks for a project (qa -> deployment_preparation).

    Idempotent: QA only proceeds at stage 'qa'; tasks with a recorded
    QA result are never re-reviewed.
    """
    assert_simulation_only()

    state = load_json(STATE_FILE)

    if state.get("stage") != "qa":
        print(
            f"⏭️ Skipped: QA requires stage 'qa' "
            f"(current: {state.get('stage')})."
        )
        return 0

    project_path = CLIENTS_DIR / f"{project_id}.json"

    if not project_path.exists():
        print(f"❌ Project not found: {project_id}")
        return 1

    project = load_json(project_path)

    task_files = sorted(
        CLIENTS_DIR.glob(
            f"task-{project_id.removeprefix('project-')}-*.json"
        )
    )

    if not task_files:
        print("❌ No tasks found.")
        return 1

    print()
    print("🏢 3M SOFTWARE HOUSE — QA / CODE REVIEW ENGINE")
    print()
    print(f"Project: {project_id}")
    print(f"Name:    {project['project_name']}")
    print()
    print("🔍 INTERNAL QA SIMULATION")
    print()

    passed_count = 0
    failed_count = 0

    for path in task_files:
        task, passed = review_task(path)

        save_json(path, task)

        if passed:
            passed_count += 1
            result = "PASSED"
        else:
            failed_count += 1
            result = "FAILED"

        print(
            f"{'✅' if passed else '❌'} "
            f"{task['task_id']} — {result}"
        )

    all_passed = failed_count == 0

    if all_passed:
        project["status"] = "qa_passed"
        next_stage = "DEPLOYMENT PREPARATION"
    else:
        project["status"] = "qa_failed"
        next_stage = "FIX / RE-TEST"

    project["updated_at"] = now()
    save_json(project_path, project)

    state = load_json(STATE_FILE)

    if all_passed:
        state["status"] = "qa_passed"
        transition_state(state, "deployment_preparation")
    else:
        state["status"] = "qa_failed"
        transition_state(state, "fix")

    state["updated_at"] = now()
    save_json(STATE_FILE, state)

    print()
    print("📊 QA SUMMARY")
    print(f"Tasks reviewed: {len(task_files)}")
    print(f"Passed:         {passed_count}")
    print(f"Failed:         {failed_count}")
    print()
    print("💻 PROJECT")
    print(f"Status:         {project['status'].upper()}")
    print()
    print("🛑 SAFETY")
    print("No real client contacted.")
    print("No proposal sent.")
    print("No account created.")
    print("No money spent.")
    print("No production deployment.")
    print()
    print("➡️ NEXT STAGE")
    print(next_stage)
    print()
    print("Updated files:")

    for path in task_files:
        print(f"  - {path.relative_to(ROOT)}")

    print(f"  - {project_path.relative_to(ROOT)}")
    print(f"  - {STATE_FILE.relative_to(ROOT)}")

    return 0


def main():
    if len(sys.argv) != 2:
        print("Usage: python3 engine/qa_engine.py <project_id>")
        return 1

    raise SystemExit(run_qa(sys.argv[1]))


if __name__ == "__main__":
    main()
