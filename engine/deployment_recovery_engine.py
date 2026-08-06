#!/usr/bin/env python3

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from engine.state_transition import rollback_state

ROOT = Path(__file__).resolve().parent.parent
DEPLOYMENTS = ROOT / "deployments"
CLIENTS = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"
RECOVERY_DIR = ROOT / "state" / "recovery"
AUDIT_DIR = ROOT / "state" / "audit"

READY_FOR_HANIF_APPROVAL = "READY_FOR_HANIF_APPROVAL"
APPROVED_FOR_DEPLOYMENT = "APPROVED_FOR_DEPLOYMENT"
FAILED = "FAILED"

# The only valid rollback target: a rolled-back deployment must return to
# the Hanif approval gate, never to an executed state.
ROLLBACK_TARGET = READY_FOR_HANIF_APPROVAL

# Fail-closed guard tokens (mirror the M8-M11 deployment guards).
CROSS_LOOP_BLOCKED = "CROSS-LOOP DEPLOYMENT RECOVERY BLOCKED"
RECOVERY_BLOCKED = "DEPLOYMENT RECOVERY BLOCKED"
ILLEGAL_ROLLBACK = "ILLEGAL ROLLBACK TRANSITION"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)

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


SIMULATION_ONLY = True


def assert_simulation_only():
    """Deployment recovery must remain simulation-only and fail closed."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Deployment recovery engine must "
            "remain simulation-only."
        )


# ---------------------------------------------------------------------------
# AUDIT TRAIL
# ---------------------------------------------------------------------------
#
# Every current-loop rollback/recovery attempt (success AND rejection) is
# recorded under state/audit/. Cross-loop / missing-state blocks happen
# before provenance is established and therefore write NO audit record (a
# foreign attempt must not mutate the current loop's tree).

AUDIT_PREFIXES = {
    "FAILURE_RECORDED": "failure-audit",
    "ROLLBACK": "rollback-audit",
}


def _audit_record(deployment_id):
    return {
        "audit_id": None,
        "operation_type": None,
        "deployment_id": deployment_id,
        "project_id": None,
        "lead_id": None,
        "loop_id": None,
        "stage": None,
        "previous_state": None,
        "new_state": None,
        "result": None,
        "rejection_reason": None,
        "source": "deployment_recovery_engine",
        "mode": "SIMULATION",
        "simulation": True,
        "external_communication": False,
        "created_at": now(),
        "notes": (
            "SIMULATION ONLY. No production deployment, live-system "
            "rollback, or external communication was performed."
        ),
    }


def write_audit(audit):
    prefix = AUDIT_PREFIXES[audit["operation_type"]]
    audit_id = f"{prefix}-{audit['deployment_id']}"
    audit["audit_id"] = audit_id
    save(AUDIT_DIR / f"{audit_id}.json", audit)


def _fail_current_loop_audit(audit, exc):
    audit["result"] = "REJECTED"
    audit["rejection_reason"] = str(exc)

    if audit["loop_id"] is not None:
        write_audit(audit)

    raise exc


# ---------------------------------------------------------------------------
# GUARDS
# ---------------------------------------------------------------------------

def _load_artifact(deployment_id):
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

    return deployment_path, deployment, project_path, project


def _resolve_current_loop(project, deployment_id):
    """
    Fail-closed recovery loop scoping: a deployment may only be recovered
    when its project's lead belongs to state.loop_id. A missing project
    lead_id, missing lead record, or missing lead loop_id is treated as
    foreign, and a missing state file fails closed. The guard runs before
    any deployment/project/state/recovery/audit mutation.
    """
    lead_loop_id = resolve_lead_loop_id(project)

    if not STATE_FILE.exists():
        raise RuntimeError(
            f"{CROSS_LOOP_BLOCKED}: deployment {deployment_id} belongs to "
            f"loop {lead_loop_id} but the current state is missing. A "
            "deployment may only be recovered in a loop with live state."
        )

    state = load(STATE_FILE)

    if lead_loop_id != state.get("loop_id"):
        raise RuntimeError(
            f"{CROSS_LOOP_BLOCKED}: deployment {deployment_id} belongs to "
            f"loop {lead_loop_id} but current state is loop "
            f"{state.get('loop_id')}."
        )

    return state


def _require_deployment_audit(deployment_id):
    """
    Recovery without an audit entry is not permitted: a deployment may only
    be failed/recovered when its execution audit record exists.
    """
    audit_path = AUDIT_DIR / f"deployment-audit-{deployment_id}.json"

    if not audit_path.exists():
        raise RuntimeError(
            f"{RECOVERY_BLOCKED}: deployment {deployment_id} has no "
            "deployment audit entry. Recovery without an audit entry is "
            "not permitted."
        )


def _require_valid_approval(lead_id, loop_id, deployment_id):
    approval = find_approval_for_lead(lead_id)

    if approval is None or approval.get("status") != "APPROVED":
        raise RuntimeError(
            f"{RECOVERY_BLOCKED}: deployment {deployment_id} has no valid "
            f"approval for lead {lead_id}. The approval is expired, "
            "missing, or not APPROVED."
        )

    if approval.get("loop_id") != loop_id:
        raise RuntimeError(
            f"{RECOVERY_BLOCKED}: deployment {deployment_id} has a stale "
            f"approval {approval.get('approval_id')} from loop "
            f"{approval.get('loop_id')} but current state is loop "
            f"{loop_id}."
        )


# ---------------------------------------------------------------------------
# FAILURE RECORDING
# ---------------------------------------------------------------------------

def record_deployment_failure(deployment_id, failure_stage, failure_reason):
    """
    Record a controlled failure for an executing deployment.

    Only an APPROVED_FOR_DEPLOYMENT deployment may record a failure (a
    deployment fails during execution, never before approval). The failure
    is captured (failure stage, failure reason, deployment_id, loop_id,
    recovery action, recovery timestamp) in a state/recovery/ record and
    the deployment is marked FAILED. Every current-loop attempt is
    recorded in a recovery audit; cross-loop blocks write nothing.
    """
    assert_simulation_only()

    audit = _audit_record(deployment_id)
    audit["operation_type"] = "FAILURE_RECORDED"

    try:
        _run_failure(deployment_id, failure_stage, failure_reason, audit)
    except Exception as exc:
        _fail_current_loop_audit(audit, exc)


def _run_failure(deployment_id, failure_stage, failure_reason, audit):
    if not failure_stage or not str(failure_stage).strip():
        raise ValueError("failure_stage is required.")

    if not failure_reason or not str(failure_reason).strip():
        raise ValueError("failure_reason is required.")

    deployment_path, deployment, _, project = _load_artifact(deployment_id)
    audit["project_id"] = deployment.get("project_id")

    state = _resolve_current_loop(project, deployment_id)

    # Provenance established: this is a current-loop attempt. From here on
    # every outcome is recorded in the recovery audit trail.
    audit["stage"] = state.get("stage")
    audit["loop_id"] = state.get("loop_id")

    lead_id = project.get("lead_id", "").strip()
    audit["lead_id"] = lead_id or None

    _require_deployment_audit(deployment_id)

    if deployment["status"] != APPROVED_FOR_DEPLOYMENT:
        raise RuntimeError(
            f"{RECOVERY_BLOCKED}: deployment {deployment_id} is not "
            f"executing. Current status: {deployment['status']}. Only an "
            "APPROVED_FOR_DEPLOYMENT deployment may record a failure."
        )

    timestamp = now()

    deployment["status"] = FAILED
    deployment["failure_stage"] = failure_stage
    deployment["failure_reason"] = failure_reason
    deployment["recovery_action"] = "ROLLBACK"
    deployment["updated_at"] = timestamp

    save(deployment_path, deployment)

    recovery_id = f"deployment-recovery-{deployment_id}"

    recovery = {
        "recovery_id": recovery_id,
        "deployment_id": deployment_id,
        "project_id": project["project_id"],
        "loop_id": state.get("loop_id"),
        "failure_stage": failure_stage,
        "failure_reason": failure_reason,
        "recovery_action": "ROLLBACK",
        "status": "FAILED",
        "created_at": timestamp,
        "recovered_at": "",
        "mode": "SIMULATION",
        "safety": {
            "external_communication": False,
            "production_deployment": False,
            "money_spent": False,
            "account_created": False,
        },
        "notes": (
            "SIMULATION ONLY. Failure recorded internally. No production "
            "deployment or live rollback was performed."
        ),
    }

    save(RECOVERY_DIR / f"{recovery_id}.json", recovery)

    audit["previous_state"] = APPROVED_FOR_DEPLOYMENT
    audit["new_state"] = FAILED
    audit["result"] = "SUCCESS"
    write_audit(audit)

    print()
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT FAILURE RECOVERY")
    print()
    print("Deployment ID:")
    print(f"   {deployment_id}")
    print()
    print("Failure Stage:")
    print(f"   {failure_stage}")
    print()
    print("Failure Reason:")
    print(f"   {failure_reason}")
    print()
    print("Recovery Action:")
    print("   ROLLBACK (SIMULATION ONLY)")
    print()
    print("✅ INTERNAL FAILURE RECORDED")
    print()
    print("🛑 SAFETY")
    print("Production deployment NOT performed.")
    print("No live-system rollback performed.")
    print("No external communication.")
    print("No money spent.")
    print()
    print(f"Updated: {deployment_path.relative_to(ROOT)}")
    print(f"Updated: state/recovery/{recovery_id}.json")
    print()


# ---------------------------------------------------------------------------
# ROLLBACK
# ---------------------------------------------------------------------------

def rollback_deployment(deployment_id, rollback_target=ROLLBACK_TARGET,
                        reason=""):
    """
    Roll back an approved or failed deployment to READY_FOR_HANIF_APPROVAL.

    Fail-closed rollback safety guard: the deployment artifact must exist,
    its project's lead must belong to state.loop_id, the rollback target
    must be the sole valid target, the deployment must have an audit entry
    and a valid current-loop APPROVED approval, and the deployment state
    must allow rollback (APPROVED_FOR_DEPLOYMENT or FAILED) — all before
    any write. The delivery_preparation -> deployment_approval rollback
    transition is pre-validated via rollback_state before any write.
    Every current-loop attempt is recorded in a rollback audit record
    (success and rejection); cross-loop blocks write nothing.
    """
    assert_simulation_only()

    audit = _audit_record(deployment_id)
    audit["operation_type"] = "ROLLBACK"

    try:
        _run_rollback(deployment_id, rollback_target, reason, audit)
    except Exception as exc:
        _fail_current_loop_audit(audit, exc)


def _run_rollback(deployment_id, rollback_target, reason, audit):
    deployment_path, deployment, project_path, project = _load_artifact(
        deployment_id)
    audit["project_id"] = deployment.get("project_id")
    audit["previous_state"] = deployment.get("status")

    state = _resolve_current_loop(project, deployment_id)

    # Provenance established: this is a current-loop attempt. From here on
    # every outcome is recorded in the recovery audit trail.
    audit["stage"] = state.get("stage")
    audit["loop_id"] = state.get("loop_id")

    lead_id = project.get("lead_id", "").strip()
    audit["lead_id"] = lead_id or None

    if rollback_target != ROLLBACK_TARGET:
        raise RuntimeError(
            f"{RECOVERY_BLOCKED}: deployment {deployment_id} has an "
            f"invalid rollback target {rollback_target!r}. The only valid "
            f"rollback target is {ROLLBACK_TARGET!r}."
        )

    _require_deployment_audit(deployment_id)

    _require_valid_approval(lead_id, state.get("loop_id"), deployment_id)

    previous_state = deployment["status"]

    if previous_state == READY_FOR_HANIF_APPROVAL:
        raise RuntimeError(
            f"{RECOVERY_BLOCKED}: deployment {deployment_id} is already "
            f"{READY_FOR_HANIF_APPROVAL}. Duplicate rollback is not "
            "permitted."
        )

    if previous_state not in (APPROVED_FOR_DEPLOYMENT, FAILED):
        raise RuntimeError(
            f"{RECOVERY_BLOCKED}: deployment {deployment_id} is in state "
            f"{previous_state}, which does not allow rollback. Rollback is "
            "only permitted from APPROVED_FOR_DEPLOYMENT or FAILED."
        )

    # All validation passed. Pre-validate the rollback transition before
    # any write so an illegal rollback can never leave a partially
    # committed recovery (deployment/project written but the state not
    # rolled back). Reuses the already-loaded state.
    state["status"] = "waiting_for_hanif"
    rollback_state(state, "deployment_approval")

    timestamp = now()

    deployment["status"] = READY_FOR_HANIF_APPROVAL
    deployment["approved_at"] = ""
    deployment["approved_by"] = ""
    deployment["rolled_back_at"] = timestamp
    deployment["recovery_action"] = "ROLLBACK"
    deployment["updated_at"] = timestamp
    deployment["notes"] = (
        "ROLLED BACK (SIMULATION ONLY). Deployment returned to "
        "READY_FOR_HANIF_APPROVAL. No production deployment or client "
        "delivery was performed."
    )

    save(deployment_path, deployment)

    project["status"] = "deployment_pending_approval"
    project["updated_at"] = timestamp

    save(project_path, project)

    save(STATE_FILE, state)

    recovery_id = f"deployment-recovery-{deployment_id}"
    recovery_path = RECOVERY_DIR / f"{recovery_id}.json"

    if recovery_path.exists():
        recovery = load(recovery_path)
        recovery["status"] = "ROLLED_BACK"
        recovery["recovery_action"] = "ROLLBACK"
        recovery["recovered_at"] = timestamp
    else:
        recovery = {
            "recovery_id": recovery_id,
            "deployment_id": deployment_id,
            "project_id": project["project_id"],
            "loop_id": state.get("loop_id"),
            "failure_stage": "deployment_execution",
            "failure_reason": reason or "HANIF INITIATED ROLLBACK",
            "recovery_action": "ROLLBACK",
            "status": "ROLLED_BACK",
            "created_at": timestamp,
            "recovered_at": timestamp,
            "mode": "SIMULATION",
            "safety": {
                "external_communication": False,
                "production_deployment": False,
                "money_spent": False,
                "account_created": False,
            },
            "notes": (
                "SIMULATION ONLY. Rollback recorded internally. No "
                "production deployment or live-system rollback was "
                "performed."
            ),
        }

    save(recovery_path, recovery)

    audit["previous_state"] = previous_state
    audit["new_state"] = READY_FOR_HANIF_APPROVAL
    audit["result"] = "SUCCESS"
    write_audit(audit)

    print()
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT ROLLBACK SAFETY")
    print()
    print("Deployment ID:")
    print(f"   {deployment_id}")
    print()
    print("Previous:")
    print(f"   {previous_state}")
    print()
    print("Decision:")
    print(f"   ROLLED BACK -> {READY_FOR_HANIF_APPROVAL} (SIMULATION ONLY)")
    print()
    print("✅ INTERNAL ROLLBACK RECORDED")
    print()
    print("🛑 SAFETY")
    print("Production deployment NOT performed.")
    print("No live-system rollback performed.")
    print("Client delivery NOT authorized.")
    print("No external communication.")
    print("No money spent.")
    print()
    print("➡️ NEXT STAGE")
    print("HANIF FINAL APPROVAL (deployment_approval)")
    print()
    print(f"Updated: {deployment_path.relative_to(ROOT)}")
    print(f"Updated: {project_path.relative_to(ROOT)}")
    print(f"Updated: {STATE_FILE.relative_to(ROOT)}")
    print(f"Updated: state/recovery/{recovery_id}.json")
    print()


def main():
    if len(sys.argv) < 3:
        print(
            "Usage: python3 engine/deployment_recovery_engine.py "
            "<record-failure|rollback> <deployment-id> [args...]"
        )
        sys.exit(1)

    action = sys.argv[1]
    deployment_id = sys.argv[2]

    try:
        if action == "record-failure":
            if len(sys.argv) != 5:
                raise ValueError(
                    "Usage: record-failure <deployment-id> "
                    "<failure-stage> <failure-reason>"
                )
            record_deployment_failure(
                deployment_id, sys.argv[3], sys.argv[4])
        elif action == "rollback":
            rollback_deployment(deployment_id)
        else:
            raise ValueError(f"Unknown action: {action}")
    except Exception as e:
        print(f"❌ ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
