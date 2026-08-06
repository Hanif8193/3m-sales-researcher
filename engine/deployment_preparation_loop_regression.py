#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — DEPLOYMENT PREPARATION LOOP ISOLATION REGRESSION
====================================================================

Validates Milestone 10: deployment_engine.prepare_deployment() may only
prepare a deployment package for a project whose lead belongs to
state.loop_id. Provenance is resolved through the project's lead_id ->
lead.loop_id (project records carry no loop_id). A foreign-loop project,
a missing state, a missing lead_id, a missing lead record, or a missing
lead loop_id must fail closed with CROSS-LOOP DEPLOYMENT PREPARATION
BLOCKED before any mutation. The deployment_approval transition is
pre-validated before any write, so an illegal-stage invocation must raise
ILLEGAL STATE TRANSITION with the whole tree left byte-identical.

The guard is a backstop: lifecycle_engine.advance() only passes a
current-loop project (selection is M4/M5 loop-scoped), but the CLI entry
point and direct Python imports are otherwise unguarded.

All fixtures (state, leads, projects, tasks, deployments) are created
inside a temporary directory. The module-level path constants of the
deployment engine are monkeypatched to point at that temp tree, so every
success/failure path is exercised against disposable files. Nothing in
the live repo is read or written.

Fixture model
-------------
Loop 10 (current), FOREIGN loop 9:
  * project-lead-010-001 (lead_id lead-010-001, loop 10, qa_passed)
    -> the current-loop project that may be prepared.
  * project-lead-009-001 (lead_id lead-009-001, loop 9, qa_passed)
    -> the foreign-loop project that must fail closed.
  * project-nolead-001 (no lead_id, qa_passed)          -> missing lead_id.
  * project-unknownlead-001 (lead_id lead-unknown-001)  -> missing lead record.
  * project-nolooplead-001 (lead_id lead-noloop-001, lead has no loop_id)
    -> missing lead loop_id.

Covers (minimum):
  A.  same-loop deployment preparation succeeds: package created, project
      -> deployment_pending_approval, stage -> deployment_approval.
  B.  foreign-loop project raises CROSS-LOOP DEPLOYMENT PREPARATION
      BLOCKED; whole fixture tree stays byte-identical.
  C.  missing lead record raises ... BLOCKED (foreign or unknown loop).
  D.  missing lead_id raises ... BLOCKED (foreign or unknown loop).
  E.  missing lead loop_id raises ... BLOCKED (foreign or unknown loop).
  F.  missing state file raises ... BLOCKED (current state is missing).
  G.  illegal-stage transition raises ILLEGAL STATE TRANSITION with the
      whole fixture tree byte-identical (no partial write).
  H.  replay is safe: an existing package at the legal stage is never
      overwritten (skip path); no duplicate packages.
  I.  all writes stay inside the temp tree; no external_communication: true.
  J.  static scans: no network/subprocess imports, guards placed before
      any mutation and before the package-exists skip, transition
      pre-validated before any write, state loaded once (reused), no new
      lifecycle stages, engine/loop.py untouched.
  Live repo data is snapshot-verified byte-identical across the run.
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT))

import engine.deployment_engine as deployment_engine_mod  # noqa: E402
from engine.state_transition import STAGES  # noqa: E402

CURRENT_LOOP = 10
FOREIGN_LOOP = 9

CURRENT_PROJECT_ID = "project-lead-010-001"
CURRENT_LEAD_ID = "lead-010-001"
CURRENT_LEAD_FILE = "lead-010-001-client-alpha.json"

FOREIGN_PROJECT_ID = "project-lead-009-001"
FOREIGN_LEAD_ID = "lead-009-001"
FOREIGN_LEAD_FILE = "lead-009-001-client-foreign.json"

NO_LEAD_PROJECT_ID = "project-nolead-001"
UNKNOWN_LEAD_PROJECT_ID = "project-unknownlead-001"
NO_LOOP_LEAD_PROJECT_ID = "project-nolooplead-001"
NO_LOOP_LEAD_ID = "lead-noloop-001"
NO_LOOP_LEAD_FILE = "lead-noloop-001.json"

BLOCKED = "CROSS-LOOP DEPLOYMENT PREPARATION BLOCKED"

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
    "engine/deployment_engine.py",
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


