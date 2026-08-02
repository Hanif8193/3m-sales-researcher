#!/usr/bin/env python3

import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def now():
    return datetime.now(timezone.utc).isoformat()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    timestamp = now()

    # ---------------------------------------------------------
    # 1. SIMULATE HANIF APPROVAL
    # ---------------------------------------------------------

    approval_path = ROOT / "approvals" / "approval-001-001.json"
    approval = load(approval_path)

    approval["status"] = "APPROVED"
    approval["reviewed_at"] = timestamp
    approval["reviewer"] = "Hanif"
    approval["decision_notes"] = (
        "TEST ONLY — simulated approval. "
        "No real proposal was sent."
    )

    save(approval_path, approval)

    # ---------------------------------------------------------
    # 2. CREATE MOCK CLIENT
    # ---------------------------------------------------------

    client = {
        "client_id": "client-001",
        "lead_id": "lead-001-001",
        "name": "Demo Contact",
        "company": "Demo SaaS Company",
        "source_url": "https://example.com/demo-saas-request",
        "contact_channel": "test",
        "contact_identifier": "TEST-ONLY",
        "status": "interested",
        "interest_level": "high",
        "notes": "TEST DATA — simulated interested client.",
        "project_id": "project-001",
        "created_at": timestamp,
        "updated_at": timestamp,
    }

    client_path = ROOT / "clients" / "client-001.json"
    save(client_path, client)

    # ---------------------------------------------------------
    # 3. CREATE MOCK PROJECT
    # ---------------------------------------------------------

    project = {
        "project_id": "project-001",
        "client_id": "client-001",
        "lead_id": "lead-001-001",
        "project_name": "AI Customer Support Dashboard",
        "description": (
            "TEST DATA — simulated project for workflow testing."
        ),
        "requirements": [
            "AI customer support dashboard",
            "API integration",
            "Authentication",
            "Database integration",
        ],
        "technology": [
            "Next.js",
            "TypeScript",
            "Python",
            "FastAPI",
            "AI integration",
            "APIs",
            "Database",
        ],
        "budget": "$1500-$2500",
        "currency": "USD",
        "status": "development",
        "milestones": [
            "Discovery",
            "Backend/API",
            "Frontend",
            "AI integration",
            "Testing",
            "Deployment",
        ],
        "repository": "",
        "deployment_url": "",
        "deadline": "",
        "payment_status": "unpaid",
        "amount_received": 0,
        "created_at": timestamp,
        "updated_at": timestamp,
    }

    project_path = ROOT / "clients" / "project-001.json"
    save(project_path, project)

    # ---------------------------------------------------------
    # 4. CREATE DEVELOPMENT TASKS
    # ---------------------------------------------------------

    tasks = [
        {
            "task_id": "task-001",
            "title": "Project setup",
            "description": "Initialize the application structure.",
            "priority": "high",
        },
        {
            "task_id": "task-002",
            "title": "Backend API",
            "description": "Build FastAPI backend and required endpoints.",
            "priority": "high",
        },
        {
            "task_id": "task-003",
            "title": "Frontend dashboard",
            "description": "Build the Next.js/TypeScript dashboard.",
            "priority": "high",
        },
        {
            "task_id": "task-004",
            "title": "AI integration",
            "description": "Integrate the AI customer-support workflow.",
            "priority": "medium",
        },
        {
            "task_id": "task-005",
            "title": "Testing",
            "description": "Run automated and integration tests.",
            "priority": "medium",
        },
    ]

    task_paths = []

    for task in tasks:
        task_record = {
            "task_id": task["task_id"],
            "project_id": "project-001",
            "title": task["title"],
            "description": task["description"],
            "type": "development",
            "assigned_agent": "development-agent",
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
            "notes": "TEST ONLY — no real development performed.",
        }

        path = ROOT / "clients" / f"{task['task_id']}.json"
        save(path, task_record)
        task_paths.append(path)

    # ---------------------------------------------------------
    # 5. SIMULATE PAYMENT
    # ---------------------------------------------------------

    finance = {
        "transaction_id": "transaction-001",
        "project_id": "project-001",
        "client_id": "client-001",
        "type": "payment",
        "status": "pending",
        "amount": 2000,
        "currency": "USD",
        "description": (
            "TEST ONLY — simulated project payment."
        ),
        "invoice_id": "invoice-001",
        "payment_method": "test",
        "transaction_reference": "TEST-ONLY",
        "due_date": "",
        "paid_at": "",
        "created_at": timestamp,
        "notes": "No real money received.",
    }

    finance_path = ROOT / "clients" / "transaction-001.json"
    save(finance_path, finance)

    # ---------------------------------------------------------
    # 6. OUTPUT
    # ---------------------------------------------------------

    print()
    print("🏢 3M SOFTWARE HOUSE — PROJECT WORKFLOW TEST")
    print()
    print("✅ Approval:")
    print("   APPROVED (SIMULATION ONLY)")
    print()
    print("👤 Client:")
    print("   client-001 — Demo SaaS Company")
    print()
    print("💻 Project:")
    print("   project-001 — AI Customer Support Dashboard")
    print()
    print("📋 Tasks:")
    print(f"   {len(tasks)} development tasks created")
    print()
    print("💰 Finance:")
    print("   $2,000 USD — PENDING (SIMULATION ONLY)")
    print()
    print("🛑 SAFETY")
    print("   No real client contacted.")
    print("   No proposal sent.")
    print("   No account created.")
    print("   No real payment received.")
    print()
    print("Created files:")

    print(f"  - {approval_path.relative_to(ROOT)}")
    print(f"  - {client_path.relative_to(ROOT)}")
    print(f"  - {project_path.relative_to(ROOT)}")

    for path in task_paths:
        print(f"  - {path.relative_to(ROOT)}")

    print(f"  - {finance_path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
