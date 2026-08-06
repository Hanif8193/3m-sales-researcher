#!/usr/bin/env python3

import json

from engine.state_transition import transition_state
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent

APPROVAL_DIR = ROOT / "approvals"
LEADS_DIR = ROOT / "leads"
CLIENTS_DIR = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


SIMULATION_ONLY = True


def assert_simulation_only():
    """Project creation must remain simulation-only and fail closed."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Project engine must remain "
            "simulation-only."
        )


def slugify(value):
    return (
        value.lower()
        .replace(" ", "-")
        .replace("/", "-")
        .replace("_", "-")
    )


def find_lead(lead_id):
    for path in LEADS_DIR.glob("*.json"):
        if path.name in {
            "lead-schema.json",
            "index.json",
        }:
            continue

        try:
            lead = load_json(path)
        except Exception:
            continue

        if lead.get("lead_id") == lead_id:
            return path, lead

    raise FileNotFoundError(
        f"Lead not found: {lead_id}"
    )


def find_approval(approval_id):
    path = APPROVAL_DIR / f"{approval_id}.json"

    if not path.exists():
        raise FileNotFoundError(
            f"Approval not found: {path}"
        )

    return path, load_json(path)


def update_state():
    if not STATE_FILE.exists():
        return

    state = load_json(STATE_FILE)

    transition_state(state, "development")
    state["status"] = "project_active"

    # Model C: active_projects is a cumulative counter across in-flight
    # project records. Increment the existing count instead of
    # overwriting it so earlier projects are never lost.
    state["active_projects"] = state.get("active_projects", 0) + 1
    state["updated_at"] = utc_now()

    save_json(STATE_FILE, state)


def create_project(approval_id):
    assert_simulation_only()

    _, approval = find_approval(approval_id)

    if approval.get("status") != "APPROVED":
        raise RuntimeError(
            "Project creation blocked: approval status "
            f"is {approval.get('status')}, not APPROVED."
        )

    lead_id = approval.get("lead_id")

    if not lead_id:
        raise RuntimeError(
            "Approval record does not contain lead_id."
        )

    _, lead = find_lead(lead_id)

    # Fail-closed project creation loop scoping: a project may only be
    # created from an approval (and lead) that belongs to the current loop.
    # A missing approval/lead loop_id is treated as foreign, and a missing
    # state file fails closed. The guard runs before the duplicate-project
    # check and before any client/project/task/state mutation.
    if not STATE_FILE.exists():
        raise RuntimeError(
            "CROSS-LOOP PROJECT CREATION BLOCKED: approval "
            f"{approval_id} belongs to loop {approval.get('loop_id')} but "
            "the current state is missing. A project may only be created "
            "in a loop with live state."
        )

    state = load_json(STATE_FILE)

    if approval.get("loop_id") != state.get("loop_id"):
        raise RuntimeError(
            "CROSS-LOOP PROJECT CREATION BLOCKED: approval "
            f"{approval_id} belongs to loop {approval.get('loop_id')} but "
            f"current state is loop {state.get('loop_id')}. A project may "
            "only be created from an approval of the current loop."
        )

    if lead.get("loop_id") != state.get("loop_id"):
        raise RuntimeError(
            "CROSS-LOOP PROJECT CREATION BLOCKED: lead "
            f"{lead_id} belongs to loop {lead.get('loop_id')} but current "
            f"state is loop {state.get('loop_id')}. A project may only be "
            "created from a lead of the current loop."
        )

    project_id = f"project-{lead_id}"
    project_path = CLIENTS_DIR / f"{project_id}.json"

    if project_path.exists():
        print()
        print(f"⏭️ Skipped: project {project_id} already exists.")
        print("   No duplicate client/project/task records created.")
        print("   active_projects was NOT incremented.")
        return

    timestamp = utc_now()

    client_id = f"client-{lead_id}"

    client = {
        "client_id": client_id,
        "lead_id": lead_id,
        "name": lead.get("client", ""),
        "company": lead.get("client", ""),
        "source_url": lead.get("source_url", ""),
        "contact_channel": "",
        "contact_identifier": "",
        "status": "internal_project",
        "interest_level": "unknown",
        "notes": (
            "TEST WORKFLOW ONLY — client has not been contacted."
        ),
        "project_id": project_id,
        "created_at": timestamp,
        "updated_at": timestamp,
    }

    project = {
        "project_id": project_id,
        "client_id": client_id,
        "lead_id": lead_id,
        "project_name": lead.get("project", ""),
        "description": lead.get("problem", ""),
        "requirements": [
            lead.get("problem", "")
        ],
        "technology": lead.get("skills_required", []),
        "budget": lead.get("budget", ""),
        "currency": "USD",
        "status": "planning",
        "milestones": [
            {
                "id": "milestone-001",
                "name": "Requirements & Architecture",
                "status": "todo",
            },
            {
                "id": "milestone-002",
                "name": "Core Development",
                "status": "todo",
            },
            {
                "id": "milestone-003",
                "name": "Testing & Validation",
                "status": "todo",
            },
            {
                "id": "milestone-004",
                "name": "Delivery",
                "status": "todo",
            },
        ],
        "repository": "",
        "deployment_url": "",
        "deadline": "",
        "payment_status": "unpaid",
        "amount_received": 0,
        "created_at": timestamp,
        "updated_at": timestamp,
    }

    tasks = [
        {
            "task_id": f"task-{lead_id}-001",
            "title": "Requirements and architecture",
            "description": (
                "Define technical architecture and "
                "implementation requirements."
            ),
            "priority": "high",
        },
        {
            "task_id": f"task-{lead_id}-002",
            "title": "Backend and API implementation",
            "description": (
                "Implement backend services and required "
                "API integrations."
            ),
            "priority": "high",
        },
        {
            "task_id": f"task-{lead_id}-003",
            "title": "Frontend implementation",
            "description": (
                "Implement the required web dashboard "
                "and user-facing functionality."
            ),
            "priority": "high",
        },
        {
            "task_id": f"task-{lead_id}-004",
            "title": "AI integration",
            "description": (
                "Implement and validate the required "
                "AI functionality."
            ),
            "priority": "medium",
        },
        {
            "task_id": f"task-{lead_id}-005",
            "title": "Testing and validation",
            "description": (
                "Run tests and validate acceptance criteria."
            ),
            "priority": "high",
        },
    ]

    created_paths = []

    client_path = CLIENTS_DIR / f"{client_id}.json"
    project_path = CLIENTS_DIR / f"{project_id}.json"

    save_json(client_path, client)
    save_json(project_path, project)

    created_paths.extend([
        client_path,
        project_path,
    ])

    for task in tasks:
        task_record = {
            "task_id": task["task_id"],
            "project_id": project_id,
            "title": task["title"],
            "description": task["description"],
            "type": "development",
            "assigned_agent": "",
            "priority": task["priority"],
            "status": "todo",
            "dependencies": [],
            "repository": "",
            "branch": "",
            "files_changed": [],
            "tests_required": [],
            "acceptance_criteria": [],
            "created_at": timestamp,
            "started_at": "",
            "completed_at": "",
            "notes": (
                "INTERNAL TEST WORKFLOW ONLY. "
                "No real client authorization."
            ),
        }

        task_path = CLIENTS_DIR / f"{task['task_id']}.json"
        save_json(task_path, task_record)
        created_paths.append(task_path)

    update_state()

    print()
    print("🏢 3M SOFTWARE HOUSE — PROJECT ENGINE")
    print()
    print("✅ APPROVAL VERIFIED")
    print(f"   {approval_id}")
    print()
    print("👤 CLIENT RECORD")
    print(f"   {client_id}")
    print()
    print("💻 PROJECT RECORD")
    print(f"   {project_id}")
    print(f"   {project['project_name']}")
    print()
    print("📋 TASK QUEUE")
    print(f"   {len(tasks)} tasks created")
    print()
    print("🛑 SAFETY")
    print("   No client contacted.")
    print("   No proposal sent.")
    print("   No account created.")
    print("   No money spent.")
    print("   No production deployment.")
    print()
    print("Created files:")

    for path in created_paths:
        print(f"  - {path.relative_to(ROOT)}")

    print(f"  - {STATE_FILE.relative_to(ROOT)}")


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: "
            "python3 engine/project_engine.py "
            "<approval-id>"
        )
        sys.exit(1)

    try:
        create_project(sys.argv[1])
    except Exception as e:
        print(f"❌ ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
