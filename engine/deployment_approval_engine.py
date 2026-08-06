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


def find_approval_for_lead(lead_id):
    """
    Locate the approval record for a lead (by lead_id or id pattern),
    mirroring lifecycle_engine.find_approval_for_lead.

    Returns None when no record exists. Callers must treat a missing,
    non-APPROVED, or foreign-loop approval as invalid/expired.
    """
    lead_patterns = {
        f"approval-{lead_id}",
        f"approval-lead-{lead_id}",
    }

    for path in sorted((ROOT / "approvals").glob("*.json")):
        if path.name == "approval-schema.json":
            continue

        try:
            approval = load(path)
        except Exception:
            continue

        if approval.get("lead_id") == lead_id:
            return approval

        if approval.get("approval_id") in lead_patterns:
            return approval

    return None


def write_audit(audit):
    """
    Persist a deployment execution audit record into state/audit/.

    Every current-loop deployment attempt (success or rejection) is
    recorded so execution decisions are traceable. Cross-loop security
    blocks are rejected before provenance is established and therefore
    never write an audit record (a foreign attempt must not mutate the
    current loop's state).
    """
    audit_dir = ROOT / "state" / "audit"
    audit_dir.mkdir(parents=True, exist_ok=True)
    save(audit_dir / f"{audit['audit_id']}.json", audit)


SIMULATION_ONLY = True


def assert_simulation_only():
    """Deployment approval must remain simulation-only and fail closed."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Deployment approval engine must "
            "remain simulation-only."
        )


def approve_deployment(deployment_id):
    """
    Approve (simulate) a deployment for execution.

    Fail-closed execution guard: the deployment artifact must exist, its
    project's lead must belong to state.loop_id, the deployment must be
    awaiting approval, its artifact metadata must be consistent, its
    bound approval must be valid (exists, APPROVED, current loop), and
    the delivery_preparation transition must be legal — all before any
    write. Every current-loop attempt is recorded in a deployment audit
    record (success and rejection); cross-loop blocks write nothing.
    """
    assert_simulation_only()

    audit = {
        "audit_id": f"deployment-audit-{deployment_id}",
        "deployment_id": deployment_id,
        "approval_id": None,
        "lead_id": None,
        "project_id": None,
        "loop_id": None,
        "deployment_status": None,
        "stage": None,
        "validation_results": {},
        "failure_reason": None,
        "result": None,
        "event": None,
        "source": "deployment_approval_engine",
        "mode": "SIMULATION",
        "simulation": True,
        "external_communication": False,
        "created_at": now(),
        "notes": (
            "SIMULATION ONLY. No production deployment, client "
            "delivery, or external communication was performed."
        ),
    }

    try:
        _run_approval(deployment_id, audit)
    except Exception as exc:
        audit["result"] = "REJECTED"
        audit["event"] = "DEPLOYMENT_ATTEMPT_REJECTED"
        audit["failure_reason"] = str(exc)

        if audit["loop_id"] is not None:
            write_audit(audit)

        raise


def _run_approval(deployment_id, audit):
    deployment_path = DEPLOYMENTS / f"{deployment_id}.json"

    if not deployment_path.exists():
        raise FileNotFoundError(
            f"Deployment not found: {deployment_path}"
        )

    deployment = load(deployment_path)
    audit["deployment_status"] = deployment.get("status")

    project_id = deployment.get("project_id")
    if not project_id:
        raise ValueError("Deployment is missing project_id.")

    audit["project_id"] = project_id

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
    # any deployment/project/state/audit mutation.
    lead_loop_id = resolve_lead_loop_id(project)

    if not STATE_FILE.exists():
        raise RuntimeError(
            "CROSS-LOOP DEPLOYMENT APPROVAL BLOCKED: deployment belongs to "
            f"loop {lead_loop_id} but the current state is missing. A "
            "deployment may only be approved in a loop with live state."
        )

    state = load(STATE_FILE)
    audit["stage"] = state.get("stage")

    if lead_loop_id != state.get("loop_id"):
        raise RuntimeError(
            "CROSS-LOOP DEPLOYMENT APPROVAL BLOCKED: deployment belongs to "
            f"loop {lead_loop_id} but current state is loop "
            f"{state.get('loop_id')}."
        )

    # Provenance established: this is a current-loop attempt. From here on
    # every outcome is recorded in the deployment audit trail.
    audit["loop_id"] = state.get("loop_id")

    lead_id = project.get("lead_id", "").strip()
    audit["lead_id"] = lead_id or None

    if deployment["status"] != "READY_FOR_HANIF_APPROVAL":
        raise ValueError(
            f"Deployment is not awaiting approval. "
            f"Current status: {deployment['status']}"
        )

    audit["validation_results"]["awaiting_approval"] = True

    if deployment["deployment_id"] != f"deployment-{project_id}":
        raise ValueError(
            "Deployment artifact metadata is inconsistent: "
            f"deployment_id {deployment['deployment_id']!r} does not match "
            f"project {project_id!r}."
        )

    if project.get("project_id") != project_id:
        raise ValueError(
            "Deployment artifact metadata is inconsistent: "
            f"project record id {project.get('project_id')!r} does not "
            f"match deployment project_id {project_id!r}."
        )

    audit["validation_results"]["artifact_metadata_consistent"] = True

    if not deployment["checks"]["qa_passed"]:
        raise ValueError("QA has not passed.")

    if not deployment["checks"]["tasks_completed"]:
        raise ValueError("All tasks are not completed.")

    audit["validation_results"]["qa_verified"] = True

    approval = find_approval_for_lead(lead_id)
    audit["approval_id"] = approval.get("approval_id") if approval else None

    if approval is None or approval.get("status") != "APPROVED":
        raise RuntimeError(
            "DEPLOYMENT EXECUTION BLOCKED: deployment "
            f"{deployment_id} has no valid approval for lead {lead_id}. "
            "The approval is expired, missing, or not APPROVED."
        )

    if approval.get("loop_id") != state.get("loop_id"):
        raise RuntimeError(
            "DEPLOYMENT EXECUTION BLOCKED: deployment "
            f"{deployment_id} has a stale approval "
            f"{audit['approval_id']} from loop {approval.get('loop_id')} "
            f"but current state is loop {state.get('loop_id')}."
        )

    audit["validation_results"]["approval_valid"] = True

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

    audit["deployment_status"] = "APPROVED_FOR_DEPLOYMENT"
    audit["result"] = "APPROVED"
    audit["event"] = "DEPLOYMENT_APPROVED"
    write_audit(audit)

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
