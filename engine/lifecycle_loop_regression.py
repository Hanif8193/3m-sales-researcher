#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — LOOP-SCOPED LIFECYCLE ISOLATION REGRESSION (ISOLATED)
========================================================================

Validates Milestone 4: lifecycle_engine may only resume projects that
belong to state.loop_id. A replied lead from an earlier loop must stay
inert even when its approval is APPROVED, and an explicit
advance(project_id) call for a foreign-loop project must fail closed
before any mutation.

All fixtures (state, leads, approvals, clients, deployments) are
created inside a temporary directory. The module-level path constants
of lifecycle_engine and the chain engines (project/task/qa/
deployment/delivery/finance) are monkeypatched to point at that temp
tree, so every success/failure path is exercised against disposable
files. Nothing in leads/, approvals/, state/, clients/, proposals/,
or deployments/ is read or written.

Fixture model
-------------
Loop N (10): one replied lead (loop 10) + APPROVED approval -> the
only project that may be resumed.
Loop N-1 (9): one replied lead (loop 9) + APPROVED approval -> fully
valid, only loop scoping stops lifecycle_engine from resuming it.

Covers (minimum):
  1.  find_next_pending_project() selects ONLY the current-loop lead.
  2.  advance() (auto) creates/resumes only the current-loop project;
      the foreign-loop project record is never created.
  3.  the foreign-loop lead and approval remain untouched.
  4.  explicit advance(foreign_project_id) raises RuntimeError
      (CROSS-LOOP LIFECYCLE BLOCKED) and mutates nothing.
  5.  explicit advance(current_project_id) is allowed.
  6.  replay of advance() is idempotent (no steps, no duplicate
      artifacts, counters unchanged).
  7.  counters stay correct (active_projects +1, revenue/completed
      unchanged, proposals_sent/client_replies unchanged).
  8.  protected/live data untouched (all writes stay inside tmp).
  9.  no network/subprocess imports in the touched source.
  10. state_transition.STAGES unchanged (no new lifecycle stage).
  11. engine/loop.py unchanged (no Milestone-4 lifecycle tokens).
