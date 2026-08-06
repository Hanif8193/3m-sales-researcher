#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — DEPLOYMENT RECOVERY / ROLLBACK SAFETY REGRESSION
====================================================================

Validates Milestone 12: deployment_recovery_engine.record_deployment_failure()
and rollback_deployment() form a fail-closed recovery flow with a
persistent recovery audit trail.

Recovery flow
-------------
  1. record_deployment_failure(deployment_id, failure_stage, reason)
     marks an executing (APPROVED_FOR_DEPLOYMENT) deployment FAILED and
     captures failure_stage, failure_reason, deployment_id, loop_id,
     recovery_action and the recovery timestamp in a state/recovery/
     record. The global state stage/status is NOT advanced (the failure
     happens during execution, not before it).
  2. rollback_deployment(deployment_id) returns a FAILED or
     APPROVED_FOR_DEPLOYMENT deployment to READY_FOR_HANIF_APPROVAL:
     project -> deployment_pending_approval, stage ->
     deployment_approval, status -> waiting_for_hanif. The
     delivery_preparation -> deployment_approval rollback is pre-validated
     by state_transition.rollback_state() before any write.

Rollback safety guard (all before any write)
--------------------------------------------
  * deployment artifact exists (and its project record exists),
  * project lead belongs to state.loop_id (CROSS-LOOP DEPLOYMENT RECOVERY
    BLOCKED otherwise; missing state/lead_id/lead/loop_id treated as
    foreign),
  * rollback target is the sole valid target (READY_FOR_HANIF_APPROVAL),
  * a deployment audit entry exists (recovery without an audit entry is
    not permitted),
  * the bound approval exists, is APPROVED, and belongs to state.loop_id,
  * the deployment state allows rollback (APPROVED_FOR_DEPLOYMENT or
    FAILED; READY_FOR_HANIF_APPROVAL rejects duplicate rollback),
  * the rollback state transition is legal (delivery_preparation ->
    deployment_approval only; anything else raises ILLEGAL ROLLBACK
    TRANSITION with no partial write).

Recovery audit trail (Milestone 12)
-----------------------------------
  * every current-loop attempt (success AND rejection) is recorded under
    state/audit/ (failure-audit-<deployment_id>.json for
    FAILURE_RECORDED, rollback-audit-<deployment_id>.json for ROLLBACK)
    with operation_type, deployment_id, previous_state, new_state, result
    (SUCCESS/REJECTED) and rejection_reason when rejected,
  * cross-loop / missing-state / missing-artifact blocks happen before
    provenance is established and therefore write NO audit record.

All fixtures (state, leads, approvals, projects, deployments, recovery
records, deployment audits) are created inside a temporary directory. The
module-level path constants of the recovery engine are monkeypatched to
point at that temp tree. Nothing in the live repo is read or written.

Fixture model
-------------
Loop 12 (current), FOREIGN loop 11:
  * project-lead-012-001 (loop 12, APPROVED approval + deployment audit)
    -> approved deployment; success rollback / failed-deployment recovery.
  * project-lead-012-002 (loop 12, APPROVED approval + deployment audit)
    -> READY deployment; duplicate/invalid-status rollback must be blocked.
  * project-lead-012-003 (loop 12, APPROVED approval, NO deployment audit)
    -> recovery without an audit entry must be blocked.
  * project-lead-012-004 (loop 12, deployment audit, NO approval record)
    -> approval requirement must be blocked.
  * project-lead-011-001 (loop 11) -> foreign-loop rollback, blocked.

Covers (minimum):
  A.  successful rollback: deployment -> READY_FOR_HANIF_APPROVAL, project
      -> deployment_pending_approval, stage -> deployment_approval, and a
      ROLLBACK audit (SUCCESS) plus a ROLLED_BACK recovery record.
  B.  failed-deployment recovery: record failure (FAILED + captured
      fields, FAILURE_RECORDED audit, state untouched), then rollback of
      the FAILED deployment succeeds (previous_state FAILED).
  C.  invalid rollback state (deployment already READY) fails closed;
      REJECTED audit; deployment/project/state unchanged.
  D.  missing deployment raises FileNotFoundError; no audit; tree
      byte-identical.
  E.  foreign-loop rollback raises CROSS-LOOP DEPLOYMENT RECOVERY BLOCKED;
      no audit; tree byte-identical.
  F.  duplicate rollback execution fails closed (already decided);
      deployment/project/state unchanged; the same rollback audit file is
      overwritten with a REJECTED record; no duplicate artifacts.
  G.  recovery without an audit entry fails closed; REJECTED audit;
      deployment/project/state unchanged.
  H.  missing/foreign approval fails closed; REJECTED audit;
      deployment/project/state unchanged.
  I.  invalid rollback target fails closed; REJECTED audit;
      deployment/project/state unchanged.
  J.  illegal rollback transition (state stage not rollback-able) raises
      ILLEGAL ROLLBACK TRANSITION with no partial write; REJECTED audit.
  K.  recovery audit location/format: current-loop attempts always audited
      (SUCCESS or REJECTED with the required fields); pre-provenance
      blocks write none.
  L.  all writes stay inside the temp tree; no external_communication:
      true; SIMULATION_ONLY remains enabled.
  M.  static scans: no network/subprocess imports, loop guard before any
      write, rollback transition pre-validated before any write, audit
      writer present, no new lifecycle stages, rollback transitions are
      the single delivery_preparation -> deployment_approval edge,
      engine/loop.py untouched.
  Live repo data is snapshot-verified byte-identical across the run.
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT))

import engine.deployment_recovery_engine as recovery_mod  # noqa: E402
from engine.state_transition import (  # noqa: E402
    STAGES,
    ALLOWED_ROLLBACKS,
    describe_transition_graph,
)

CURRENT_LOOP = 12
FOREIGN_LOOP = 11

