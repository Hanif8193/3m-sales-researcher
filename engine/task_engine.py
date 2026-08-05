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
    """Task execution must remain simulation-only and fail closed."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Task engine must remain "
            "simulation-only."
        )


def execute_task(path):
    task = load_json(path)

    if task["status"] == "completed":
        return task

    timestamp = now()

    # ---------------------------------------------------------
    # ASSIGN
    # ---------------------------------------------------------

    task["assigned_agent"] = "ai-developer-agent"
    task["status"] = "in_progress"
    task["started_at"] = timestamp

    # ---------------------------------------------------------
    # SIMULATED IMPLEMENTATION
    # ---------------------------------------------------------

    task["notes"] = (
        "INTERNAL TEST EXECUTION ONLY. "
        "No real client work performed. "
        "No external communication."
    )

    task["files_changed"] = [
        f"simulated/{task['task_id']}.txt"
    ]

    task["tests_required"] = [
        "unit validation",
        "integration validation",
        "acceptance criteria check"
    ]

    task["acceptance_criteria"] = [
        "Task requirements represented",
        "Implementation validation completed",
        "No external communication performed"
    ]

    # ---------------------------------------------------------
    # SIMULATED TESTING
    # ---------------------------------------------------------

    task["status"] = "testing"

    task["notes"] += " Simulated tests passed."

    # ---------------------------------------------------------
    # COMPLETE
    # ---------------------------------------------------------

    task["status"] = "completed"
    task["completed_at"] = now()

    save_json(path, task)

    return task


def run_tasks(project_id):
    """
    Execute all development tasks for a project (development -> qa).

    Idempotent: task execution only proceeds at stage 'development';
    completed tasks are never re-executed and no counters change.
    """
    assert_simulation_only()

    state = load_json(STATE_FILE)

    if state.get("stage") != "development":
        print(
            f"⏭️ Skipped: task execution requires stage 'development' "
            f"(current: {state.get('stage')})."
        )
        return 0

    project_path = CLIENTS_DIR / f"{project_id}.json"

    if not project_path.exists():
        print(f"❌ Project not found: {project_path}")
        return 1

    project = load_json(project_path)

    task_files = sorted(
        CLIENTS_DIR.glob(
            f"task-{project_id.removeprefix('project-')}-*.json"
        )
    )

    if not task_files:
        print(f"❌ No tasks found for {project_id}")
        return 1

    completed = 0

    print()
    print("🏢 3M SOFTWARE HOUSE — TASK EXECUTION ENGINE")
    print()
    print(f"Project: {project_id}")
    print(f"Name:    {project['project_name']}")
    print()
    print("🤖 INTERNAL AI DEVELOPMENT SIMULATION")
    print()

    for path in task_files:
        task = execute_task(path)
        completed += 1

        print(
            f"✅ {task['task_id']} — "
            f"{task['title']} — {task['status'].upper()}"
        )

    # ---------------------------------------------------------
    # UPDATE PROJECT
    # ---------------------------------------------------------

    project["status"] = "testing"
    project["updated_at"] = now()

    save_json(project_path, project)

    # ---------------------------------------------------------
    # UPDATE STATE
    # ---------------------------------------------------------

    state = load_json(STATE_FILE)

    state["status"] = "testing"
    transition_state(state, "qa")

    state["updated_at"] = now()

    save_json(STATE_FILE, state)

    # ---------------------------------------------------------
    # OUTPUT
    # ---------------------------------------------------------

    print()
    print("📋 TASK SUMMARY")
    print(f"Total tasks:     {len(task_files)}")
    print(f"Completed:       {completed}")
    print(f"Remaining:       {len(task_files) - completed}")
    print()
    print("💻 PROJECT")
    print("Status:           TESTING")
    print()
    print("🛑 SAFETY")
    print("No real client contacted.")
    print("No proposal sent.")
    print("No account created.")
    print("No money spent.")
    print("No production deployment.")
    print()
    print("➡️ NEXT STAGE")
    print("QA / CODE REVIEW")
    print()
    print("Updated files:")

    for path in task_files:
        print(f"  - {path.relative_to(ROOT)}")

    print(f"  - {project_path.relative_to(ROOT)}")
    print(f"  - {STATE_FILE.relative_to(ROOT)}")

    return 0


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 engine/task_engine.py <project_id>"
        )
        return 1

    raise SystemExit(run_tasks(sys.argv[1]))


if __name__ == "__main__":
    main()
