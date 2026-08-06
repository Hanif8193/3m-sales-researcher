#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — DEPLOYMENT EXECUTION SAFETY AND AUDIT TRAIL REGRESSION
=========================================================================

Validates Milestone 11: deployment_approval_engine.approve_deployment()
is a fail-closed execution gate with a persistent audit trail.

Fail-closed execution guard (before any write):
  * the deployment artifact must exist and reference an existing project,
  * the project's lead must belong to state.loop_id (CROSS-LOOP DEPLOYMENT
    APPROVAL BLOCKED otherwise; missing state/lead_id/lead/loop_id treated
    as foreign),
  * the deployment must be awaiting approval (READY_FOR_HANIF_APPROVAL),
  * artifact metadata must be consistent (deployment_id / project_id),
  * QA and tasks must have passed,
  * the bound approval must exist, be APPROVED, and belong to state.loop_id
    (DEPLOYMENT EXECUTION BLOCKED otherwise),
  * the delivery_preparation transition must be legal (pre-validated via
    transition_state before any write).

Audit trail (Milestone 11):
  * every current-loop attempt (success AND rejection) is recorded in
    state/audit/deployment-audit-<deployment_id>.json,
  * cross-loop / missing-state / missing-artifact blocks happen before
    provenance is established and therefore write NO audit record
    (a foreign attempt must not mutate the current loop's tree).

All fixtures (state, leads, approvals, projects, deployments) are created
inside a temporary directory. The module-level path constants of the
approval engine are monkeypatched to point at that temp tree. Nothing in
the live repo is read or written.

Fixture model
-------------
Loop 11 (current), FOREIGN loop 10:
  * project-lead-011-001 (loop 11, APPROVED current-loop approval)
    -> the deployment that may be approved (success / replay / transition).
  * project-lead-011-002 (loop 11, approval exists but loop 10)
    -> stale/foreign-loop approval must be blocked.
  * project-lead-011-003 (loop 11, NO approval record)
    -> missing/expired approval must be blocked.
  * project-lead-011-004 (loop 11, valid approval, status already decided)
    -> forbidden status must be blocked.
  * project-lead-010-001 (loop 10)  -> foreign-loop project, blocked.
  * project-nolead-001 (no lead_id) -> missing lead_id, blocked.

Covers (minimum):
  A.  same-loop execution succeeds: deployment -> APPROVED_FOR_DEPLOYMENT,
      project -> deployment_approved, stage -> delivery_preparation, and an
      audit record with result APPROVED is written under state/audit/.
  B.  missing deployment file raises FileNotFoundError, no audit, tree
      byte-identical.
  C.  missing project record raises FileNotFoundError, no audit, tree
      byte-identical.
  D.  missing state file raises CROSS-LOOP DEPLOYMENT APPROVAL BLOCKED,
      no audit, tree byte-identical.
  E.  foreign-loop project raises CROSS-LOOP DEPLOYMENT APPROVAL BLOCKED,
      no audit, tree byte-identical.
  F.  missing lead_id raises CROSS-LOOP DEPLOYMENT APPROVAL BLOCKED,
      no audit, tree byte-identical.
  G.  missing/expired approval raises DEPLOYMENT EXECUTION BLOCKED; audit
      REJECTED is written; deployment/project/state stay byte-identical.
  H.  foreign-loop approval raises DEPLOYMENT EXECUTION BLOCKED (stale);
      audit REJECTED is written; deployment/project/state unchanged.
  I.  forbidden status raises "not awaiting approval"; audit REJECTED is
      written; deployment/project/state unchanged.
  J.  illegal transition raises ILLEGAL STATE TRANSITION with no partial
      write (audit REJECTED written, deployment/project/state unchanged).
  K.  replay/duplicate execution fails (already decided) and mutates
      nothing; the same audit file is overwritten with a REJECTED record;
      no duplicate artifacts.
  L.  audit trail location/coverage: every current-loop attempt has an
      audit record; blocked-before-provenance attempts write none.
  M.  all writes stay inside the temp tree; no external_communication: true;
      SIMULATION_ONLY remains enabled.
  N.  static scans: no network/subprocess imports, guard before any write,
      approval validity checked before transition, transition pre-validated
      before any write, write_audit present, no new lifecycle stages,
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

import engine.deployment_approval_engine as deployment_approval_engine_mod  # noqa: E402
from engine.state_transition import STAGES  # noqa: E402

CURRENT_LOOP = 11
FOREIGN_LOOP = 10

# Success / replay / transition project.
CURRENT_PROJECT_ID = "project-lead-011-001"
CURRENT_LEAD_ID = "lead-011-001"
CURRENT_LEAD_FILE = "lead-011-001-client-alpha.json"
CURRENT_DEPLOYMENT_ID = f"deployment-{CURRENT_PROJECT_ID}"

# Stale/foreign-loop approval project (current loop, foreign approval).
STALE_PROJECT_ID = "project-lead-011-002"
STALE_LEAD_ID = "lead-011-002"
STALE_LEAD_FILE = "lead-011-002.json"

# No-approval project (current loop, approval missing).
NO_APPROVAL_PROJECT_ID = "project-lead-011-003"
NO_APPROVAL_LEAD_ID = "lead-011-003"
NO_APPROVAL_LEAD_FILE = "lead-011-003.json"

# Forbidden-status project (current loop, valid approval, decided already).
BAD_STATUS_PROJECT_ID = "project-lead-011-004"
BAD_STATUS_LEAD_ID = "lead-011-004"
BAD_STATUS_LEAD_FILE = "lead-011-004.json"

# Foreign-loop project.
FOREIGN_PROJECT_ID = "project-lead-010-001"
FOREIGN_LEAD_ID = "lead-010-001"
FOREIGN_LEAD_FILE = "lead-010-001-client-foreign.json"

# Missing lead_id project.
NO_LEAD_PROJECT_ID = "project-nolead-001"

# Artifacts with intentionally missing counterparts.
MISSING_PROJECT_DEPLOYMENT_ID = "deployment-project-noproject-001"
MISSING_PROJECT_ID = "project-noproject-001"
MISSING_DEPLOYMENT_ID = "deployment-missing-001"

CROSS_LOOP_BLOCKED = "CROSS-LOOP DEPLOYMENT APPROVAL BLOCKED"
EXECUTION_BLOCKED = "DEPLOYMENT EXECUTION BLOCKED"
ILLEGAL_TRANSITION = "ILLEGAL STATE TRANSITION"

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
    "engine/deployment_approval_engine.py",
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


def project_record(project_id, lead_id, status="deployment_pending_approval"):
    record = {
        "project_id": project_id,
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
    if lead_id is not None:
        record["lead_id"] = lead_id
    return record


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


def deployment_record(deployment_id, project_id, status="READY_FOR_HANIF_APPROVAL"):
    return {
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


def state_record(loop_id, stage):
    return {
        "loop_id": loop_id,
        "status": "waiting_for_hanif",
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


def build_fixture(tmp, stage="deployment_approval", with_state=True):
    shutil.rmtree(tmp, ignore_errors=True)

    leads = tmp / "leads"
    approvals = tmp / "approvals"
    clients = tmp / "clients"
    deployments = tmp / "deployments"
    state = tmp / "state"
    state_file = state / "loop-state.json"

    for directory in (leads, approvals, clients, deployments, state):
        directory.mkdir(parents=True, exist_ok=True)

    write_json(leads / CURRENT_LEAD_FILE,
               lead_record(CURRENT_LEAD_ID, CURRENT_LOOP))
    write_json(leads / STALE_LEAD_FILE,
               lead_record(STALE_LEAD_ID, CURRENT_LOOP))
    write_json(leads / NO_APPROVAL_LEAD_FILE,
               lead_record(NO_APPROVAL_LEAD_ID, CURRENT_LOOP))
    write_json(leads / BAD_STATUS_LEAD_FILE,
               lead_record(BAD_STATUS_LEAD_ID, CURRENT_LOOP))
    write_json(leads / FOREIGN_LEAD_FILE,
               lead_record(FOREIGN_LEAD_ID, FOREIGN_LOOP))

    write_json(clients / f"{CURRENT_PROJECT_ID}.json",
               project_record(CURRENT_PROJECT_ID, CURRENT_LEAD_ID))
    write_json(clients / f"{STALE_PROJECT_ID}.json",
               project_record(STALE_PROJECT_ID, STALE_LEAD_ID))
    write_json(clients / f"{NO_APPROVAL_PROJECT_ID}.json",
               project_record(NO_APPROVAL_PROJECT_ID, NO_APPROVAL_LEAD_ID))
    write_json(clients / f"{BAD_STATUS_PROJECT_ID}.json",
               project_record(BAD_STATUS_PROJECT_ID, BAD_STATUS_LEAD_ID))
    write_json(clients / f"{FOREIGN_PROJECT_ID}.json",
               project_record(FOREIGN_PROJECT_ID, FOREIGN_LEAD_ID))
    write_json(clients / f"{NO_LEAD_PROJECT_ID}.json",
               project_record(NO_LEAD_PROJECT_ID, None))

    write_json(deployments / f"{CURRENT_DEPLOYMENT_ID}.json",
               deployment_record(CURRENT_DEPLOYMENT_ID, CURRENT_PROJECT_ID))
    write_json(deployments / f"deployment-{STALE_PROJECT_ID}.json",
               deployment_record(f"deployment-{STALE_PROJECT_ID}",
                                 STALE_PROJECT_ID))
    write_json(deployments / f"deployment-{NO_APPROVAL_PROJECT_ID}.json",
               deployment_record(f"deployment-{NO_APPROVAL_PROJECT_ID}",
                                 NO_APPROVAL_PROJECT_ID))
    write_json(deployments / f"deployment-{BAD_STATUS_PROJECT_ID}.json",
               deployment_record(f"deployment-{BAD_STATUS_PROJECT_ID}",
                                 BAD_STATUS_PROJECT_ID,
                                 status="APPROVED_FOR_DEPLOYMENT"))
    write_json(deployments / f"deployment-{FOREIGN_PROJECT_ID}.json",
               deployment_record(f"deployment-{FOREIGN_PROJECT_ID}",
                                 FOREIGN_PROJECT_ID))
    write_json(deployments / f"deployment-{NO_LEAD_PROJECT_ID}.json",
               deployment_record(f"deployment-{NO_LEAD_PROJECT_ID}",
                                 NO_LEAD_PROJECT_ID))
    write_json(deployments / f"{MISSING_PROJECT_DEPLOYMENT_ID}.json",
               deployment_record(MISSING_PROJECT_DEPLOYMENT_ID,
                                 MISSING_PROJECT_ID))

    # Current-loop approvals. NO_APPROVAL_LEAD_ID intentionally has none.
    write_json(approvals / f"approval-{CURRENT_LEAD_ID}.json",
               approval_record(f"approval-{CURRENT_LEAD_ID}",
                               CURRENT_LEAD_ID, "APPROVED", CURRENT_LOOP))
    # Stale approval: belongs to a foreign loop, though the lead is current.
    write_json(approvals / f"approval-{STALE_LEAD_ID}.json",
               approval_record(f"approval-{STALE_LEAD_ID}",
                               STALE_LEAD_ID, "APPROVED", FOREIGN_LOOP))
    write_json(approvals / f"approval-{BAD_STATUS_LEAD_ID}.json",
               approval_record(f"approval-{BAD_STATUS_LEAD_ID}",
                               BAD_STATUS_LEAD_ID, "APPROVED", CURRENT_LOOP))

    if with_state:
        write_json(state_file, state_record(CURRENT_LOOP, stage))
    else:
        state_file.unlink(missing_ok=True)

    return leads, approvals, clients, deployments, state, state_file


def patch_modules(tmp):
    deployment_approval_engine_mod.ROOT = tmp
    deployment_approval_engine_mod.DEPLOYMENTS = tmp / "deployments"
    deployment_approval_engine_mod.CLIENTS = tmp / "clients"
    deployment_approval_engine_mod.STATE_FILE = tmp / "state" / "loop-state.json"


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


def expect_blocked(call, name):
    try:
        call()
        blocked = False
        message = ""
    except RuntimeError as exc:
        blocked = CROSS_LOOP_BLOCKED in str(exc)
        message = str(exc)
    except Exception as exc:
        blocked = False
        message = str(exc)

    results = []
    results.append(check(f"{name} fails closed", blocked, message))
    return results, blocked, message


def expect_execution_blocked(call, name):
    try:
        call()
        blocked = False
        message = ""
    except RuntimeError as exc:
        blocked = EXECUTION_BLOCKED in str(exc)
        message = str(exc)
    except Exception as exc:
        blocked = False
        message = str(exc)

    results = []
    results.append(check(f"{name} fails closed", blocked, message))
    return results, blocked, message


def audit_path(tmp, deployment_id):
    return tmp / "state" / "audit" / f"deployment-audit-{deployment_id}.json"


# ---------------------------------------------------------------------------
# A. SAME-LOOP DEPLOYMENT EXECUTION SUCCEEDS
# ---------------------------------------------------------------------------

def run_same_loop_success(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — SAME-LOOP DEPLOYMENT EXECUTION")
    print()

    build_fixture(tmp)
    patch_modules(tmp)

    results = []

    try:
        deployment_approval_engine_mod.approve_deployment(
            CURRENT_DEPLOYMENT_ID)
        approve_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        approve_ok = False

    results.append(check(
        "Same-loop deployment execution succeeds", approve_ok))

    deployment = load_json(tmp / "deployments" / f"{CURRENT_DEPLOYMENT_ID}.json")
    results.append(check(
        "Deployment status APPROVED_FOR_DEPLOYMENT",
        deployment.get("status") == "APPROVED_FOR_DEPLOYMENT"))
    results.append(check(
        "Deployment approved_by Hanif",
        deployment.get("approved_by") == "Hanif"))
    results.append(check(
        "Deployment notes TEST APPROVAL ONLY",
        "TEST APPROVAL ONLY" in deployment.get("notes", "")))
    results.append(check(
        "Deployment production_deployment_authorized false",
        deployment["checks"]["production_deployment_authorized"] is False))
    results.append(check(
        "Deployment client_delivery_authorized false",
        deployment["checks"]["client_delivery_authorized"] is False))
    results.append(check(
        "Deployment safety production_deployment false",
        deployment["safety"]["production_deployment"] is False))
    results.append(check(
        "Deployment safety external_communication false",
        deployment["safety"]["external_communication"] is False))

    project = load_json(tmp / "clients" / f"{CURRENT_PROJECT_ID}.json")
    results.append(check(
        "Project status deployment_approved",
        project.get("status") == "deployment_approved"))

    state = load_json(tmp / "state" / "loop-state.json")
    results.append(check(
        "Stage advances to delivery_preparation",
        state.get("stage") == "delivery_preparation"))
    results.append(check(
        "State status deployment_approved",
        state.get("status") == "deployment_approved"))

    audit_file = audit_path(tmp, CURRENT_DEPLOYMENT_ID)
    results.append(check(
        "Audit record written under state/audit/",
        audit_file.exists()))

    if audit_file.exists():
        audit = load_json(audit_file)
        results.append(check(
            "Audit result APPROVED / event DEPLOYMENT_APPROVED",
            audit.get("result") == "APPROVED"
            and audit.get("event") == "DEPLOYMENT_APPROVED"))
        results.append(check(
            "Audit carries current-loop provenance",
            audit.get("loop_id") == CURRENT_LOOP
            and audit.get("lead_id") == CURRENT_LEAD_ID
            and audit.get("project_id") == CURRENT_PROJECT_ID))
        results.append(check(
            "Audit marks simulation only / no external comms",
            audit.get("simulation") is True
            and audit.get("mode") == "SIMULATION"
            and audit.get("external_communication") is False))

    foreign = load_json(
        tmp / "deployments" / f"deployment-{FOREIGN_PROJECT_ID}.json")
    results.append(check(
        "Foreign deployment left untouched",
        foreign.get("status") == "READY_FOR_HANIF_APPROVAL"))

    return results


# ---------------------------------------------------------------------------
# B. MISSING DEPLOYMENT FILE FAILS CLOSED (NO AUDIT)
# ---------------------------------------------------------------------------

def run_missing_deployment(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING DEPLOYMENT FILE")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    try:
        deployment_approval_engine_mod.approve_deployment(
            MISSING_DEPLOYMENT_ID)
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
        "Missing deployment file raises FileNotFoundError",
        blocked, message))
    results.append(check(
        "No audit record written (no provenance)",
        not audit_path(tmp, MISSING_DEPLOYMENT_ID).exists()))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# C. MISSING PROJECT RECORD FAILS CLOSED (NO AUDIT)
# ---------------------------------------------------------------------------

def run_missing_project(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING PROJECT RECORD")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    try:
        deployment_approval_engine_mod.approve_deployment(
            MISSING_PROJECT_DEPLOYMENT_ID)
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
        "Missing project record raises FileNotFoundError",
        blocked, message))
    results.append(check(
        "No audit record written (no provenance)",
        not audit_path(tmp, MISSING_PROJECT_DEPLOYMENT_ID).exists()))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# D. MISSING STATE FAILS CLOSED (NO AUDIT)
# ---------------------------------------------------------------------------

def run_missing_state(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING STATE")
    print()

    build_fixture(tmp, with_state=False)
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    results, blocked, message = expect_blocked(
        lambda: deployment_approval_engine_mod.approve_deployment(
            CURRENT_DEPLOYMENT_ID),
        "Missing state deployment execution")

    results.append(check(
        "Message reports current state is missing",
        message and "current state is missing" in message, message))
    results.append(check(
        "No audit record written (no provenance)",
        not audit_path(tmp, CURRENT_DEPLOYMENT_ID).exists()))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# E. FOREIGN-LOOP PROJECT FAILS CLOSED (NO AUDIT)
# ---------------------------------------------------------------------------

def run_foreign_blocked(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — FOREIGN-LOOP PROJECT BLOCKED")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    results, blocked, message = expect_blocked(
        lambda: deployment_approval_engine_mod.approve_deployment(
            f"deployment-{FOREIGN_PROJECT_ID}"),
        "Foreign-loop deployment execution")

    results.append(check(
        "Message identifies foreign lead loop and current loop",
        message and str(FOREIGN_LOOP) in message
        and str(CURRENT_LOOP) in message, message))
    results.append(check(
        "No audit record written (no provenance)",
        not audit_path(tmp, f"deployment-{FOREIGN_PROJECT_ID}").exists()))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# F. MISSING LEAD_ID FAILS CLOSED (NO AUDIT)
# ---------------------------------------------------------------------------

def run_missing_lead_id(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING LEAD_ID")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    results, blocked, message = expect_blocked(
        lambda: deployment_approval_engine_mod.approve_deployment(
            f"deployment-{NO_LEAD_PROJECT_ID}"),
        "Missing lead_id deployment execution")

    results.append(check(
        "Message reports loop None treated as foreign/unknown",
        message and "loop None" in message
        and str(CURRENT_LOOP) in message, message))
    results.append(check(
        "No audit record written (no provenance)",
        not audit_path(tmp, f"deployment-{NO_LEAD_PROJECT_ID}").exists()))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# G. MISSING / EXPIRED APPROVAL BLOCKED (AUDIT REJECTED)
# ---------------------------------------------------------------------------

def run_missing_approval(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING / EXPIRED APPROVAL")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before_no_audit = snapshot_without_audit(tmp)

    deployment_id = f"deployment-{NO_APPROVAL_PROJECT_ID}"
    results, blocked, message = expect_execution_blocked(
        lambda: deployment_approval_engine_mod.approve_deployment(
            deployment_id),
        "Missing-approval deployment execution")

    results.append(check(
        "Message reports no valid approval for the lead",
        message and "no valid approval for lead" in message
        and NO_APPROVAL_LEAD_ID in message, message))

    audit_file = audit_path(tmp, deployment_id)
    results.append(check(
        "Rejection audit record written",
        audit_file.exists()))

    if audit_file.exists():
        audit = load_json(audit_file)
        results.append(check(
            "Rejection audit result REJECTED / event rejected",
            audit.get("result") == "REJECTED"
            and audit.get("event") == "DEPLOYMENT_ATTEMPT_REJECTED"))
        results.append(check(
            "Rejection audit records current-loop provenance",
            audit.get("loop_id") == CURRENT_LOOP
            and audit.get("lead_id") == NO_APPROVAL_LEAD_ID
            and audit.get("approval_id") is None))
        results.append(check(
            "Rejection audit failure_reason matches block",
            audit.get("failure_reason")
            and "no valid approval" in audit.get("failure_reason")))

    results.append(check(
        "Deployment/project/state unchanged (audit excluded)",
        snapshot_without_audit(tmp) == before_no_audit))

    return results


# ---------------------------------------------------------------------------
# H. STALE / FOREIGN-LOOP APPROVAL BLOCKED (AUDIT REJECTED)
# ---------------------------------------------------------------------------

def run_stale_approval(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — STALE FOREIGN-LOOP APPROVAL")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before_no_audit = snapshot_without_audit(tmp)

    deployment_id = f"deployment-{STALE_PROJECT_ID}"
    results, blocked, message = expect_execution_blocked(
        lambda: deployment_approval_engine_mod.approve_deployment(
            deployment_id),
        "Stale-approval deployment execution")

    results.append(check(
        "Message identifies stale approval loop vs current loop",
        message and f"approval-{STALE_LEAD_ID}" in message
        and str(FOREIGN_LOOP) in message
        and str(CURRENT_LOOP) in message, message))

    audit_file = audit_path(tmp, deployment_id)
    results.append(check(
        "Rejection audit record written",
        audit_file.exists()))

    if audit_file.exists():
        audit = load_json(audit_file)
        results.append(check(
            "Rejection audit records stale approval_id",
            audit.get("result") == "REJECTED"
            and audit.get("approval_id") == f"approval-{STALE_LEAD_ID}"
            and audit.get("loop_id") == CURRENT_LOOP))

    results.append(check(
        "Deployment/project/state unchanged (audit excluded)",
        snapshot_without_audit(tmp) == before_no_audit))

    return results


# ---------------------------------------------------------------------------
# I. FORBIDDEN STATUS BLOCKED (AUDIT REJECTED)
# ---------------------------------------------------------------------------

def run_forbidden_status(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — FORBIDDEN DEPLOYMENT STATUS")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before_no_audit = snapshot_without_audit(tmp)

    deployment_id = f"deployment-{BAD_STATUS_PROJECT_ID}"

    try:
        deployment_approval_engine_mod.approve_deployment(deployment_id)
        blocked = False
        message = ""
    except ValueError as exc:
        blocked = "not awaiting approval" in str(exc)
        message = str(exc)
    except Exception as exc:
        blocked = False
        message = str(exc)

    results = []
    results.append(check(
        "Forbidden status fails closed (not awaiting approval)",
        blocked, message))
    results.append(check(
        "Message reports current status",
        message and "APPROVED_FOR_DEPLOYMENT" in message, message))

    audit_file = audit_path(tmp, deployment_id)
    results.append(check(
        "Rejection audit record written",
        audit_file.exists()))

    if audit_file.exists():
        audit = load_json(audit_file)
        results.append(check(
            "Rejection audit result REJECTED",
            audit.get("result") == "REJECTED"
            and audit.get("loop_id") == CURRENT_LOOP))

    results.append(check(
        "Deployment/project/state unchanged (audit excluded)",
        snapshot_without_audit(tmp) == before_no_audit))

    return results


# ---------------------------------------------------------------------------
# J. ILLEGAL TRANSITION BLOCKED BEFORE ANY WRITE (AUDIT REJECTED)
# ---------------------------------------------------------------------------

def run_illegal_transition(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — ILLEGAL TRANSITION (NO PARTIAL WRITE)")
    print()

    # Valid current-loop artifact + approval, but an illegal stage.
    build_fixture(tmp, stage="payment_workflow")
    patch_modules(tmp)
    before_no_audit = snapshot_without_audit(tmp)

    try:
        deployment_approval_engine_mod.approve_deployment(
            CURRENT_DEPLOYMENT_ID)
        blocked = False
        message = ""
    except RuntimeError as exc:
        blocked = ILLEGAL_TRANSITION in str(exc)
        message = str(exc)
    except Exception as exc:
        blocked = False
        message = str(exc)

    results = []
    results.append(check(
        "Illegal-stage execution raises ILLEGAL STATE TRANSITION",
        blocked, message))
    results.append(check(
        "No deployment write leaked before the error",
        load_json(tmp / "deployments" / f"{CURRENT_DEPLOYMENT_ID}.json")
        .get("status") == "READY_FOR_HANIF_APPROVAL"))
    results.append(check(
        "No project write leaked before the error",
        load_json(tmp / "clients" / f"{CURRENT_PROJECT_ID}.json")
        .get("status") == "deployment_pending_approval"))
    results.append(check(
        "State stage not advanced",
        load_json(tmp / "state" / "loop-state.json")
        .get("stage") == "payment_workflow"))
    results.append(check(
        "Rejection audit record written",
        audit_path(tmp, CURRENT_DEPLOYMENT_ID).exists()))
    results.append(check(
        "Deployment/project/state unchanged (audit excluded)",
        snapshot_without_audit(tmp) == before_no_audit))

    return results


# ---------------------------------------------------------------------------
# K. REPLAY / DUPLICATE EXECUTION FAILS CLOSED
# ---------------------------------------------------------------------------

def run_replay_safe(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — REPLAY / DUPLICATE EXECUTION")
    print()

    results = []

    build_fixture(tmp)
    patch_modules(tmp)

    try:
        deployment_approval_engine_mod.approve_deployment(
            CURRENT_DEPLOYMENT_ID)
        first_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        first_ok = False

    results.append(check(
        "First deployment execution succeeds", first_ok))

    after_first = snapshot_tree(tmp)

    try:
        deployment_approval_engine_mod.approve_deployment(
            CURRENT_DEPLOYMENT_ID)
        second_ok = False
        second_message = "unexpectedly succeeded"
    except Exception as exc:
        second_ok = True
        second_message = str(exc)

    results.append(check(
        "Replayed execution fails (already decided)", second_ok,
        second_message))
    results.append(check(
        "Deployment/project/state unchanged after replay (audit excluded)",
        snapshot_without_audit(tmp)
        == snapshot_without_audit(after_first)))
    results.append(check(
        "Deployment stays APPROVED_FOR_DEPLOYMENT",
        load_json(tmp / "deployments" / f"{CURRENT_DEPLOYMENT_ID}.json")
        .get("status") == "APPROVED_FOR_DEPLOYMENT"))
    results.append(check(
        "No duplicate deployment files",
        len(list((tmp / "deployments").glob(
            f"deployment-{CURRENT_PROJECT_ID}*.json"))) == 1))
    results.append(check(
        "No duplicate audit records for one deployment",
        len(list((tmp / "state" / "audit").glob(
            f"deployment-audit-{CURRENT_DEPLOYMENT_ID}.json"))) == 1))

    audit_file = audit_path(tmp, CURRENT_DEPLOYMENT_ID)
    if audit_file.exists():
        audit = load_json(audit_file)
        results.append(check(
            "Replay overwrote audit with REJECTED record",
            audit.get("result") == "REJECTED"
            and audit.get("event") == "DEPLOYMENT_ATTEMPT_REJECTED"
            and audit.get("loop_id") == CURRENT_LOOP))

    return results


# ---------------------------------------------------------------------------
# L. AUDIT TRAIL LOCATION / COVERAGE
# ---------------------------------------------------------------------------

def run_audit_coverage(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — AUDIT TRAIL LOCATION / COVERAGE")
    print()

    build_fixture(tmp)
    patch_modules(tmp)

    # Drive the current-loop rejection paths so their audit records exist.
    for deployment_id in (
        f"deployment-{NO_APPROVAL_PROJECT_ID}",
        f"deployment-{STALE_PROJECT_ID}",
    ):
        try:
            deployment_approval_engine_mod.approve_deployment(deployment_id)
        except RuntimeError:
            pass
        except Exception:
            pass

    try:
        deployment_approval_engine_mod.approve_deployment(
            f"deployment-{BAD_STATUS_PROJECT_ID}")
    except ValueError:
        pass
    except Exception:
        pass

    # Drive the pre-provenance block paths (must write no audit).
    for deployment_id in (
        f"deployment-{FOREIGN_PROJECT_ID}",
        f"deployment-{NO_LEAD_PROJECT_ID}",
        MISSING_PROJECT_DEPLOYMENT_ID,
    ):
        try:
            deployment_approval_engine_mod.approve_deployment(deployment_id)
        except Exception:
            pass

    try:
        deployment_approval_engine_mod.approve_deployment(
            MISSING_DEPLOYMENT_ID)
    except Exception:
        pass

    results = []

    # Every audit record the engine produces lives under state/audit/ and is
    # named deployment-audit-<deployment_id>.json.
    audit_dir = tmp / "state" / "audit"
    audit_inside = True
    for path in audit_dir.rglob("*.json") if audit_dir.exists() else []:
        if not str(path.resolve()).startswith(str(tmp.resolve())):
            audit_inside = False

    results.append(check(
        "All audit records live inside state/audit under temp tree",
        audit_inside))

    # Rejection attempts that reached provenance must have audit records;
    # blocked-before-provenance attempts (foreign/missing) must not.
    for deployment_id in (
        f"deployment-{NO_APPROVAL_PROJECT_ID}",
        f"deployment-{STALE_PROJECT_ID}",
        f"deployment-{BAD_STATUS_PROJECT_ID}",
    ):
        results.append(check(
            f"Current-loop rejection {deployment_id} has audit record",
            audit_path(tmp, deployment_id).exists()))

    for deployment_id in (
        f"deployment-{FOREIGN_PROJECT_ID}",
        f"deployment-{NO_LEAD_PROJECT_ID}",
        MISSING_PROJECT_DEPLOYMENT_ID,
        MISSING_DEPLOYMENT_ID,
    ):
        results.append(check(
            f"Pre-provenance block {deployment_id} writes no audit",
            not audit_path(tmp, deployment_id).exists()))

    return results


# ---------------------------------------------------------------------------
# M. PROTECTED DATA
# ---------------------------------------------------------------------------

def run_protected_data(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — PROTECTED DATA")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    deployment_approval_engine_mod.approve_deployment(CURRENT_DEPLOYMENT_ID)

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

    engine = deployment_approval_engine_mod
    results.append(check(
        "deployment_approval_engine paths all patched inside temp tree",
        str(engine.ROOT).startswith(str(tmp.resolve()))
        and str(engine.DEPLOYMENTS).startswith(str(tmp.resolve()))
        and str(engine.CLIENTS).startswith(str(tmp.resolve()))
        and str(engine.STATE_FILE).startswith(str(tmp.resolve()))))

    results.append(check(
        "SIMULATION_ONLY remains enabled",
        engine.SIMULATION_ONLY is True))

    return results


# ---------------------------------------------------------------------------
# N. STATIC SCAN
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

    deployment_source = (ROOT / "engine" /
                         "deployment_approval_engine.py").read_text(
                             encoding="utf-8")

    results.append(check(
        "Engine carries CROSS-LOOP DEPLOYMENT APPROVAL BLOCKED",
        CROSS_LOOP_BLOCKED in deployment_source))
    results.append(check(
        "Engine carries DEPLOYMENT EXECUTION BLOCKED",
        EXECUTION_BLOCKED in deployment_source))
    results.append(check(
        "Loop guard placed before first deployment/project/state write",
        deployment_source.index(CROSS_LOOP_BLOCKED)
        < deployment_source.index("save(deployment_path, deployment)")))
    results.append(check(
        "Approval validity checked before the state transition",
        deployment_source.index("find_approval_for_lead(lead_id)")
        < deployment_source.index('transition_state(state, '
                                   '"delivery_preparation")')))
    results.append(check(
        "Transition pre-validated before any write",
        deployment_source.index('transition_state(state, '
                                '"delivery_preparation")')
        < deployment_source.index("save(deployment_path, deployment)")))
    results.append(check(
        "write_audit present on success and rejection paths",
        deployment_source.count("write_audit(audit)") >= 2))
    results.append(check(
        "Audit marks simulation only and no external communication",
        '"mode": "SIMULATION"' in deployment_source
        and '"external_communication": False' in deployment_source
        and '"simulation": True' in deployment_source))
    results.append(check(
        "state_transition.STAGES unchanged (no new stage)",
        STAGES == KNOWN_STAGES))

    loop_source = (ROOT / "engine" / "loop.py").read_text(
        encoding="utf-8")
    results.append(check(
        "engine/loop.py carries no Milestone-11 token",
        CROSS_LOOP_BLOCKED not in loop_source
        and EXECUTION_BLOCKED not in loop_source
        and "deployment_execution_safety_regression" not in loop_source))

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
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT EXECUTION SAFETY")
    print("   AND AUDIT TRAIL REGRESSION (ISOLATED)")
    print()

    all_results = []
    live_before = snapshot_live()

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        all_results += run_same_loop_success(tmp_path)
        all_results += run_missing_deployment(tmp_path)
        all_results += run_missing_project(tmp_path)
        all_results += run_missing_state(tmp_path)
        all_results += run_foreign_blocked(tmp_path)
        all_results += run_missing_lead_id(tmp_path)
        all_results += run_missing_approval(tmp_path)
        all_results += run_stale_approval(tmp_path)
        all_results += run_forbidden_status(tmp_path)
        all_results += run_illegal_transition(tmp_path)
        all_results += run_replay_safe(tmp_path)
        all_results += run_audit_coverage(tmp_path)
        all_results += run_protected_data(tmp_path)

    all_results += run_static_scan()

    live_after = snapshot_live()
    all_results.append(check(
        "Live repo data untouched by entire regression",
        live_after == live_before))

    print()
    print("📊 DEPLOYMENT EXECUTION SAFETY REGRESSION RESULT")

    if all(all_results):
        print("✅ OVERALL: PASS")
        print()
        print("Same-loop deployment execution is decided normally.")
        print("Foreign-loop, missing-state, missing-artifact executions")
        print("  fail closed before any write and write no audit record.")
        print("Missing/stale approvals and forbidden statuses fail closed")
        print("  and are recorded as REJECTED in the audit trail.")
        print("Illegal transitions raise before any write (no partial "
              "write).")
        print("Replay remains safe; a second execution mutates nothing.")
        print("Every current-loop attempt has a state/audit record;")
        print("  blocked-before-provenance attempts write none.")
        print("No external_communication: true recorded anywhere.")
        print("No network/subprocess behavior; no new lifecycle stages.")
        print("engine/loop.py unchanged and contains no Milestone-11 token.")
        print("All tests ran against isolated temp fixtures.")
        print("Live repo data was not read or written by the engine.")
        return 0

    failed = sum(1 for result in all_results if not result)
    print(f"❌ OVERALL: FAIL ({failed} failed checks)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