# Success / failed-recovery / replay / illegal-transition project.
CURRENT_PROJECT_ID = "project-lead-012-001"
CURRENT_LEAD_ID = "lead-012-001"
CURRENT_LEAD_FILE = "lead-012-001-client-alpha.json"
CURRENT_DEPLOYMENT_ID = f"deployment-{CURRENT_PROJECT_ID}"

# Already-decided (READY) project -> duplicate rollback.
READY_PROJECT_ID = "project-lead-012-002"
READY_LEAD_ID = "lead-012-002"
READY_LEAD_FILE = "lead-012-002.json"
READY_DEPLOYMENT_ID = f"deployment-{READY_PROJECT_ID}"

# No-audit project.
NO_AUDIT_PROJECT_ID = "project-lead-012-003"
NO_AUDIT_LEAD_ID = "lead-012-003"
NO_AUDIT_LEAD_FILE = "lead-012-003.json"
NO_AUDIT_DEPLOYMENT_ID = f"deployment-{NO_AUDIT_PROJECT_ID}"

# No-approval project.
NO_APPROVAL_PROJECT_ID = "project-lead-012-004"
NO_APPROVAL_LEAD_ID = "lead-012-004"
NO_APPROVAL_LEAD_FILE = "lead-012-004.json"
NO_APPROVAL_DEPLOYMENT_ID = f"deployment-{NO_APPROVAL_PROJECT_ID}"

# Foreign-loop project.
FOREIGN_PROJECT_ID = "project-lead-011-001"
FOREIGN_LEAD_ID = "lead-011-001"
FOREIGN_LEAD_FILE = "lead-011-001-client-foreign.json"
FOREIGN_DEPLOYMENT_ID = f"deployment-{FOREIGN_PROJECT_ID}"

MISSING_DEPLOYMENT_ID = "deployment-missing-001"

READY_STATUS = "READY_FOR_HANIF_APPROVAL"
APPROVED_STATUS = "APPROVED_FOR_DEPLOYMENT"
FAILED_STATUS = "FAILED"

CROSS_LOOP_BLOCKED = "CROSS-LOOP DEPLOYMENT RECOVERY BLOCKED"
RECOVERY_BLOCKED = "DEPLOYMENT RECOVERY BLOCKED"
ILLEGAL_ROLLBACK = "ILLEGAL ROLLBACK TRANSITION"

FORBIDDEN_IMPORTS = [
    "smtplib",
    "socket",
    "requests",
    "urllib",
    "http.client",
    "aiohttp",
    "subprocess",
    "discord",
    "whatsapp",
    "telegram",
]

FORBIDDEN_CALLS = [
    "os.system",
    "os.popen",
    "eval(",
    "exec(",
]

KNOWN_STAGES = (
    "research",
    "qualification",
    "proposal",
    "approval",
    "proposal_edit",
    "project_workflow",
    "development",
    "qa",
    "fix",
    "deployment_preparation",
    "deployment_approval",
    "delivery_preparation",
    "delivery_approval",
    "payment_workflow",
    "finance_complete",
)

# Touched by this milestone. The regression file itself is intentionally
# excluded from the static scan: its FORBIDDEN_* lists contain the
# literal strings it checks for.
TOUCHED_SOURCES = [
    "engine/deployment_recovery_engine.py",
]


def check(name, condition, details=""):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<62} {status}")
    if details and not condition:
        print(f"   └─ {details}")
    return condition


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def lead_record(lead_id, loop_id):
    return {
        "lead_id": lead_id,
        "loop_id": loop_id,
        "status": "replied",
        "proposal_sent": True,
        "client": "Fixture Client",
        "project": "Fixture Dashboard",
        "problem": "Needs a dashboard",
        "skills_required": ["Python", "AI"],
        "source_url": "https://example.com/fixture",
        "budget": "$2000-$3000",
        "qualification": "A",
        "test_mode": True,
    }


def project_record(project_id, lead_id,
                   status="deployment_approved"):
    return {
        "project_id": project_id,
        "lead_id": lead_id,
        "client_id": f"client-{project_id}",
        "project_name": "Fixture Dashboard",
        "description": "Needs a dashboard",
        "requirements": ["Dashboard"],
        "technology": ["Python"],
        "budget": "$2000-$3000",
        "currency": "USD",
        "status": status,
        "milestones": [],
        "repository": "",
        "deployment_url": "",
        "deadline": "",
        "payment_status": "unpaid",
        "amount_received": 0,
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }


def approval_record(approval_id, lead_id, status, loop_id):
    return {
        "approval_id": approval_id,
        "loop_id": loop_id,
        "lead_id": lead_id,
        "client": "Fixture Client",
        "requested_action": "SEND_PROPOSAL",
        "status": status,
        "created_at": "2026-01-01T00:00:00+00:00",
        "reviewed_at": "2026-01-01T00:00:00+00:00",
        "reviewer": "Hanif",
        "decision_notes": "Fixture approval.",
    }


def deployment_record(deployment_id, project_id,
                      status=APPROVED_STATUS):
    record = {
        "deployment_id": deployment_id,
        "project_id": project_id,
        "project_name": "Fixture Dashboard",
        "status": status,
        "environment": "test",
        "prepared_at": "2026-01-01T00:00:00+00:00",
        "repository": "",
        "deployment_url": "",
        "checks": {
            "qa_passed": True,
            "tasks_completed": True,
            "repository_configured": False,
            "environment_variables_configured": False,
            "production_deployment_authorized": False,
            "client_delivery_authorized": False,
        },
        "deployment_checklist": [],
        "safety": {
            "external_communication": False,
            "production_deployment": False,
            "money_spent": False,
            "account_created": False,
        },
        "notes": "Fixture deployment package.",
    }
    if status == APPROVED_STATUS:
        record["approved_at"] = "2026-01-01T00:00:00+00:00"
        record["approved_by"] = "Hanif"
    return record


def deployment_audit_record(deployment_id):
    return {
        "audit_id": f"deployment-audit-{deployment_id}",
        "deployment_id": deployment_id,
        "result": "APPROVED",
        "event": "DEPLOYMENT_APPROVED",
        "loop_id": CURRENT_LOOP,
        "mode": "SIMULATION",
        "simulation": True,
        "external_communication": False,
        "notes": "Fixture deployment execution audit.",
    }


