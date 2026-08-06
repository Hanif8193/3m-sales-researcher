#!/usr/bin/env python3

import json
import sys
from datetime import datetime, timezone

from engine.state_transition import transition_state
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEPLOYMENTS = ROOT / "deployments"
CLIENTS = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def now():
    return datetime.now(timezone.utc).isoformat()


def find_lead(lead_id):
    for path in (ROOT / "leads").glob("*.json"):
        try:
            lead = load(path)
        except Exception:
            continue

        if lead.get("lead_id") == lead_id:
            return path, lead

    raise FileNotFoundError(
        f"Lead not found: {lead_id}"
    )


def resolve_lead_loop_id(project):
    lead_id = project.get("lead_id", "").strip()

    if not lead_id:
        return None

    try:
        _, lead = find_lead(lead_id)
    except Exception:
        return None

    return lead.get("loop_id")


SIMULATION_ONLY = True


def assert_simulation_only():
    """Deployment approval must remain simulation-only and fail closed."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Deployment approval engine must "
            "remain simulation-only."
        )


def approve_deployment(deployment_id):
    assert_simulation_only()

    deployment_path = DEPLOYMENTS / f"{deployment_id}.json"

    if not deployment_path.exists():
        raise FileNotFoundError(
            f"Deployment not found: {deployment_path}"
        )

    deployment = load(deployment_path)

    project_id = deployment.get("project_id")
    if not project_id:
        raise ValueError("Deployment is missing project_id.")

    project_path = CLIENTS / f"{project_id}.json"
    if not project_path.exists():
        raise FileNotFoundError(
            f"Project record not found: {project_path}"
        )

    project = load(project_path)

    # Fail-closed deployment approval loop scoping: a deployment may only be
    # approved when its project's lead belongs to the current loop. A missing
    # project lead_id, missing lead record, or missing lead loop_id is treated
    # as foreign, and a missing state file fails closed. The guard runs before
    # any deployment/project/state mutation.
    lead_loop_id = resolve_lead_loop_id(project)

    if not STATE_FILE.exists():
        raise RuntimeError(
            "CROSS-LOOP DEPLOYMENT APPROVAL BLOCKED: deployment belongs to "
            f"loop {lead_loop_id} but the current state is missing. A "
            "deployment may only be approved in a loop with live state."
        )

    state = load(STATE_FILE)

    if lead_loop_id != state.get("loop_id"):
        raise RuntimeError(
            "CROSS-LOOP DEPLOYMENT APPROVAL BLOCKED: deployment belongs to "
            f"loop {lead_loop_id} but current state is loop "
            f"{state.get('loop_id')}."
        )

    if deployment["status"] != "READY_FOR_HANIF_APPROVAL":
        raise ValueError(
            f"Deployment is not awaiting approval. "
            f"Current status: {deployment['status']}"
        )

    if not deployment["checks"]["qa_passed"]:
        raise ValueError("QA has not passed.")

    if not deployment["checks"]["tasks_completed"]:
        raise ValueError("All tasks are not completed.")

    # All validation passed. Perform the state transition before any write
    # so an illegal transition can never leave a partially committed
    # approval (deployment/project written but the state not advanced).
    # Reuses the already-loaded state.
    state["status"] = "deployment_approved"
    transition_state(state, "delivery_preparation")
    state["updated_at"] = now()

    deployment["status"] = "APPROVED_FOR_DEPLOYMENT"
    deployment["approved_at"] = now()
    deployment["approved_by"] = "Hanif"

    deployment["checks"]["production_deployment_authorized"] = False
    deployment["checks"]["client_delivery_authorized"] = False

    deployment["safety"]["production_deployment"] = False
    deployment["safety"]["external_communication"] = False

    deployment["notes"] = (
        "TEST APPROVAL ONLY. "
        "Production deployment and client delivery remain blocked."
    )

    save(deployment_path, deployment)

    project["status"] = "deployment_approved"
    project["updated_at"] = now()
    project["repository"] = deployment.get("repository", project.get("repository", ""))
    project["deployment_url"] = deployment.get("deployment_url", project.get("deployment_url", ""))
    project["notes"] = (
        "SIMULATION ONLY. Deployment approval recorded internally. "
        "Production deployment and client delivery remain blocked."
    )
    save(project_path, project)

    save(STATE_FILE, state)

    print()
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT APPROVAL ENGINE")
    print()
    print("Deployment ID:")
    print(f"   {deployment_id}")
    print()
    print("Previous:")
    print("   READY_FOR_HANIF_APPROVAL")
    print()
    print("Decision:")
    print("   APPROVED (SIMULATION ONLY)")
    print()
    print("✅ INTERNAL DEPLOYMENT APPROVAL RECORDED")
    print()
    print("🛑 SAFETY")
    print("Production deployment NOT performed.")
    print("Client delivery NOT authorized.")
    print("No external communication.")
    print("No money spent.")
    print()
    print("➡️ NEXT STAGE")
    print("DELIVERY / FINANCE WORKFLOW")
    print()
    print(f"Updated: {deployment_path.relative_to(ROOT)}")
    print(f"Updated: {project_path.relative_to(ROOT)}")
    print(f"Updated: {STATE_FILE.relative_to(ROOT)}")
    print()


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 engine/deployment_approval_engine.py "
            "<deployment-id>"
        )
        sys.exit(1)

    try:
        approve_deployment(sys.argv[1])
    except Exception as e:
        print(f"❌ ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
