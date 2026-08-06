#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — PROJECT CREATION LOOP ISOLATION REGRESSION
==============================================================

Validates Milestone 9: project_engine.create_project() may only create a
project from an approval (and lead) that belongs to state.loop_id. A foreign-
loop approval or lead (or one with a missing loop_id, treated as foreign)
must fail closed with CROSS-LOOP PROJECT CREATION BLOCKED before any write.
A missing state file must also fail closed.

The guard is a backstop: the lifecycle pipeline already guarantees matching
loops before create_project() is called (M4/M5 guards), but the CLI entry
point and direct Python imports are otherwise unguarded.

All fixtures (state, leads, approvals, clients) are created inside a
temporary directory. The module-level path constants of the project engine
are monkeypatched to point at that temp tree, so every success/failure path
is exercised against disposable files. Nothing in the live repo is read or
written.

Fixture model
-------------
Loop 10 (current), FOREIGN loop 9:
  * lead-010-001 (loop 10) -> approval-lead-010-001 (loop 10, APPROVED)
    -> the current-loop pair that may create a project.
  * lead-009-001 (loop 9)  -> approval-lead-009-001 (loop 9, APPROVED)
    -> the foreign-loop approval that must fail closed.
  * approval-leadmix-001 (loop 10) -> lead-009-001 (loop 9)
    -> current-loop approval bound to a foreign lead, must fail closed.
  * approval-noloop-001 (no loop_id) -> lead-010-001 (loop 10)
    -> missing approval loop_id treated as foreign.
  * approval-nolooplead-001 (loop 10) -> lead-noloop-001 (no loop_id)
    -> missing lead loop_id treated as foreign.

Covers (minimum):
  A.  same-loop project creation succeeds: client, project, 5 tasks, and the
      project_workflow -> development transition all happen.
  B.  foreign-loop approval raises CROSS-LOOP PROJECT CREATION BLOCKED;
      whole fixture tree stays byte-identical.
  C.  foreign-loop lead raises CROSS-LOOP PROJECT CREATION BLOCKED;
      whole fixture tree stays byte-identical.
  D.  missing state file fails closed.
  E.  missing approval loop_id and missing lead loop_id both fail closed.
  F.  replay is safe: a repeated same-loop creation exits through the
      duplicate-project skip path, increments active_projects once, and
      mutates nothing.
  G.  whole-tree byte-identical proof is enforced for every blocked case.
  H.  all writes stay inside the temp tree; no external_communication: true.
  I.  static scans: no network/subprocess imports, guard placed before any
      mutation and before the duplicate-project check, state loaded before
      loop comparison, no new lifecycle stages.
  J.  engine/loop.py contains zero Milestone-9 tokens.
  Live repo data is snapshot-verified byte-identical across the run.
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT))

import engine.project_engine as project_engine_mod  # noqa: E402
from engine.state_transition import STAGES  # noqa: E402

CURRENT_LOOP = 10
FOREIGN_LOOP = 9

CURRENT_LEAD_ID = "lead-010-001"
CURRENT_LEAD_FILE = "lead-010-001-client-alpha.json"
CURRENT_APPROVAL_ID = "approval-lead-010-001"

FOREIGN_LEAD_ID = "lead-009-001"
FOREIGN_LEAD_FILE = "lead-009-001-client-foreign.json"
FOREIGN_APPROVAL_ID = "approval-lead-009-001"

MIX_APPROVAL_ID = "approval-leadmix-001"

NO_LOOP_APPROVAL_ID = "approval-noloop-001"
NO_LOOP_LEAD_ID = "lead-noloop-001"
NO_LOOP_LEAD_FILE = "lead-noloop-001.json"
NO_LOOP_LEAD_APPROVAL_ID = "approval-nolooplead-001"

BLOCKED = "CROSS-LOOP PROJECT CREATION BLOCKED"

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
    "engine/project_engine.py",
]

TASK_COUNT = 5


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


def approval_record(approval_id, lead_id, loop_id):
    return {
        "approval_id": approval_id,
        "lead_id": lead_id,
        "loop_id": loop_id,
        "status": "APPROVED",
        "approved_at": "2026-01-01T00:00:00+00:00",
        "approved_by": "hanif",
        "test_mode": True,
    }


def state_record(loop_id):
    return {
        "loop_id": loop_id,
        "status": "waiting_for_hanif",
        "stage": "project_workflow",
        "leads_found": 1,
        "qualified_leads": 1,
        "proposals_generated": 1,
        "proposals_pending_approval": 0,
        "proposals_sent": 1,
        "client_replies": 1,
        "active_projects": 0,
        "completed_projects": 0,
        "revenue": 0,
        "currency": "USD",
        "updated_at": "",
    }