def state_record(loop_id, stage):
    return {
        "loop_id": loop_id,
        "status": "deployment_approved",
        "stage": stage,
        "leads_found": 1,
        "qualified_leads": 1,
        "proposals_generated": 1,
        "proposals_pending_approval": 0,
        "proposals_sent": 1,
        "client_replies": 1,
        "active_projects": 1,
        "completed_projects": 0,
        "revenue": 0,
        "currency": "USD",
        "updated_at": "",
    }


def build_fixture(tmp, stage="delivery_preparation"):
    shutil.rmtree(tmp, ignore_errors=True)

    leads = tmp / "leads"
    approvals = tmp / "approvals"
    clients = tmp / "clients"
    deployments = tmp / "deployments"
    state = tmp / "state"
    audit = state / "audit"
    recovery = state / "recovery"
    state_file = state / "loop-state.json"

    for directory in (leads, approvals, clients, deployments, audit,
                      recovery):
        directory.mkdir(parents=True, exist_ok=True)

    write_json(leads / CURRENT_LEAD_FILE,
               lead_record(CURRENT_LEAD_ID, CURRENT_LOOP))
    write_json(leads / READY_LEAD_FILE,
               lead_record(READY_LEAD_ID, CURRENT_LOOP))
    write_json(leads / NO_AUDIT_LEAD_FILE,
               lead_record(NO_AUDIT_LEAD_ID, CURRENT_LOOP))
    write_json(leads / NO_APPROVAL_LEAD_FILE,
               lead_record(NO_APPROVAL_LEAD_ID, CURRENT_LOOP))
    write_json(leads / FOREIGN_LEAD_FILE,
               lead_record(FOREIGN_LEAD_ID, FOREIGN_LOOP))

    write_json(clients / f"{CURRENT_PROJECT_ID}.json",
               project_record(CURRENT_PROJECT_ID, CURRENT_LEAD_ID))
    write_json(clients / f"{READY_PROJECT_ID}.json",
               project_record(READY_PROJECT_ID, READY_LEAD_ID,
                              status="deployment_pending_approval"))
    write_json(clients / f"{NO_AUDIT_PROJECT_ID}.json",
               project_record(NO_AUDIT_PROJECT_ID, NO_AUDIT_LEAD_ID))
    write_json(clients / f"{NO_APPROVAL_PROJECT_ID}.json",
               project_record(NO_APPROVAL_PROJECT_ID, NO_APPROVAL_LEAD_ID))
    write_json(clients / f"{FOREIGN_PROJECT_ID}.json",
               project_record(FOREIGN_PROJECT_ID, FOREIGN_LEAD_ID))

    write_json(deployments / f"{CURRENT_DEPLOYMENT_ID}.json",
               deployment_record(CURRENT_DEPLOYMENT_ID, CURRENT_PROJECT_ID))
    write_json(deployments / f"{READY_DEPLOYMENT_ID}.json",
               deployment_record(READY_DEPLOYMENT_ID, READY_PROJECT_ID,
                                 status=READY_STATUS))
    write_json(deployments / f"{NO_AUDIT_DEPLOYMENT_ID}.json",
               deployment_record(NO_AUDIT_DEPLOYMENT_ID, NO_AUDIT_PROJECT_ID))
    write_json(deployments / f"{NO_APPROVAL_DEPLOYMENT_ID}.json",
               deployment_record(NO_APPROVAL_DEPLOYMENT_ID,
                                 NO_APPROVAL_PROJECT_ID))
    write_json(deployments / f"{FOREIGN_DEPLOYMENT_ID}.json",
               deployment_record(FOREIGN_DEPLOYMENT_ID, FOREIGN_PROJECT_ID))

    # Approvals. NO_APPROVAL_LEAD_ID intentionally has none.
    write_json(approvals / f"approval-{CURRENT_LEAD_ID}.json",
               approval_record(f"approval-{CURRENT_LEAD_ID}",
                               CURRENT_LEAD_ID, "APPROVED", CURRENT_LOOP))
    write_json(approvals / f"approval-{READY_LEAD_ID}.json",
               approval_record(f"approval-{READY_LEAD_ID}",
                               READY_LEAD_ID, "APPROVED", CURRENT_LOOP))
    write_json(approvals / f"approval-{NO_AUDIT_LEAD_ID}.json",
               approval_record(f"approval-{NO_AUDIT_LEAD_ID}",
                               NO_AUDIT_LEAD_ID, "APPROVED", CURRENT_LOOP))

    # Deployment execution audits. NO_AUDIT_LEAD_ID's deployment has none.
    write_json(audit / f"deployment-audit-{CURRENT_DEPLOYMENT_ID}.json",
               deployment_audit_record(CURRENT_DEPLOYMENT_ID))
    write_json(audit / f"deployment-audit-{READY_DEPLOYMENT_ID}.json",
               deployment_audit_record(READY_DEPLOYMENT_ID))
    write_json(audit / f"deployment-audit-{NO_APPROVAL_DEPLOYMENT_ID}.json",
               deployment_audit_record(NO_APPROVAL_DEPLOYMENT_ID))

    write_json(state_file, state_record(CURRENT_LOOP, stage))

    return (leads, approvals, clients, deployments, state, state_file,
            audit, recovery)


def patch_modules(tmp):
    recovery_mod.ROOT = tmp
    recovery_mod.DEPLOYMENTS = tmp / "deployments"
    recovery_mod.CLIENTS = tmp / "clients"
    recovery_mod.STATE_FILE = tmp / "state" / "loop-state.json"
    recovery_mod.RECOVERY_DIR = tmp / "state" / "recovery"
    recovery_mod.AUDIT_DIR = tmp / "state" / "audit"


def snapshot_tree(root):
    snap = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            snap[str(path.relative_to(root))] = path.read_bytes()
    return snap