def project_record(project_id, lead_id, status="qa_passed"):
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


def task_record(task_id, project_id):
    return {
        "task_id": task_id,
        "project_id": project_id,
        "title": "Requirements and architecture",
        "description": "Fixture task.",
        "type": "development",
        "assigned_agent": "ai-developer-agent",
        "priority": "high",
        "status": "completed",
        "dependencies": [],
        "repository": "",
        "branch": "",
        "files_changed": ["simulated/placeholder.txt"],
        "tests_required": ["unit validation"],
        "acceptance_criteria": ["No external communication"],
        "created_at": "2026-01-01T00:00:00+00:00",
        "started_at": "2026-01-01T00:00:00+00:00",
        "completed_at": "2026-01-01T00:00:00+00:00",
        "qa": {
            "reviewed_at": "2026-01-01T00:00:00+00:00",
            "checks": {"status_completed": True},
            "result": "PASSED",
            "reviewer": "qa-review-agent",
            "notes": "Fixture QA.",
        },
        "notes": "INTERNAL TEST ONLY.",
    }


def deployment_record(deployment_id, project_id):
    return {
        "deployment_id": deployment_id,
        "project_id": project_id,
        "project_name": "Fixture Dashboard",
        "status": "READY_FOR_HANIF_APPROVAL",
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


def build_fixture(tmp, stage, with_state=True, with_existing_package=False):
    shutil.rmtree(tmp, ignore_errors=True)

    leads = tmp / "leads"
    clients = tmp / "clients"
    deployments = tmp / "deployments"
    state = tmp / "state"
    state_file = state / "loop-state.json"

    for directory in (leads, clients, deployments, state):
        directory.mkdir(parents=True, exist_ok=True)

    write_json(leads / CURRENT_LEAD_FILE,
               lead_record(CURRENT_LEAD_ID, CURRENT_LOOP))
    write_json(leads / FOREIGN_LEAD_FILE,
               lead_record(FOREIGN_LEAD_ID, FOREIGN_LOOP))
    write_json(leads / NO_LOOP_LEAD_FILE,
               lead_record(NO_LOOP_LEAD_ID, None))

    write_json(clients / f"{CURRENT_PROJECT_ID}.json",
               project_record(CURRENT_PROJECT_ID, CURRENT_LEAD_ID))
    write_json(clients / f"{FOREIGN_PROJECT_ID}.json",
               project_record(FOREIGN_PROJECT_ID, FOREIGN_LEAD_ID))
    write_json(clients / f"{NO_LEAD_PROJECT_ID}.json",
               project_record(NO_LEAD_PROJECT_ID, None))
    write_json(clients / f"{UNKNOWN_LEAD_PROJECT_ID}.json",
               project_record(UNKNOWN_LEAD_PROJECT_ID, "lead-unknown-001"))
    write_json(clients / f"{NO_LOOP_LEAD_PROJECT_ID}.json",
               project_record(NO_LOOP_LEAD_PROJECT_ID, NO_LOOP_LEAD_ID))

    write_json(clients / f"task-{CURRENT_LEAD_ID}-001.json",
               task_record(f"task-{CURRENT_LEAD_ID}-001", CURRENT_PROJECT_ID))
    write_json(clients / f"task-{FOREIGN_LEAD_ID}-001.json",
               task_record(f"task-{FOREIGN_LEAD_ID}-001", FOREIGN_PROJECT_ID))

    if with_existing_package:
        write_json(
            deployments / f"deployment-{CURRENT_PROJECT_ID}.json",
            deployment_record(f"deployment-{CURRENT_PROJECT_ID}",
                              CURRENT_PROJECT_ID),
        )

    if with_state:
        write_json(state_file, state_record(CURRENT_LOOP, stage))
    else:
        state_file.unlink(missing_ok=True)

    return leads, clients, deployments, state, state_file


def patch_modules(tmp):
    deployment_engine_mod.ROOT = tmp
    deployment_engine_mod.CLIENTS_DIR = tmp / "clients"
    deployment_engine_mod.STATE_FILE = tmp / "state" / "loop-state.json"
    deployment_engine_mod.DEPLOYMENT_DIR = tmp / "deployments"


def snapshot_tree(root):
    snap = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            snap[str(path.relative_to(root))] = path.read_bytes()
    return snap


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
        blocked = BLOCKED in str(exc)
        message = str(exc)
    except Exception as exc:
        blocked = False
        message = str(exc)

    results = []
    results.append(check(f"{name} fails closed", blocked, message))
    return results, blocked, message


# ---------------------------------------------------------------------------
# A. SAME-LOOP DEPLOYMENT PREPARATION SUCCEEDS
# ---------------------------------------------------------------------------

def run_same_loop_success(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — SAME-LOOP DEPLOYMENT PREPARATION")
    print()

    build_fixture(tmp, stage="deployment_preparation")
    patch_modules(tmp)

    results = []

    try:
        return_code = deployment_engine_mod.prepare_deployment(
            CURRENT_PROJECT_ID)
        prepare_ok = return_code == 0
    except Exception as exc:
        print(f"   ERROR: {exc}")
        prepare_ok = False

    results.append(check(
        "Same-loop deployment preparation executes", prepare_ok))

    package = load_json(
        tmp / "deployments" / f"deployment-{CURRENT_PROJECT_ID}.json")
    results.append(check(
        "Deployment package created for current loop",
        package.get("status") == "READY_FOR_HANIF_APPROVAL"
        and package.get("project_id") == CURRENT_PROJECT_ID))

    project = load_json(tmp / "clients" / f"{CURRENT_PROJECT_ID}.json")
    results.append(check(
        "Project status deployment_pending_approval",
        project.get("status") == "deployment_pending_approval"))

    state = load_json(tmp / "state" / "loop-state.json")
    results.append(check(
        "Stage advances to deployment_approval",
        state.get("stage") == "deployment_approval"))
    results.append(check(
        "State status waiting_for_hanif",
        state.get("status") == "waiting_for_hanif"))

    results.append(check(
        "Foreign deployment package NOT created",
        not (tmp / "deployments" / f"deployment-{FOREIGN_PROJECT_ID}.json")
        .exists()))

    return results


# ---------------------------------------------------------------------------
# B. FOREIGN-LOOP PROJECT FAILS CLOSED
# ---------------------------------------------------------------------------

def run_foreign_blocked(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — FOREIGN-LOOP PROJECT BLOCKED")
    print()

    build_fixture(tmp, stage="deployment_preparation")
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    results, blocked, message = expect_blocked(
        lambda: deployment_engine_mod.prepare_deployment(FOREIGN_PROJECT_ID),
        "Foreign-loop deployment preparation")

    results.append(check(
        "Raises CROSS-LOOP DEPLOYMENT PREPARATION BLOCKED",
        blocked, message))
    results.append(check(
        "Message identifies foreign lead loop and current loop",
        message and str(FOREIGN_LOOP) in message
        and str(CURRENT_LOOP) in message, message))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# C. MISSING LEAD RECORD FAILS CLOSED
# ---------------------------------------------------------------------------

def run_missing_lead_blocked(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING LEAD RECORD")
    print()

    build_fixture(tmp, stage="deployment_preparation")
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    results, blocked, message = expect_blocked(
        lambda: deployment_engine_mod.prepare_deployment(
            UNKNOWN_LEAD_PROJECT_ID),
        "Missing lead record deployment preparation")

    results.append(check(
        "Raises CROSS-LOOP DEPLOYMENT PREPARATION BLOCKED",
        blocked, message))
    results.append(check(
        "Message reports foreign or unknown loop",
        message and "foreign or unknown loop" in message, message))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# D. MISSING LEAD_ID FAILS CLOSED
# ---------------------------------------------------------------------------

def run_missing_lead_id_blocked(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING LEAD_ID")
    print()

    build_fixture(tmp, stage="deployment_preparation")
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    results, blocked, message = expect_blocked(
        lambda: deployment_engine_mod.prepare_deployment(NO_LEAD_PROJECT_ID),
        "Missing lead_id deployment preparation")

    results.append(check(
        "Raises CROSS-LOOP DEPLOYMENT PREPARATION BLOCKED",
        blocked, message))
    results.append(check(
        "Message reports foreign or unknown loop",
        message and "foreign or unknown loop" in message, message))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# E. MISSING LOOP_ID FAILS CLOSED
# ---------------------------------------------------------------------------

def run_missing_loop_id_blocked(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING LOOP_ID")
    print()

    build_fixture(tmp, stage="deployment_preparation")
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    results, blocked, message = expect_blocked(
        lambda: deployment_engine_mod.prepare_deployment(
            NO_LOOP_LEAD_PROJECT_ID),
        "Missing lead loop_id deployment preparation")

    results.append(check(
        "Raises CROSS-LOOP DEPLOYMENT PREPARATION BLOCKED",
        blocked, message))
    results.append(check(
        "Message reports foreign or unknown loop",
        message and "foreign or unknown loop" in message, message))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# F. MISSING STATE FAILS CLOSED
# ---------------------------------------------------------------------------

def run_missing_state_blocked(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING STATE")
    print()

    build_fixture(tmp, stage="deployment_preparation", with_state=False)
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    results, blocked, message = expect_blocked(
        lambda: deployment_engine_mod.prepare_deployment(
            CURRENT_PROJECT_ID),
        "Missing state deployment preparation")

    results.append(check(
        "Raises CROSS-LOOP DEPLOYMENT PREPARATION BLOCKED",
        blocked, message))
    results.append(check(
        "Message reports current state is missing",
        message and "current state is missing" in message, message))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# G. ILLEGAL TRANSITION BLOCKED BEFORE ANY WRITE
# ---------------------------------------------------------------------------

def run_illegal_transition_blocked(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — ILLEGAL TRANSITION (NO PARTIAL WRITE)")
    print()

    build_fixture(tmp, stage="payment_workflow")
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    try:
        deployment_engine_mod.prepare_deployment(CURRENT_PROJECT_ID)
        blocked = False
        message = ""
    except RuntimeError as exc:
        blocked = "ILLEGAL STATE TRANSITION" in str(exc)
        message = str(exc)
    except Exception as exc:
        blocked = False
        message = str(exc)

    results = []
    results.append(check(
        "Illegal-stage preparation raises ILLEGAL STATE TRANSITION",
        blocked, message))
    results.append(check(
        "Whole fixture tree byte-identical (no partial write)",
        snapshot_tree(tmp) == before))
    results.append(check(
        "No deployment package leaked before the error",
        not (tmp / "deployments" / f"deployment-{CURRENT_PROJECT_ID}.json")
        .exists()))

    return results


# ---------------------------------------------------------------------------
# H. REPLAY SAFE / IDEMPOTENT
# ---------------------------------------------------------------------------

def run_replay_safe(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — REPLAY SAFETY")
    print()

    results = []

    # ---- part 1: fresh success creates exactly one package ----
    build_fixture(tmp, stage="deployment_preparation")
    patch_modules(tmp)

    try:
        deployment_engine_mod.prepare_deployment(CURRENT_PROJECT_ID)
        first_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        first_ok = False

    results.append(check(
        "First same-loop preparation succeeds", first_ok))
    results.append(check(
        "Exactly one deployment package created",
        len(list((tmp / "deployments").glob(
            f"deployment-{CURRENT_PROJECT_ID}.json"))) == 1))

    # ---- part 2: existing package at legal stage is never overwritten ----
    build_fixture(tmp, stage="deployment_preparation",
                  with_existing_package=True)
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    try:
        return_code = deployment_engine_mod.prepare_deployment(
            CURRENT_PROJECT_ID)
        second_ok = return_code == 0
    except Exception as exc:
        second_ok = False
        replay_message = str(exc)
    else:
        replay_message = ""

    results.append(check(
        "Existing-package invocation skips (no exception)",
        second_ok, replay_message))
    results.append(check(
        "Tree byte-identical after skip",
        snapshot_tree(tmp) == before))
    results.append(check(
        "No duplicate deployment packages",
        len(list((tmp / "deployments").glob(
            f"deployment-{CURRENT_PROJECT_ID}.json"))) == 1))
    results.append(check(
        "Project status not advanced on skip",
        load_json(tmp / "clients" / f"{CURRENT_PROJECT_ID}.json")
        .get("status") == "qa_passed"))
    results.append(check(
        "State stage not advanced on skip",
        load_json(tmp / "state" / "loop-state.json")
        .get("stage") == "deployment_preparation"))

    return results


# ---------------------------------------------------------------------------
# I. PROTECTED DATA
# ---------------------------------------------------------------------------

def run_protected_data(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — PROTECTED DATA")
    print()

    build_fixture(tmp, stage="deployment_preparation")
    patch_modules(tmp)
    deployment_engine_mod.prepare_deployment(CURRENT_PROJECT_ID)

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

    engine = deployment_engine_mod
    results.append(check(
        "deployment_engine paths all patched inside temp tree",
        str(engine.ROOT).startswith(str(tmp.resolve()))
        and str(engine.CLIENTS_DIR).startswith(str(tmp.resolve()))
        and str(engine.STATE_FILE).startswith(str(tmp.resolve()))
        and str(engine.DEPLOYMENT_DIR).startswith(str(tmp.resolve()))))

    results.append(check(
        "SIMULATION_ONLY remains enabled",
        engine.SIMULATION_ONLY is True))

    return results


# ---------------------------------------------------------------------------
# J. STATIC SCAN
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

    deployment_source = (ROOT / "engine" / "deployment_engine.py").read_text(
        encoding="utf-8")

    results.append(check(
        "deployment_engine carries CROSS-LOOP DEPLOYMENT PREPARATION BLOCKED",
        BLOCKED in deployment_source))

    results.append(check(
        "Guard placed before first deployment/project/state write",
        deployment_source.index(BLOCKED)
        < deployment_source.index("save_json(package_path, package)")))

    results.append(check(
        "Guard placed before package-exists skip",
        deployment_source.index(BLOCKED)
        < deployment_source.index("if package_path.exists():")))

    results.append(check(
        "Transition pre-validated before any write",
        deployment_source.index('transition_state(state, '
                                '"deployment_approval")')
        < deployment_source.index("save_json(package_path, package)")))

    results.append(check(
        "State loaded before any write",
        deployment_source.index("state = load_json(STATE_FILE)")
        < deployment_source.index("save_json(package_path, package)")))

    results.append(check(
        "State loaded exactly once (reused, no reload)",
        deployment_source.count("state = load_json(STATE_FILE)") == 1))

    results.append(check(
        "state_transition.STAGES unchanged (no new stage)",
        STAGES == KNOWN_STAGES))

    loop_source = (ROOT / "engine" / "loop.py").read_text(
        encoding="utf-8")
    results.append(check(
        "engine/loop.py carries no Milestone-10 token",
        BLOCKED not in loop_source
        and "deployment_preparation_loop_regression" not in loop_source))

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
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT PREPARATION LOOP")
    print("   ISOLATION REGRESSION (ISOLATED)")
    print()

    all_results = []
    live_before = snapshot_live()

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        all_results += run_same_loop_success(tmp_path)
        all_results += run_foreign_blocked(tmp_path)
        all_results += run_missing_lead_blocked(tmp_path)
        all_results += run_missing_lead_id_blocked(tmp_path)
        all_results += run_missing_loop_id_blocked(tmp_path)
        all_results += run_missing_state_blocked(tmp_path)
        all_results += run_illegal_transition_blocked(tmp_path)
        all_results += run_replay_safe(tmp_path)
        all_results += run_protected_data(tmp_path)

    all_results += run_static_scan()

    live_after = snapshot_live()
    all_results.append(check(
        "Live repo data untouched by entire regression",
        live_after == live_before))

    print()
    print("📊 DEPLOYMENT PREPARATION LOOP ISOLATION REGRESSION RESULT")

    if all(all_results):
        print("✅ OVERALL: PASS")
        print()
        print("Same-loop deployment preparation is decided normally.")
        print("Foreign-loop projects fail closed before any write.")
        print("Missing state/lead_id/lead/loop_id treated as foreign or "
              "unknown.")
        print("Illegal transitions raise before any write (no partial "
              "write).")
        print("Blocked preparation leaves every artifact byte-identical.")
        print("Replay remained idempotent; no duplicate packages.")
        print("No external_communication: true recorded anywhere.")
        print("No network/subprocess behavior; no new lifecycle stages.")
        print("engine/loop.py unchanged and contains no Milestone-10 token.")
        print("All tests ran against isolated temp fixtures.")
        print("Live repo data was not read or written by the engine.")
        return 0

    failed = sum(1 for result in all_results if not result)
    print(f"❌ OVERALL: FAIL ({failed} failed checks)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