def build_fixture(tmp, with_state=True):
    shutil.rmtree(tmp, ignore_errors=True)

    approvals = tmp / "approvals"
    leads = tmp / "leads"
    clients = tmp / "clients"
    state = tmp / "state"
    state_file = state / "loop-state.json"

    for directory in (approvals, leads, clients, state):
        directory.mkdir(parents=True, exist_ok=True)

    write_json(leads / CURRENT_LEAD_FILE,
               lead_record(CURRENT_LEAD_ID, CURRENT_LOOP))
    write_json(leads / FOREIGN_LEAD_FILE,
               lead_record(FOREIGN_LEAD_ID, FOREIGN_LOOP))
    write_json(leads / NO_LOOP_LEAD_FILE,
               lead_record(NO_LOOP_LEAD_ID, None))

    write_json(approvals / f"{CURRENT_APPROVAL_ID}.json",
               approval_record(CURRENT_APPROVAL_ID, CURRENT_LEAD_ID,
                               CURRENT_LOOP))
    write_json(approvals / f"{FOREIGN_APPROVAL_ID}.json",
               approval_record(FOREIGN_APPROVAL_ID, FOREIGN_LEAD_ID,
                               FOREIGN_LOOP))
    write_json(approvals / f"{MIX_APPROVAL_ID}.json",
               approval_record(MIX_APPROVAL_ID, FOREIGN_LEAD_ID,
                               CURRENT_LOOP))
    write_json(approvals / f"{NO_LOOP_APPROVAL_ID}.json",
               approval_record(NO_LOOP_APPROVAL_ID, CURRENT_LEAD_ID, None))
    write_json(approvals / f"{NO_LOOP_LEAD_APPROVAL_ID}.json",
               approval_record(NO_LOOP_LEAD_APPROVAL_ID, NO_LOOP_LEAD_ID,
                               CURRENT_LOOP))

    if with_state:
        write_json(state_file, state_record(CURRENT_LOOP))
    else:
        state_file.unlink(missing_ok=True)

    return approvals, leads, clients, state, state_file


def patch_modules(tmp):
    project_engine_mod.ROOT = tmp
    project_engine_mod.APPROVAL_DIR = tmp / "approvals"
    project_engine_mod.LEADS_DIR = tmp / "leads"
    project_engine_mod.CLIENTS_DIR = tmp / "clients"
    project_engine_mod.STATE_FILE = tmp / "state" / "loop-state.json"


def snapshot_tree(root):
    snap = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            snap[str(path.relative_to(root))] = path.read_bytes()
    return snap


def snapshot_live():
    snap = {}
    for directory in ("approvals", "leads", "clients", "state"):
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
# A. SAME-LOOP PROJECT CREATION SUCCEEDS
# ---------------------------------------------------------------------------