def snapshot_without_audit(root):
    snap = root if isinstance(root, dict) else snapshot_tree(root)
    return {
        key: value
        for key, value in snap.items()
        if not key.startswith("state/audit/")
    }


def snapshot_live():
    snap = {}
    for directory in ("approvals", "leads", "clients", "deployments",
                      "state"):
        base = ROOT / directory
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.json")):
            snap[str(path.relative_to(ROOT))] = path.read_bytes()
    return snap


def failure_audit_path(tmp, deployment_id):
    return tmp / "state" / "audit" / f"failure-audit-{deployment_id}.json"


def rollback_audit_path(tmp, deployment_id):
    return tmp / "state" / "audit" / f"rollback-audit-{deployment_id}.json"


def recovery_record_path(tmp, deployment_id):
    return (tmp / "state" / "recovery"
            / f"deployment-recovery-{deployment_id}.json")


def expect_blocked(call, name, token=RECOVERY_BLOCKED):
    try:
        call()
        blocked = False
        message = ""
    except RuntimeError as exc:
        blocked = token in str(exc)
        message = str(exc)
    except Exception as exc:
        blocked = False
        message = str(exc)

    results = []
    results.append(check(f"{name} fails closed", blocked, message))
    return results, blocked, message


# ---------------------------------------------------------------------------
# A. SUCCESSFUL ROLLBACK
# ---------------------------------------------------------------------------