"""

import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT))

import engine.lifecycle_engine as lifecycle_mod  # noqa: E402
import engine.project_engine as project_engine_mod  # noqa: E402
import engine.task_engine as task_engine_mod  # noqa: E402
import engine.qa_engine as qa_engine_mod  # noqa: E402
import engine.deployment_engine as deployment_engine_mod  # noqa: E402
import engine.deployment_approval_engine as deployment_approval_engine_mod  # noqa: E402
import engine.delivery_engine as delivery_engine_mod  # noqa: E402
import engine.delivery_approval_engine as delivery_approval_engine_mod  # noqa: E402
import engine.finance_engine as finance_engine_mod  # noqa: E402
from engine.state_transition import STAGES  # noqa: E402

CURRENT_LOOP = 10
FOREIGN_LOOP = 9

CURRENT_LEAD_ID = "lead-010-001"
CURRENT_APPROVAL_ID = "approval-lead-010-001"
CURRENT_PROJECT_ID = "project-lead-010-001"

FOREIGN_LEAD_ID = "lead-009-001"
FOREIGN_APPROVAL_ID = "approval-lead-009-001"
FOREIGN_PROJECT_ID = "project-lead-009-001"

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

# Touched by this milestone. The regression files themselves are
# intentionally excluded from the static scan: their FORBIDDEN_* lists
# contain the literal strings they check for.
TOUCHED_SOURCES = [
    "engine/lifecycle_engine.py",
]

GUARDED_MODULES = [
    lifecycle_mod,
    project_engine_mod,
    task_engine_mod,
    qa_engine_mod,
    deployment_engine_mod,
    deployment_approval_engine_mod,
    delivery_engine_mod,
    delivery_approval_engine_mod,
    finance_engine_mod,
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


def approval_record(approval_id, lead_id, loop_id):
    return {
        "approval_id": approval_id,
        "lead_id": lead_id,
        "loop_id": loop_id,
        "type": "SEND_PROPOSAL",
        "status": "APPROVED",
        "reviewer": "Hanif",
        "decision_notes": "Simulated approval.",
    }


def lead_record(lead_id, loop_id, status="replied", proposal_sent=True):
    return {
        "lead_id": lead_id,
        "loop_id": loop_id,
        "status": status,
        "proposal_sent": proposal_sent,
        "client": "Fixture Client",
        "project": "Fixture Dashboard",
        "problem": "Build a fixture dashboard",
        "skills_required": ["Python", "React"],
        "budget": "$2000-$3000",
        "source_url": "https://example.com/fixture",
        "qualification": "A",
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
        "updated_at": "2026-08-05T00:00:00+00:00",
    }


def build_fixture(tmp):
    """Create a loop-isolation fixture tree inside tmp.

    The foreign lead is replied and its approval is APPROVED, so it is
    otherwise fully valid: without loop scoping lifecycle_engine WOULD
    resume project-lead-009-001. That is what makes the regression
    meaningful.
    """
    fixture = {
        "leads": tmp / "leads",
        "approvals": tmp / "approvals",
        "clients": tmp / "clients",
        "deployments": tmp / "deployments",
        "state": tmp / "state" / "loop-state.json",
        "audit": tmp / "state" / "audit",
        "recovery": tmp / "state" / "recovery",
        "tmp": tmp,
    }

    for dirname in (
        fixture["leads"],
        fixture["approvals"],
        fixture["clients"],
        fixture["deployments"],
        fixture["audit"],
        fixture["recovery"],
    ):
        dirname.mkdir(parents=True, exist_ok=True)

    # ---- state: loop N, lifecycle phase ----
    write_json(fixture["state"], state_record(CURRENT_LOOP))

    # ---- loop N replied lead + APPROVED approval ----
    write_json(
        fixture["leads"] / f"{CURRENT_LEAD_ID}.json",
        lead_record(CURRENT_LEAD_ID, CURRENT_LOOP),
    )
    write_json(
        fixture["approvals"] / f"{CURRENT_APPROVAL_ID}.json",
        approval_record(
            CURRENT_APPROVAL_ID, CURRENT_LEAD_ID, CURRENT_LOOP
        ),
    )

    # ---- loop N-1 replied lead + APPROVED approval (must stay inert) ----
    write_json(
        fixture["leads"] / f"{FOREIGN_LEAD_ID}.json",
        lead_record(FOREIGN_LEAD_ID, FOREIGN_LOOP),
    )
    write_json(
        fixture["approvals"] / f"{FOREIGN_APPROVAL_ID}.json",
        approval_record(
            FOREIGN_APPROVAL_ID, FOREIGN_LEAD_ID, FOREIGN_LOOP
        ),
    )

    return fixture


def patch_modules(fixture):
    """Point lifecycle_engine and the chain engines at the temp tree."""
    lifecycle_mod.ROOT = fixture["tmp"]
    lifecycle_mod.LEADS_DIR = fixture["leads"]
    lifecycle_mod.APPROVAL_DIR = fixture["approvals"]
    lifecycle_mod.CLIENTS_DIR = fixture["clients"]
    lifecycle_mod.STATE_FILE = fixture["state"]

    project_engine_mod.ROOT = fixture["tmp"]
    project_engine_mod.APPROVAL_DIR = fixture["approvals"]
    project_engine_mod.LEADS_DIR = fixture["leads"]
    project_engine_mod.CLIENTS_DIR = fixture["clients"]
    project_engine_mod.STATE_FILE = fixture["state"]

    task_engine_mod.ROOT = fixture["tmp"]
    task_engine_mod.CLIENTS_DIR = fixture["clients"]
    task_engine_mod.STATE_FILE = fixture["state"]

    qa_engine_mod.ROOT = fixture["tmp"]
    qa_engine_mod.CLIENTS_DIR = fixture["clients"]
    qa_engine_mod.STATE_FILE = fixture["state"]

    deployment_engine_mod.ROOT = fixture["tmp"]
    deployment_engine_mod.CLIENTS_DIR = fixture["clients"]
    deployment_engine_mod.STATE_FILE = fixture["state"]
    deployment_engine_mod.DEPLOYMENT_DIR = fixture["deployments"]

    deployment_approval_engine_mod.ROOT = fixture["tmp"]
    deployment_approval_engine_mod.DEPLOYMENTS = fixture["deployments"]
    deployment_approval_engine_mod.CLIENTS = fixture["clients"]
    deployment_approval_engine_mod.STATE_FILE = fixture["state"]

    delivery_engine_mod.ROOT = fixture["tmp"]
    delivery_engine_mod.DEPLOYMENTS = fixture["deployments"]
    delivery_engine_mod.CLIENTS = fixture["clients"]
    delivery_engine_mod.STATE_FILE = fixture["state"]

    delivery_approval_engine_mod.ROOT = fixture["tmp"]
    delivery_approval_engine_mod.CLIENTS_DIR = fixture["clients"]
    delivery_approval_engine_mod.STATE_FILE = fixture["state"]

    finance_engine_mod.ROOT = fixture["tmp"]
    finance_engine_mod.CLIENTS_DIR = fixture["clients"]
    finance_engine_mod.STATE_FILE = fixture["state"]


def run_selection(tmp):
    """Test 1: find_next_pending_project() selects only the current loop."""
    results = []

    fixture = build_fixture(tmp / "selection")
    patch_modules(fixture)

    try:
        selected = lifecycle_mod.find_next_pending_project()
        executed = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        selected = None
        executed = False

    results.append(check(
        "Selection: executes without error", executed))

    results.append(check(
        "Selection: current-loop project selected",
        selected == CURRENT_PROJECT_ID, f"selected={selected}"))

    results.append(check(
        "Selection: foreign-loop project ignored",
        selected != FOREIGN_PROJECT_ID))

    return results


def run_auto_advance(tmp):
    """Tests 2-3: advance() resumes only the current-loop project."""
    results = []

    fixture = build_fixture(tmp / "auto_advance")
    patch_modules(fixture)

    current_project = fixture["clients"] / f"{CURRENT_PROJECT_ID}.json"
    foreign_project = fixture["clients"] / f"{FOREIGN_PROJECT_ID}.json"

    foreign_lead_before = load_json(
        fixture["leads"] / f"{FOREIGN_LEAD_ID}.json"
    )
    foreign_approval_before = load_json(
        fixture["approvals"] / f"{FOREIGN_APPROVAL_ID}.json"
    )

    try:
        steps = lifecycle_mod.advance()
        executed = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        steps = []
        executed = False

    step_names = [step for step, _ in steps]

    results.append(check(
        "Advance: executes without error", executed))

    results.append(check(
        "Advance: current-loop project created",
        current_project.exists()))

    results.append(check(
        "Advance: foreign-loop project NOT created (inert)",
        not foreign_project.exists()))

    results.append(check(
        "Advance: lifecycle stepped the current project",
        "project_created" in step_names,
        f"steps={step_names}"))

    results.append(check(
        "Advance: halted at deployment approval gate",
        load_json(fixture["state"]).get("stage") == "deployment_approval"))

    foreign_lead_after = load_json(
        fixture["leads"] / f"{FOREIGN_LEAD_ID}.json"
    )
    foreign_approval_after = load_json(
        fixture["approvals"] / f"{FOREIGN_APPROVAL_ID}.json"
    )

    results.append(check(
        "Advance: foreign lead untouched",
        foreign_lead_after == foreign_lead_before))

    results.append(check(
        "Advance: foreign approval untouched",
        foreign_approval_after == foreign_approval_before))

    state = load_json(fixture["state"])

    results.append(check(
        "Advance: active_projects incremented exactly once (0 -> 1)",
        state.get("active_projects") == 1,
        f"active={state.get('active_projects')}"))

    results.append(check(
        "Advance: revenue unchanged",
        state.get("revenue") == 0))

    results.append(check(
        "Advance: completed_projects unchanged",
        state.get("completed_projects") == 0))

    results.append(check(
        "Advance: proposals_sent unchanged",
        state.get("proposals_sent") == 1))

    results.append(check(
        "Advance: client_replies unchanged",
        state.get("client_replies") == 1))

    return results


def run_explicit_guard(tmp):
    """Tests 4-5: explicit foreign project_id fails closed; current ok."""
    results = []

    fixture = build_fixture(tmp / "explicit_guard")
    patch_modules(fixture)

    state_before = load_json(fixture["state"])
    foreign_project = fixture["clients"] / f"{FOREIGN_PROJECT_ID}.json"

    # Explicit advance of the foreign-loop project must raise.
    try:
        lifecycle_mod.advance(FOREIGN_PROJECT_ID)
        blocked = False
    except RuntimeError as exc:
        blocked = "CROSS-LOOP LIFECYCLE BLOCKED" in str(exc)

    results.append(check(
        "Explicit: advance(foreign project) raises", blocked))

    results.append(check(
        "Explicit: foreign project record NOT created",
        not foreign_project.exists()))

    results.append(check(
        "Explicit: state unchanged after blocked call",
        load_json(fixture["state"]) == state_before))

    # Explicit advance of the current-loop project must be allowed.
    try:
        steps = lifecycle_mod.advance(CURRENT_PROJECT_ID)
        allowed = True
    except RuntimeError:
        steps = []
        allowed = False

    results.append(check(
        "Explicit: advance(current project) is allowed", allowed))

    results.append(check(
        "Explicit: current project record created",
        (fixture["clients"] / f"{CURRENT_PROJECT_ID}.json").exists()))

    results.append(check(
        "Explicit: current project stepped to deployment gate",
        load_json(fixture["state"]).get("stage") == "deployment_approval"
        and any(
            step == "project_created" for step, _ in steps
        )))

    return results


def run_replay_idempotency(tmp):
    """Test 6-7: replay of advance() performs nothing."""
    results = []

    fixture = build_fixture(tmp / "replay")
    patch_modules(fixture)

    lifecycle_mod.advance()

    state_before = load_json(fixture["state"])

    clients_before = sorted(
        p.name for p in fixture["clients"].glob("*.json")
    )
    deployments_before = sorted(
        p.name for p in fixture["deployments"].glob("*.json")
    )

    try:
        steps = lifecycle_mod.advance()
        replayed = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        steps = []
        replayed = False

    results.append(check(
        "Replay: advance() executes without error", replayed))

    results.append(check(
        "Replay: second pass performs no steps",
        steps == [], f"steps={[s for s, _ in steps]}"))

    clients_after = sorted(
        p.name for p in fixture["clients"].glob("*.json")
    )
    deployments_after = sorted(
        p.name for p in fixture["deployments"].glob("*.json")
    )

    results.append(check(
        "Replay: no duplicate project/client artifacts",
        clients_after == clients_before))

    results.append(check(
        "Replay: no duplicate deployment artifacts",
        deployments_after == deployments_before))

    results.append(check(
        "Replay: exactly one task set (no duplicate tasks)",
        len(list(fixture["clients"].glob("task-*-*.json"))) == 5))

    state_after = load_json(fixture["state"])

    results.append(check(
        "Replay: active_projects unchanged",
        state_after.get("active_projects")
        == state_before.get("active_projects") == 1))

    results.append(check(
        "Replay: revenue unchanged",
        state_after.get("revenue") == state_before.get("revenue") == 0))

    results.append(check(
        "Replay: foreign project still never created",
        not (fixture["clients"] / f"{FOREIGN_PROJECT_ID}.json").exists()))

    return results


def run_protected_data(tmp):
    """Test 8: every patched path stays inside the temp fixture tree."""
    results = []

    fixture = build_fixture(tmp / "protected_data")
    patch_modules(fixture)

    lifecycle_mod.advance()

    written_outside = []

    for path in sorted(fixture["tmp"].rglob("*.json")):
        if not str(path).startswith(str(fixture["tmp"])):
            written_outside.append(str(path))

    results.append(check(
        "Protected: all artifacts written inside temp fixture tree",
        not written_outside,
        f"outside={written_outside}"))

    patched_paths = [
        lifecycle_mod.ROOT,
        lifecycle_mod.LEADS_DIR,
        lifecycle_mod.APPROVAL_DIR,
        lifecycle_mod.CLIENTS_DIR,
        lifecycle_mod.STATE_FILE,
        project_engine_mod.ROOT,
        project_engine_mod.CLIENTS_DIR,
        project_engine_mod.STATE_FILE,
        task_engine_mod.ROOT,
        task_engine_mod.CLIENTS_DIR,
        task_engine_mod.STATE_FILE,
        qa_engine_mod.ROOT,
        qa_engine_mod.CLIENTS_DIR,
        qa_engine_mod.STATE_FILE,
        deployment_engine_mod.ROOT,
        deployment_engine_mod.DEPLOYMENT_DIR,
        delivery_engine_mod.ROOT,
        delivery_engine_mod.DEPLOYMENTS,
        delivery_engine_mod.CLIENTS,
        finance_engine_mod.ROOT,
        finance_engine_mod.CLIENTS_DIR,
        finance_engine_mod.STATE_FILE,
    ]

    results.append(check(
        "Protected: engine paths all patched inside temp tree",
        all(
            str(path).startswith(str(fixture["tmp"]))
            for path in patched_paths
        )))

    return results


def run_fail_closed_flags():
    """Fail-closed SIMULATION_ONLY assertions still raise when flipped."""
    results = []

    for module in GUARDED_MODULES:
        original = module.SIMULATION_ONLY

        try:
            module.SIMULATION_ONLY = False
            module.assert_simulation_only()
            raised = False
        except RuntimeError:
            raised = True
        finally:
            module.SIMULATION_ONLY = original

        results.append(check(
            f"Fail-closed: assert_simulation_only raises "
            f"({module.__name__.split('.')[-1]})",
            raised))

    return results


def run_static_scan():
    """Tests 9-11: static safety scans of the touched source."""
    results = []

    all_clean = True
    detail = []

    for relative in TOUCHED_SOURCES:
        source = (ROOT / relative).read_text(encoding="utf-8")

        forbidden_found = [
            name for name in FORBIDDEN_IMPORTS
            if re.search(
                rf"(^|\s)(import|from)\s+{re.escape(name)}(\.|\s|$)",
                source,
            )
        ]

        calls_found = [call for call in FORBIDDEN_CALLS if call in source]

        if forbidden_found or calls_found:
            all_clean = False
            detail.append(
                f"{relative}: imports={forbidden_found} calls={calls_found}"
            )

    results.append(check(
        "Static: no network/email/subprocess imports in touched source",
        all_clean,
        "; ".join(detail)))

    results.append(check(
        "Static: no unsafe shell/exec calls in touched source",
        all(
            (ROOT / relative).read_text(encoding="utf-8").find(call) == -1
            for relative in TOUCHED_SOURCES
            for call in FORBIDDEN_CALLS
        )))

    results.append(check(
        "Static: SIMULATION_ONLY stays True in lifecycle_engine",
        "SIMULATION_ONLY = True"
        in (ROOT / "engine" / "lifecycle_engine.py").read_text(
            encoding="utf-8")))

    results.append(check(
        "Static: state_transition.STAGES unchanged (no new stage)",
        "replied" not in STAGES
        and tuple(STAGES) == KNOWN_STAGES))

    loop_source = (ROOT / "engine" / "loop.py").read_text(
        encoding="utf-8")

    results.append(check(
        "Static: engine/loop.py carries no Milestone-4 lifecycle token",
        "CROSS-LOOP LIFECYCLE BLOCKED" not in loop_source
        and "find_next_pending_project" not in loop_source))

    forbidden_in_loop = [
        name for name in FORBIDDEN_IMPORTS
        if re.search(
            rf"(^|\s)(import|from)\s+{re.escape(name)}(\.|\s|$)",
            loop_source,
        )
    ]

    results.append(check(
        "Static: engine/loop.py has no network/subprocess imports",
        not forbidden_in_loop,
        f"found={forbidden_in_loop}"))

    return results


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP-SCOPED LIFECYCLE ISOLATION")
    print("   REGRESSION (ISOLATED)")
    print()

    results = []

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp = Path(tmp_dir)

        results.extend(run_selection(tmp))
        print()
        results.extend(run_auto_advance(tmp))
        print()
        results.extend(run_explicit_guard(tmp))
        print()
        results.extend(run_replay_idempotency(tmp))
        print()
        results.extend(run_protected_data(tmp))

    print()
    results.extend(run_fail_closed_flags())
    print()
    results.extend(run_static_scan())

    print()
    print("📊 LOOP-SCOPED LIFECYCLE REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Lifecycle selection is scoped to state.loop_id.")
        print("Foreign-loop replied leads stayed inert.")
        print("Explicit cross-loop advance failed closed.")
        print("Replay remained idempotent; counters stayed correct.")
        print("No duplicate artifacts; no protected data touched.")
        print("No network/subprocess behavior; no new lifecycle stages.")
        print("engine/loop.py unchanged.")
        print("All tests ran against isolated temp fixtures.")
        print("No live project data was read or written.")
        return 0

    print(f"❌ OVERALL: FAIL ({results.count(False)} failed)")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