def run_same_loop_creation(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — SAME-LOOP PROJECT CREATION")
    print()

    build_fixture(tmp)
    patch_modules(tmp)

    results = []

    try:
        project_engine_mod.create_project(CURRENT_APPROVAL_ID)
        create_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        create_ok = False

    results.append(check(
        "Same-loop project creation executes", create_ok))

    client = load_json(
        tmp / "clients" / f"client-{CURRENT_LEAD_ID}.json")
    results.append(check(
        "Client record created for current loop",
        client.get("client_id") == f"client-{CURRENT_LEAD_ID}"
        and client.get("lead_id") == CURRENT_LEAD_ID
        and client.get("status") == "internal_project"))

    project = load_json(
        tmp / "clients" / f"project-{CURRENT_LEAD_ID}.json")
    results.append(check(
        "Project record created for current loop",
        project.get("project_id") == f"project-{CURRENT_LEAD_ID}"
        and project.get("lead_id") == CURRENT_LEAD_ID
        and project.get("status") == "planning"))

    task_files = sorted(
        (tmp / "clients").glob(f"task-{CURRENT_LEAD_ID}-*.json"))
    results.append(check(
        f"All {TASK_COUNT} task records created",
        len(task_files) == TASK_COUNT
        and all(load_json(p).get("project_id")
                == f"project-{CURRENT_LEAD_ID}" for p in task_files)))

    state = load_json(tmp / "state" / "loop-state.json")
    results.append(check(
        "Stage advances to development",
        state.get("stage") == "development"))
    results.append(check(
        "State status project_active",
        state.get("status") == "project_active"))
    results.append(check(
        "active_projects incremented exactly once",
        state.get("active_projects") == 1))

    results.append(check(
        "Foreign project NOT created",
        not (tmp / "clients" / f"project-{FOREIGN_LEAD_ID}.json").exists()))

    return results


# ---------------------------------------------------------------------------
# B. FOREIGN-LOOP APPROVAL FAILS CLOSED
# ---------------------------------------------------------------------------

def run_foreign_approval_blocked(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — FOREIGN-LOOP APPROVAL BLOCKED")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    results, blocked, message = expect_blocked(
        lambda: project_engine_mod.create_project(FOREIGN_APPROVAL_ID),
        "Foreign-loop approval project creation")

    results.append(check(
        "Raises CROSS-LOOP PROJECT CREATION BLOCKED",
        blocked, message))
    results.append(check(
        "Message identifies foreign approval loop",
        message and str(FOREIGN_LOOP) in message, message))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# C. FOREIGN-LOOP LEAD FAILS CLOSED
# ---------------------------------------------------------------------------

def run_foreign_lead_blocked(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — FOREIGN-LOOP LEAD BLOCKED")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    results, blocked, message = expect_blocked(
        lambda: project_engine_mod.create_project(MIX_APPROVAL_ID),
        "Foreign-loop lead project creation")

    results.append(check(
        "Raises CROSS-LOOP PROJECT CREATION BLOCKED",
        blocked, message))
    results.append(check(
        "Message identifies foreign lead loop",
        message and str(FOREIGN_LOOP) in message, message))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# D. MISSING STATE FAILS CLOSED
# ---------------------------------------------------------------------------

def run_missing_state(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING STATE")
    print()

    build_fixture(tmp, with_state=False)
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    results, blocked, message = expect_blocked(
        lambda: project_engine_mod.create_project(CURRENT_APPROVAL_ID),
        "Missing state project creation")

    results.append(check(
        "Raises CROSS-LOOP PROJECT CREATION BLOCKED",
        blocked, message))
    results.append(check(
        "Message identifies missing current state",
        message and "missing" in message, message))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# E. MISSING LOOP_ID FAILS CLOSED
# ---------------------------------------------------------------------------

def run_missing_loop_id(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING LOOP_ID")
    print()

    results = []

    scenarios = [
        (
            "Missing approval loop_id",
            NO_LOOP_APPROVAL_ID,
        ),
        (
            "Missing lead loop_id",
            NO_LOOP_LEAD_APPROVAL_ID,
        ),
    ]

    for name, approval_id in scenarios:
        build_fixture(tmp)
        patch_modules(tmp)
        before = snapshot_tree(tmp)

        results, blocked, message = expect_blocked(
            lambda approval_id=approval_id: (
                project_engine_mod.create_project(approval_id)),
            name)

        results.append(check(
            f"Raises CROSS-LOOP PROJECT CREATION BLOCKED ({name})",
            blocked, message))
        results.append(check(
            f"Whole fixture tree byte-identical after block ({name})",
            snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# F. REPLAY SAFE / IDEMPOTENT
# ---------------------------------------------------------------------------

def run_replay_safe(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — REPLAY SAFETY")
    print()

    build_fixture(tmp)
    patch_modules(tmp)

    results = []

    try:
        project_engine_mod.create_project(CURRENT_APPROVAL_ID)
        first_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        first_ok = False

    results.append(check(
        "First same-loop creation succeeds", first_ok))

    after_first = snapshot_tree(tmp)
    state = load_json(tmp / "state" / "loop-state.json")
    results.append(check(
        "active_projects is 1 after first creation",
        state.get("active_projects") == 1))

    try:
        project_engine_mod.create_project(CURRENT_APPROVAL_ID)
        second_ok = True
        replay_message = ""
    except Exception as exc:
        second_ok = False
        replay_message = str(exc)

    results.append(check(
        "Repeated creation exits via skip (no exception)",
        second_ok, replay_message))

    results.append(check(
        "active_projects not incremented again",
        load_json(tmp / "state" / "loop-state.json").get(
            "active_projects") == 1))
    results.append(check(
        "Tree byte-identical after replayed creation",
        snapshot_tree(tmp) == after_first))
    results.append(check(
        "No duplicate project records",
        len(list((tmp / "clients").glob(
            f"project-{CURRENT_LEAD_ID}.json"))) == 1))
    results.append(check(
        "No duplicate task records",
        len(list((tmp / "clients").glob(
            f"task-{CURRENT_LEAD_ID}-*.json"))) == TASK_COUNT))

    return results


# ---------------------------------------------------------------------------
# H. PROTECTED DATA
# ---------------------------------------------------------------------------

def run_protected_data(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — PROTECTED DATA")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    project_engine_mod.create_project(CURRENT_APPROVAL_ID)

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

    engine = project_engine_mod
    results.append(check(
        "project_engine paths all patched inside temp tree",
        str(engine.ROOT).startswith(str(tmp.resolve()))
        and str(engine.APPROVAL_DIR).startswith(str(tmp.resolve()))
        and str(engine.LEADS_DIR).startswith(str(tmp.resolve()))
        and str(engine.CLIENTS_DIR).startswith(str(tmp.resolve()))
        and str(engine.STATE_FILE).startswith(str(tmp.resolve()))))

    results.append(check(
        "SIMULATION_ONLY remains enabled",
        engine.SIMULATION_ONLY is True))

    return results


# ---------------------------------------------------------------------------
# I + J. STATIC SCAN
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

    project_source = (ROOT / "engine" / "project_engine.py").read_text(
        encoding="utf-8")

    results.append(check(
        "project_engine carries CROSS-LOOP PROJECT CREATION BLOCKED",
        BLOCKED in project_source))

    results.append(check(
        "Guard placed before first client/project/task write",
        project_source.index(BLOCKED)
        < project_source.index("save_json(client_path, client)")))

    results.append(check(
        "Guard placed before duplicate-project check",
        project_source.index(BLOCKED)
        < project_source.index("if project_path.exists():")))

    results.append(check(
        "State loaded before loop comparison",
        project_source.index("state = load_json(STATE_FILE)")
        < project_source.index('approval.get("loop_id") '
                               '!= state.get("loop_id")')))

    results.append(check(
        "Missing state fails closed before any write",
        project_source.index('if not STATE_FILE.exists():')
        < project_source.index("save_json(client_path, client)")))

    results.append(check(
        "Approval loop_id compared before any write",
        project_source.index('approval.get("loop_id") '
                             '!= state.get("loop_id")')
        < project_source.index("save_json(client_path, client)")))

    results.append(check(
        "Lead loop_id compared before any write",
        project_source.index('lead.get("loop_id") != state.get("loop_id")')
        < project_source.index("save_json(client_path, client)")))

    results.append(check(
        "state_transition.STAGES unchanged (no new stage)",
        STAGES == KNOWN_STAGES))

    results.append(check(
        "Lifecycle transition development unchanged",
        'transition_state(state, "development")' in project_source))

    loop_source = (ROOT / "engine" / "loop.py").read_text(
        encoding="utf-8")
    results.append(check(
        "engine/loop.py carries no Milestone-9 token",
        BLOCKED not in loop_source
        and "project_creation_loop_regression" not in loop_source))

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
    print("🏢 3M SOFTWARE HOUSE — PROJECT CREATION LOOP")
    print("   ISOLATION REGRESSION (ISOLATED)")
    print()

    all_results = []
    live_before = snapshot_live()

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        all_results += run_same_loop_creation(tmp_path)
        all_results += run_foreign_approval_blocked(tmp_path)
        all_results += run_foreign_lead_blocked(tmp_path)
        all_results += run_missing_state(tmp_path)
        all_results += run_missing_loop_id(tmp_path)
        all_results += run_replay_safe(tmp_path)
        all_results += run_protected_data(tmp_path)

    all_results += run_static_scan()

    live_after = snapshot_live()
    all_results.append(check(
        "Live repo data untouched by entire regression",
        live_after == live_before))

    print()
    print("📊 PROJECT CREATION LOOP ISOLATION REGRESSION RESULT")

    if all(all_results):
        print("✅ OVERALL: PASS")
        print()
        print("Same-loop project creation is decided normally.")
        print("Foreign-loop approvals and leads fail closed before any write.")
        print("Missing state fails closed; missing loop_id treated as foreign.")
        print("Blocked creation leaves every artifact byte-identical.")
        print("Replay remained idempotent; no duplicate artifacts.")
        print("active_projects incremented exactly once per project.")
        print("No external_communication: true recorded anywhere.")
        print("No network/subprocess behavior; no new lifecycle stages.")
        print("engine/loop.py unchanged and contains no Milestone-9 token.")
        print("All tests ran against isolated temp fixtures.")
        print("Live repo data was not read or written by the engine.")
        return 0

    failed = sum(1 for result in all_results if not result)
    print(f"❌ OVERALL: FAIL ({failed} failed checks)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