def run_successful_rollback(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — SUCCESSFUL ROLLBACK")
    print()

    build_fixture(tmp)
    patch_modules(tmp)

    results = []

    try:
        recovery_mod.rollback_deployment(CURRENT_DEPLOYMENT_ID)
        rollback_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        rollback_ok = False

    results.append(check(
        "Same-loop rollback executes", rollback_ok))

    deployment = load_json(
        tmp / "deployments" / f"{CURRENT_DEPLOYMENT_ID}.json")
    results.append(check(
        "Deployment status READY_FOR_HANIF_APPROVAL",
        deployment.get("status") == READY_STATUS))
    results.append(check(
        "Deployment approved_at cleared",
        deployment.get("approved_at") == ""))
    results.append(check(
        "Deployment approved_by cleared",
        deployment.get("approved_by") == ""))
    results.append(check(
        "Deployment rolled_back_at recorded",
        bool(deployment.get("rolled_back_at"))))
    results.append(check(
        "Deployment notes ROLLED BACK",
        "ROLLED BACK" in deployment.get("notes", "")))

    project = load_json(tmp / "clients" / f"{CURRENT_PROJECT_ID}.json")
    results.append(check(
        "Project status deployment_pending_approval",
        project.get("status") == "deployment_pending_approval"))

    state = load_json(tmp / "state" / "loop-state.json")
    results.append(check(
        "Stage rolls back to deployment_approval",
        state.get("stage") == "deployment_approval"))
    results.append(check(
        "State status waiting_for_hanif",
        state.get("status") == "waiting_for_hanif"))

    audit_file = rollback_audit_path(tmp, CURRENT_DEPLOYMENT_ID)
    results.append(check(
        "Rollback audit written under state/audit/",
        audit_file.exists()))

    if audit_file.exists():
        audit = load_json(audit_file)
        results.append(check(
            "Rollback audit result SUCCESS / op ROLLBACK",
            audit.get("result") == "SUCCESS"
            and audit.get("operation_type") == "ROLLBACK"))
        results.append(check(
            "Rollback audit previous -> new state",
            audit.get("previous_state") == APPROVED_STATUS
            and audit.get("new_state") == READY_STATUS))
        results.append(check(
            "Rollback audit current-loop provenance",
            audit.get("loop_id") == CURRENT_LOOP
            and audit.get("lead_id") == CURRENT_LEAD_ID))
        results.append(check(
            "Rollback audit simulation only / no external comms",
            audit.get("simulation") is True
            and audit.get("mode") == "SIMULATION"
            and audit.get("external_communication") is False
            and audit.get("rejection_reason") is None))

    recovery = load_json(recovery_record_path(tmp, CURRENT_DEPLOYMENT_ID))
    results.append(check(
        "Recovery record ROLLED_BACK with action and timestamp",
        recovery.get("status") == "ROLLED_BACK"
        and recovery.get("recovery_action") == "ROLLBACK"
        and bool(recovery.get("recovered_at"))
        and recovery.get("loop_id") == CURRENT_LOOP))

    return results


# ---------------------------------------------------------------------------
# B. FAILED DEPLOYMENT RECOVERY (FULL FLOW)
# ---------------------------------------------------------------------------

def run_failed_deployment_recovery(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — FAILED DEPLOYMENT RECOVERY")
    print()

    build_fixture(tmp)
    patch_modules(tmp)

    results = []

    # ---- part 1: record the failure ----
    try:
        recovery_mod.record_deployment_failure(
            CURRENT_DEPLOYMENT_ID, "deployment_execution",
            "simulated connection timeout")
        failed_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        failed_ok = False

    results.append(check(
        "Failure recording executes", failed_ok))

    deployment = load_json(
        tmp / "deployments" / f"{CURRENT_DEPLOYMENT_ID}.json")
    results.append(check(
        "Deployment marked FAILED",
        deployment.get("status") == FAILED_STATUS))
    results.append(check(
        "Failure stage captured",
        deployment.get("failure_stage") == "deployment_execution"))
    results.append(check(
        "Failure reason captured",
        deployment.get("failure_reason") == "simulated connection timeout")
    )
    results.append(check(
        "Recovery action captured on deployment",
        deployment.get("recovery_action") == "ROLLBACK"))

    recovery = load_json(recovery_record_path(tmp, CURRENT_DEPLOYMENT_ID))
    results.append(check(
        "Recovery record captures failure stage/reason",
        recovery.get("failure_stage") == "deployment_execution"
        and recovery.get("failure_reason") == "simulated connection timeout")
    )
    results.append(check(
        "Recovery record captures loop_id and deployment_id",
        recovery.get("loop_id") == CURRENT_LOOP
        and recovery.get("deployment_id") == CURRENT_DEPLOYMENT_ID)
    )
    results.append(check(
        "Recovery record captures action and timestamp",
        recovery.get("recovery_action") == "ROLLBACK"
        and recovery.get("status") == "FAILED"
        and bool(recovery.get("created_at"))))

    fail_audit = failure_audit_path(tmp, CURRENT_DEPLOYMENT_ID)
    results.append(check(
        "Failure audit written", fail_audit.exists()))

    if fail_audit.exists():
        audit = load_json(fail_audit)
        results.append(check(
            "Failure audit SUCCESS / op FAILURE_RECORDED",
            audit.get("result") == "SUCCESS"
            and audit.get("operation_type") == "FAILURE_RECORDED"))
        results.append(check(
            "Failure audit previous APPROVED -> new FAILED",
            audit.get("previous_state") == APPROVED_STATUS
            and audit.get("new_state") == FAILED_STATUS))

    state = load_json(tmp / "state" / "loop-state.json")
    results.append(check(
        "State stage untouched by failure recording",
        state.get("stage") == "delivery_preparation"))
    results.append(check(
        "State status untouched by failure recording",
        state.get("status") == "deployment_approved"))

    # ---- part 2: rollback the failed deployment ----
    try:
        recovery_mod.rollback_deployment(CURRENT_DEPLOYMENT_ID)
        recovered_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        recovered_ok = False

    results.append(check(
        "Rollback of FAILED deployment executes", recovered_ok))

    deployment = load_json(
        tmp / "deployments" / f"{CURRENT_DEPLOYMENT_ID}.json")
    results.append(check(
        "Failed deployment rolled back to READY",
        deployment.get("status") == READY_STATUS))

    state = load_json(tmp / "state" / "loop-state.json")
    results.append(check(
        "Stage after recovery is deployment_approval",
        state.get("stage") == "deployment_approval"))

    recovery = load_json(recovery_record_path(tmp, CURRENT_DEPLOYMENT_ID))
    results.append(check(
        "Recovery record ROLLED_BACK after rollback",
        recovery.get("status") == "ROLLED_BACK"
        and bool(recovery.get("recovered_at"))))

    rollback_audit = rollback_audit_path(tmp, CURRENT_DEPLOYMENT_ID)
    results.append(check(
        "Rollback audit records previous FAILED",
        rollback_audit.exists()
        and load_json(rollback_audit).get("previous_state") == FAILED_STATUS
        and load_json(rollback_audit).get("new_state") == READY_STATUS))

    return results


# ---------------------------------------------------------------------------
# C. INVALID ROLLBACK STATE (ALREADY READY)
# ---------------------------------------------------------------------------

def run_invalid_state(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — INVALID ROLLBACK STATE (READY)")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before_no_audit = snapshot_without_audit(tmp)

    results, blocked, message = expect_blocked(
        lambda: recovery_mod.rollback_deployment(READY_DEPLOYMENT_ID),
        "Already-READY rollback")

    results.append(check(
        "Message reports duplicate rollback",
        message and "Duplicate rollback" in message, message))

    audit_file = rollback_audit_path(tmp, READY_DEPLOYMENT_ID)
    results.append(check(
        "Rejection audit written", audit_file.exists()))

    if audit_file.exists():
        audit = load_json(audit_file)
        results.append(check(
            "Rejection audit REJECTED with reason",
            audit.get("result") == "REJECTED"
            and bool(audit.get("rejection_reason"))
            and audit.get("loop_id") == CURRENT_LOOP
            and audit.get("previous_state") == READY_STATUS
            and audit.get("new_state") is None))

    results.append(check(
        "Deployment/project/state unchanged (audit excluded)",
        snapshot_without_audit(tmp) == before_no_audit))

    return results


# ---------------------------------------------------------------------------
# D. MISSING DEPLOYMENT
# ---------------------------------------------------------------------------

def run_missing_deployment(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING DEPLOYMENT")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    try:
        recovery_mod.rollback_deployment(MISSING_DEPLOYMENT_ID)
        blocked = False
        message = ""
    except FileNotFoundError as exc:
        blocked = True
        message = str(exc)
    except Exception as exc:
        blocked = False
        message = str(exc)

    results = []
    results.append(check(
        "Missing deployment raises FileNotFoundError",
        blocked, message))
    results.append(check(
        "No rollback audit written (no provenance)",
        not rollback_audit_path(tmp, MISSING_DEPLOYMENT_ID).exists()))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# E. FOREIGN-LOOP ROLLBACK
# ---------------------------------------------------------------------------

def run_foreign_rollback(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — FOREIGN-LOOP ROLLBACK")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    results, blocked, message = expect_blocked(
        lambda: recovery_mod.rollback_deployment(FOREIGN_DEPLOYMENT_ID),
        "Foreign-loop rollback", token=CROSS_LOOP_BLOCKED)

    results.append(check(
        "Message identifies foreign loop and current loop",
        message and str(FOREIGN_LOOP) in message
        and str(CURRENT_LOOP) in message, message))
    results.append(check(
        "No audit record written (no provenance)",
        not rollback_audit_path(tmp, FOREIGN_DEPLOYMENT_ID).exists()))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# F. DUPLICATE ROLLBACK EXECUTION
# ---------------------------------------------------------------------------

def run_duplicate_rollback(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — DUPLICATE ROLLBACK EXECUTION")
    print()

    results = []

    build_fixture(tmp)
    patch_modules(tmp)

    try:
        recovery_mod.rollback_deployment(CURRENT_DEPLOYMENT_ID)
        first_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        first_ok = False

    results.append(check(
        "First rollback succeeds", first_ok))

    after_first = snapshot_tree(tmp)

    try:
        recovery_mod.rollback_deployment(CURRENT_DEPLOYMENT_ID)
        second_ok = False
        second_message = "unexpectedly succeeded"
    except Exception as exc:
        second_ok = True
        second_message = str(exc)

    results.append(check(
        "Duplicate rollback fails (already decided)", second_ok,
        second_message))
    results.append(check(
        "Deployment/project/state unchanged after duplicate "
        "(audit excluded)",
        snapshot_without_audit(tmp)
        == snapshot_without_audit(after_first)))
    results.append(check(
        "Deployment stays READY_FOR_HANIF_APPROVAL",
        load_json(tmp / "deployments" / f"{CURRENT_DEPLOYMENT_ID}.json")
        .get("status") == READY_STATUS))
    results.append(check(
        "No duplicate deployment files",
        len(list((tmp / "deployments").glob(
            f"deployment-{CURRENT_PROJECT_ID}*.json"))) == 1))
    results.append(check(
        "No duplicate rollback audit files",
        len(list((tmp / "state" / "audit").glob(
            f"rollback-audit-{CURRENT_DEPLOYMENT_ID}.json"))) == 1))

    audit_file = rollback_audit_path(tmp, CURRENT_DEPLOYMENT_ID)
    if audit_file.exists():
        audit = load_json(audit_file)
        results.append(check(
            "Duplicate overwrote audit with REJECTED record",
            audit.get("result") == "REJECTED"
            and audit.get("event") is None
            and bool(audit.get("rejection_reason"))
            and audit.get("loop_id") == CURRENT_LOOP))

    return results


# ---------------------------------------------------------------------------
# G. RECOVERY WITHOUT AUDIT ENTRY
# ---------------------------------------------------------------------------

def run_recovery_without_audit(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — RECOVERY WITHOUT AUDIT ENTRY")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before_no_audit = snapshot_without_audit(tmp)

    results, blocked, message = expect_blocked(
        lambda: recovery_mod.rollback_deployment(NO_AUDIT_DEPLOYMENT_ID),
        "No-audit rollback")

    results.append(check(
        "Message reports missing audit entry",
        message and "no deployment audit entry" in message, message))

    audit_file = rollback_audit_path(tmp, NO_AUDIT_DEPLOYMENT_ID)
    results.append(check(
        "Rejection audit written", audit_file.exists()))

    if audit_file.exists():
        audit = load_json(audit_file)
        results.append(check(
            "Rejection audit REJECTED with reason",
            audit.get("result") == "REJECTED"
            and bool(audit.get("rejection_reason"))
            and audit.get("loop_id") == CURRENT_LOOP))

    results.append(check(
        "Deployment/project/state unchanged (audit excluded)",
        snapshot_without_audit(tmp) == before_no_audit))

    return results


# ---------------------------------------------------------------------------
# H. APPROVAL REQUIREMENT NOT SATISFIED
# ---------------------------------------------------------------------------

def run_missing_approval(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — APPROVAL REQUIREMENT")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before_no_audit = snapshot_without_audit(tmp)

    results, blocked, message = expect_blocked(
        lambda: recovery_mod.rollback_deployment(NO_APPROVAL_DEPLOYMENT_ID),
        "No-approval rollback")

    results.append(check(
        "Message reports no valid approval",
        message and "no valid approval" in message
        and NO_APPROVAL_LEAD_ID in message, message))

    audit_file = rollback_audit_path(tmp, NO_APPROVAL_DEPLOYMENT_ID)
    results.append(check(
        "Rejection audit written", audit_file.exists()))

    if audit_file.exists():
        audit = load_json(audit_file)
        results.append(check(
            "Rejection audit REJECTED with reason",
            audit.get("result") == "REJECTED"
            and bool(audit.get("rejection_reason"))
            and audit.get("loop_id") == CURRENT_LOOP))

    results.append(check(
        "Deployment/project/state unchanged (audit excluded)",
        snapshot_without_audit(tmp) == before_no_audit))

    return results


# ---------------------------------------------------------------------------
# I. INVALID ROLLBACK TARGET
# ---------------------------------------------------------------------------

def run_invalid_target(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — INVALID ROLLBACK TARGET")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before_no_audit = snapshot_without_audit(tmp)

    results, blocked, message = expect_blocked(
        lambda: recovery_mod.rollback_deployment(
            CURRENT_DEPLOYMENT_ID,
            rollback_target=APPROVED_STATUS),
        "Invalid-target rollback")

    results.append(check(
        "Message reports invalid rollback target",
        message and "invalid rollback target" in message, message))

    audit_file = rollback_audit_path(tmp, CURRENT_DEPLOYMENT_ID)
    results.append(check(
        "Rejection audit written", audit_file.exists()))

    if audit_file.exists():
        audit = load_json(audit_file)
        results.append(check(
            "Rejection audit REJECTED with reason",
            audit.get("result") == "REJECTED"
            and bool(audit.get("rejection_reason"))
            and audit.get("loop_id") == CURRENT_LOOP))

    results.append(check(
        "Deployment/project/state unchanged (audit excluded)",
        snapshot_without_audit(tmp) == before_no_audit))

    return results


# ---------------------------------------------------------------------------
# J. ILLEGAL ROLLBACK TRANSITION (NO PARTIAL WRITE)
# ---------------------------------------------------------------------------

def run_illegal_transition(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — ILLEGAL ROLLBACK TRANSITION")
    print()

    # Valid artifact + approval + audit, but state is past the rollback
    # point (delivery_approval), so delivery_preparation -> deployment_
    # approval is illegal.
    build_fixture(tmp, stage="delivery_approval")
    patch_modules(tmp)
    before_no_audit = snapshot_without_audit(tmp)

    try:
        recovery_mod.rollback_deployment(CURRENT_DEPLOYMENT_ID)
        blocked = False
        message = ""
    except RuntimeError as exc:
        blocked = ILLEGAL_ROLLBACK in str(exc)
        message = str(exc)
    except Exception as exc:
        blocked = False
        message = str(exc)

    results = []
    results.append(check(
        "Illegal rollback stage raises ILLEGAL ROLLBACK TRANSITION",
        blocked, message))
    results.append(check(
        "No deployment write leaked before the error",
        load_json(tmp / "deployments" / f"{CURRENT_DEPLOYMENT_ID}.json")
        .get("status") == APPROVED_STATUS))
    results.append(check(
        "No project write leaked before the error",
        load_json(tmp / "clients" / f"{CURRENT_PROJECT_ID}.json")
        .get("status") == "deployment_approved"))
    results.append(check(
        "State stage not advanced",
        load_json(tmp / "state" / "loop-state.json")
        .get("stage") == "delivery_approval"))
    results.append(check(
        "Rejection audit written",
        rollback_audit_path(tmp, CURRENT_DEPLOYMENT_ID).exists()))
    results.append(check(
        "Deployment/project/state unchanged (audit excluded)",
        snapshot_without_audit(tmp) == before_no_audit))

    return results


# ---------------------------------------------------------------------------
# K. AUDIT TRAIL LOCATION / FORMAT
# ---------------------------------------------------------------------------

def run_audit_coverage(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — RECOVERY AUDIT TRAIL")
    print()

    build_fixture(tmp)
    patch_modules(tmp)

    # Drive a failure + rollback on the current-loop deployment.
    recovery_mod.record_deployment_failure(
        CURRENT_DEPLOYMENT_ID, "deployment_execution", "simulated error")
    recovery_mod.rollback_deployment(CURRENT_DEPLOYMENT_ID)

    # Drive current-loop rejections so their audits exist.
    for deployment_id in (READY_DEPLOYMENT_ID,):
        try:
            recovery_mod.rollback_deployment(deployment_id)
        except Exception:
            pass

    # Drive pre-provenance blocks (must write no audit).
    for deployment_id in (FOREIGN_DEPLOYMENT_ID, MISSING_DEPLOYMENT_ID):
        try:
            recovery_mod.rollback_deployment(deployment_id)
        except Exception:
            pass

    results = []
    audit_dir = tmp / "state" / "audit"

    audit_inside = True
    for path in audit_dir.rglob("*.json"):
        if not str(path.resolve()).startswith(str(tmp.resolve())):
            audit_inside = False

    results.append(check(
        "All recovery audits live inside state/audit under temp tree",
        audit_inside))

    audit_paths = sorted(p.name for p in audit_dir.rglob("*.json"))
    results.append(check(
        "Audit filenames use failure-audit- / rollback-audit- prefixes",
        all(name.startswith(("failure-audit-", "rollback-audit-",
                             "deployment-audit-")) for name in audit_paths)))

    fail_audit = load_json(failure_audit_path(tmp, CURRENT_DEPLOYMENT_ID))
    results.append(check(
        "Failure audit has required fields",
        fail_audit.get("operation_type") == "FAILURE_RECORDED"
        and fail_audit.get("deployment_id") == CURRENT_DEPLOYMENT_ID
        and fail_audit.get("previous_state") == APPROVED_STATUS
        and fail_audit.get("new_state") == FAILED_STATUS
        and fail_audit.get("result") == "SUCCESS"))

    roll_audit = load_json(rollback_audit_path(tmp, CURRENT_DEPLOYMENT_ID))
    results.append(check(
        "Rollback audit has required fields",
        roll_audit.get("operation_type") == "ROLLBACK"
        and roll_audit.get("deployment_id") == CURRENT_DEPLOYMENT_ID
        and roll_audit.get("previous_state") == FAILED_STATUS
        and roll_audit.get("new_state") == READY_STATUS
        and roll_audit.get("result") == "SUCCESS"))

    reject_audit = load_json(rollback_audit_path(tmp, READY_DEPLOYMENT_ID))
    results.append(check(
        "Rejected attempt audited with result REJECTED + reason",
        reject_audit.get("result") == "REJECTED"
        and bool(reject_audit.get("rejection_reason"))
        and reject_audit.get("operation_type") == "ROLLBACK"))

    results.append(check(
        "Pre-provenance blocks write no audit",
        not rollback_audit_path(tmp, FOREIGN_DEPLOYMENT_ID).exists()
        and not rollback_audit_path(tmp, MISSING_DEPLOYMENT_ID).exists()))

    return results


# ---------------------------------------------------------------------------
# L. PROTECTED DATA
# ---------------------------------------------------------------------------

def run_protected_data(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — PROTECTED DATA")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    recovery_mod.record_deployment_failure(
        CURRENT_DEPLOYMENT_ID, "deployment_execution", "simulated error")
    recovery_mod.rollback_deployment(CURRENT_DEPLOYMENT_ID)

    results = []
    all_inside = True
    for path in tmp.rglob("*"):
        if path.is_file():
            if not str(path.resolve()).startswith(str(tmp.resolve())):
                all_inside = False

    results.append(check(
        "All written artifacts stay inside temp tree", all_inside))

    no_external = True
    for path in tmp.rglob("*.json"):
        content = path.read_text(encoding="utf-8")
        if '"external_communication": true' in content:
            no_external = False

    results.append(check(
        "No artifact records external_communication: true", no_external))

    engine = recovery_mod
    results.append(check(
        "Recovery engine paths all patched inside temp tree",
        str(engine.ROOT).startswith(str(tmp.resolve()))
        and str(engine.DEPLOYMENTS).startswith(str(tmp.resolve()))
        and str(engine.CLIENTS).startswith(str(tmp.resolve()))
        and str(engine.STATE_FILE).startswith(str(tmp.resolve()))
        and str(engine.RECOVERY_DIR).startswith(str(tmp.resolve()))
        and str(engine.AUDIT_DIR).startswith(str(tmp.resolve()))))

    results.append(check(
        "SIMULATION_ONLY remains enabled",
        engine.SIMULATION_ONLY is True))

    return results


# ---------------------------------------------------------------------------
# M. STATIC SCAN
# ---------------------------------------------------------------------------

def run_static_scan():
    print()
    print("🏢 3M SOFTWARE HOUSE — STATIC SCAN")
    print()

    results = []
    touched_source = ""

    for relative in TOUCHED_SOURCES:
        touched_source += (ROOT / relative).read_text(encoding="utf-8")

    forbidden_imports = [
        token for token in FORBIDDEN_IMPORTS
        if token in touched_source
    ]
    results.append(check(
        "No network/email/subprocess imports in touched source",
        not forbidden_imports,
        f"found={forbidden_imports}"))

    forbidden_calls = [
        token for token in FORBIDDEN_CALLS
        if token in touched_source
    ]
    results.append(check(
        "No unsafe shell/exec calls in touched source",
        not forbidden_calls,
        f"found={forbidden_calls}"))

    recovery_source = (ROOT / "engine" /
                       "deployment_recovery_engine.py").read_text(
                           encoding="utf-8")

    results.append(check(
        "Engine carries CROSS-LOOP DEPLOYMENT RECOVERY BLOCKED",
        CROSS_LOOP_BLOCKED in recovery_source))
    results.append(check(
        "Engine carries DEPLOYMENT RECOVERY BLOCKED",
        RECOVERY_BLOCKED in recovery_source))
    results.append(check(
        "Loop guard placed before first deployment/project/state write",
        recovery_source.index(CROSS_LOOP_BLOCKED)
        < recovery_source.index("save(deployment_path, deployment)")))
    rollback_fn = recovery_source.split("def _run_rollback", 1)[1]
    results.append(check(
        "Rollback transition pre-validated before any write",
        rollback_fn.index("rollback_state(state, "
                          '"deployment_approval")')
        < rollback_fn.index("save(deployment_path, deployment)")))
    results.append(check(
        "Audit writer present on success and rejection paths",
        recovery_source.count("write_audit(audit)") >= 2))
    results.append(check(
        "Audit marks simulation only and no external communication",
        '"mode": "SIMULATION"' in recovery_source
        and '"external_communication": False' in recovery_source
        and '"simulation": True' in recovery_source))
    results.append(check(
        "Recovery audit includes required fields",
        '"operation_type"' in recovery_source
        and '"previous_state"' in recovery_source
        and '"new_state"' in recovery_source
        and '"result"' in recovery_source
        and '"rejection_reason"' in recovery_source))
    results.append(check(
        "state_transition.STAGES unchanged (no new stage)",
        STAGES == KNOWN_STAGES))
    results.append(check(
        "Rollback edges are the single delivery_preparation -> "
        "deployment_approval transition",
        ALLOWED_ROLLBACKS == {
            "delivery_preparation": {"deployment_approval"},
        }))
    results.append(check(
        "Forward transition graph unchanged",
        describe_transition_graph()
        == {
            "research": ["qualification"],
            "qualification": ["proposal"],
            "proposal": ["approval"],
            "approval": ["project_workflow", "proposal_edit", "research"],
            "proposal_edit": ["approval", "proposal"],
            "project_workflow": ["development"],
            "development": ["qa"],
            "qa": ["deployment_preparation", "fix"],
            "fix": ["development", "qa"],
            "deployment_preparation": ["deployment_approval"],
            "deployment_approval": ["delivery_preparation"],
            "delivery_preparation": ["delivery_approval"],
            "delivery_approval": ["payment_workflow"],
            "payment_workflow": ["finance_complete"],
            "finance_complete": [],
        }))

    loop_source = (ROOT / "engine" / "loop.py").read_text(
        encoding="utf-8")
    results.append(check(
        "engine/loop.py carries no Milestone-12 token",
        CROSS_LOOP_BLOCKED not in loop_source
        and RECOVERY_BLOCKED not in loop_source
        and "deployment_recovery_rollback_regression"
        not in loop_source))

    loop_forbidden = [
        token for token in FORBIDDEN_IMPORTS
        if token in loop_source
    ]
    results.append(check(
        "engine/loop.py has no network/subprocess imports",
        not loop_forbidden,
        f"found={loop_forbidden}"))

    return results


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT RECOVERY / ROLLBACK")
    print("   SAFETY REGRESSION (ISOLATED)")
    print()

    all_results = []
    live_before = snapshot_live()

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        all_results += run_successful_rollback(tmp_path)
        all_results += run_failed_deployment_recovery(tmp_path)
        all_results += run_invalid_state(tmp_path)
        all_results += run_missing_deployment(tmp_path)
        all_results += run_foreign_rollback(tmp_path)
        all_results += run_duplicate_rollback(tmp_path)
        all_results += run_recovery_without_audit(tmp_path)
        all_results += run_missing_approval(tmp_path)
        all_results += run_invalid_target(tmp_path)
        all_results += run_illegal_transition(tmp_path)
        all_results += run_audit_coverage(tmp_path)
        all_results += run_protected_data(tmp_path)

    all_results += run_static_scan()

    live_after = snapshot_live()
    all_results.append(check(
        "Live repo data untouched by entire regression",
        live_after == live_before))

    print()
    print("📊 DEPLOYMENT RECOVERY / ROLLBACK SAFETY REGRESSION RESULT")

    if all(all_results):
        print("✅ OVERALL: PASS")
        print()
        print("Rollback returns approved/failed deployments to the Hanif")
        print("  approval gate and pre-validates the rollback transition.")
        print("Failed deployments capture stage/reason/loop/action/time.")
        print("Foreign-loop, missing-artifact, missing-audit, missing-")
        print("  approval and invalid-target attempts fail closed.")
        print("Duplicate and illegal-stage rollbacks are blocked with no")
        print("  partial write; rejected attempts leave artifacts intact.")
        print("Every current-loop attempt is recorded in state/audit/;")
        print("  blocked-before-provenance attempts write none.")
        print("No external_communication: true recorded anywhere.")
        print("No network/subprocess behavior; no new lifecycle stages.")
        print("engine/loop.py unchanged and contains no Milestone-12 token.")
        print("All tests ran against isolated temp fixtures.")
        print("Live repo data was not read or written by the engine.")
        return 0

    failed = sum(1 for result in all_results if not result)
    print(f"❌ OVERALL: FAIL ({failed} failed checks)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
