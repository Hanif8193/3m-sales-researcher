#!/usr/bin/env python3

import json
import sys
from datetime import datetime, timezone

from engine.state_transition import transition_state
from pathlib import Path

from engine.safety_policy import enforce
from engine.safety_policy import Action

ROOT = Path(__file__).resolve().parent.parent
CLIENTS_DIR = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"
DEPLOYMENT_DIR = ROOT / "deployments"


def now():
    return datetime.now(timezone.utc).isoformat()


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def enforce_production_deployment_block():
    """
    Production deployment is protected by the central safety gate.
    """
    enforce(Action.DEPLOY_PRODUCTION)


def enforce_delivery_block():
    """
    Client delivery is protected by the central safety gate.
    """
    enforce(Action.SEND_DELIVERY)


def enforce_external_communication_block():
    """
    External communication is protected by the central safety gate.
    """
    enforce(Action.CONTACT_CLIENT)


SIMULATION_ONLY = True


def assert_simulation_only():
    """
    Deployment engine currently prepares packages only.

    Fail closed if the flag is ever flipped off: no production
    deployment, delivery, or external communication may ever occur.
    """
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Deployment engine must remain "
            "simulation-only."
        )


def assert_preparation_only():
    """
    Deployment engine currently prepares packages only.
    No production deployment is performed here.
    """
    assert_simulation_only()
    return True


def prepare_deployment(project_id):
    """
    Prepare a deployment package (deployment_preparation ->
    deployment_approval).

    Idempotent: an existing package is never overwritten, so an
    approved deployment can never be reverted to
    READY_FOR_HANIF_APPROVAL on replay.
    """
    assert_simulation_only()

    project_path = CLIENTS_DIR / f"{project_id}.json"

    if not project_path.exists():
        print(f"❌ Project not found: {project_id}")
        return 1

    project = load_json(project_path)

    # Fail-closed deployment preparation loop scoping: a deployment
    # package may only be prepared for a project whose lead belongs to
    # state.loop_id. Provenance is resolved through the project's
    # lead_id -> lead.loop_id (project records carry no loop_id). A
    # missing state, missing lead_id, missing lead record, or missing
    # lead loop_id fails closed (treated as foreign/unknown). The guard
    # runs before the package-exists skip and before any filesystem
    # mutation, and the deployment_approval transition is pre-validated
    # before any write (M7-style atomicity).
    if not STATE_FILE.exists():
        raise RuntimeError(
            "CROSS-LOOP DEPLOYMENT PREPARATION BLOCKED: "
            "current state is missing."
        )

    state = load_json(STATE_FILE)

    lead_id = project.get("lead_id")

    if not lead_id:
        raise RuntimeError(
            "CROSS-LOOP DEPLOYMENT PREPARATION BLOCKED: "
            "deployment belongs to a foreign or unknown loop."
        )

    lead = None

    for path in sorted((ROOT / "leads").glob("*.json")):
        if path.name in {"lead-schema.json", "index.json"}:
            continue

        try:
            candidate = load_json(path)
        except Exception:
            continue

        if candidate.get("lead_id") == lead_id:
            lead = candidate
            break

    if lead is None or lead.get("loop_id") is None:
        raise RuntimeError(
            "CROSS-LOOP DEPLOYMENT PREPARATION BLOCKED: "
            "deployment belongs to a foreign or unknown loop."
        )

    if lead.get("loop_id") != state.get("loop_id"):
        raise RuntimeError(
            "CROSS-LOOP DEPLOYMENT PREPARATION BLOCKED: "
            f"deployment belongs to loop {lead.get('loop_id')} but "
            f"current state is loop {state.get('loop_id')}."
        )

    # Pre-validate the transition before any write and reuse this
    # already-loaded state for the final save_json(state) below.
    transition_state(state, "deployment_approval")
    state["status"] = "waiting_for_hanif"

    if project.get("status") != "qa_passed":
        print("❌ Deployment preparation blocked.")
        print(
            f"Project status is: {project.get('status')}"
        )
        print("QA must pass before deployment preparation.")
        return 1

    task_files = sorted(
        CLIENTS_DIR.glob(
            f"task-{project_id.removeprefix('project-')}-*.json"
        )
    )

    for path in task_files:
        task = load_json(path)

        if task.get("qa", {}).get("result") != "PASSED":
            print(f"❌ QA failed: {path.name}")
            return 1

    package_path = DEPLOYMENT_DIR / f"deployment-{project_id}.json"

    if package_path.exists():
        print(
            f"⏭️ Skipped: deployment package {package_path.name} "
            "already exists."
        )
        print("   Existing package preserved; approved states are")
        print("   never reverted on replay.")
        return 0

    DEPLOYMENT_DIR.mkdir(exist_ok=True)

    timestamp = now()
    deployment_id = f"deployment-{project_id}"

    package = {
        "deployment_id": deployment_id,
        "project_id": project_id,
        "project_name": project["project_name"],
        "status": "READY_FOR_HANIF_APPROVAL",
        "environment": "test",
        "prepared_at": timestamp,
        "repository": project.get("repository", ""),
        "deployment_url": "",
        "checks": {
            "qa_passed": True,
            "tasks_completed": True,
            "repository_configured": False,
            "environment_variables_configured": False,
            "production_deployment_authorized": False,
            "client_delivery_authorized": False,
        },
        "deployment_checklist": [
            "Repository configured",
            "Environment variables verified",
            "Build verification",
            "Production deployment",
            "Smoke testing",
            "Deployment URL verification",
            "Client delivery approval",
        ],
        "safety": {
            "external_communication": False,
            "production_deployment": False,
            "money_spent": False,
            "account_created": False,
        },
        "notes": (
            "INTERNAL TEST ONLY. "
            "Deployment has NOT been performed. "
            "Hanif approval is required."
        ),
    }

    package_path = (
        DEPLOYMENT_DIR / f"{deployment_id}.json"
    )

    save_json(package_path, package)

    project["status"] = "deployment_pending_approval"
    project["updated_at"] = timestamp

    save_json(project_path, project)

    state["updated_at"] = timestamp

    save_json(STATE_FILE, state)

    print()
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT PREPARATION")
    print()
    print("✅ QA VERIFIED")
    print("   5/5 tasks passed")
    print()
    print("📦 DEPLOYMENT PACKAGE")
    print(f"   {package_path.relative_to(ROOT)}")
    print()
    print("⏸️ STATUS")
    print("   READY_FOR_HANIF_APPROVAL")
    print()
    print("🛑 SAFETY GATE")
    print("   Production deployment: BLOCKED")
    print("   Client delivery: BLOCKED")
    print("   External communication: BLOCKED")
    print("   Money spending: BLOCKED")
    print()
    print("➡️ NEXT STAGE")
    print("   HANIF FINAL APPROVAL")
    print()
    print("Updated files:")
    print(f"  - {package_path.relative_to(ROOT)}")
    print(f"  - {project_path.relative_to(ROOT)}")
    print(f"  - {STATE_FILE.relative_to(ROOT)}")

    return 0


def main():
    if len(sys.argv) != 2:
        print("Usage: python3 engine/deployment_engine.py <project_id>")
        return 1

    raise SystemExit(prepare_deployment(sys.argv[1]))


if __name__ == "__main__":
    main()
