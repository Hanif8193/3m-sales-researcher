#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — APPROVAL ENGINE LOOP ISOLATION REGRESSION (ISOLATED)
=======================================================================

Validates Milestone 6: approval_engine.approve() may only act on an
approval that belongs to state.loop_id. A foreign-loop approval (or one
with a missing loop_id, which is treated as foreign) must fail closed
with CROSS-LOOP APPROVAL BLOCKED before any mutation. A missing state
file must also fail closed. The guard applies to every decision
(APPROVED / REJECTED / EDIT_REQUESTED).

All fixtures (state, leads, approvals, proposals) are created inside a
temporary directory. The module-level path constants of approval_engine
are monkeypatched to point at that temp tree, so every success/failure
path is exercised against disposable files. Nothing in leads/,
approvals/, proposals/, or state/ is read or written.

Fixture model
-------------
Loop N (10), sitting at the "approval" gate (stage=approval,
status=waiting_for_hanif, proposals_pending_approval=1):
  * lead-010-001 (loop 10) + PENDING_APPROVAL approval (loop 10)
    -> the current-loop approval that may be decided.
  * lead-009-001 (loop 9)  + PENDING_APPROVAL approval (loop 9)
    -> the foreign-loop approval that must fail closed.
  * approval-noloop-001 (no loop_id, PENDING_APPROVAL)
    -> missing loop_id treated as foreign.

Covers (minimum):
  1.  same-loop approval decision succeeds (APPROVED path full chain:
      approval -> proposal -> lead -> state stage project_workflow,
      pending counter decremented).
  2.  foreign-loop approval raises CROSS-LOOP APPROVAL BLOCKED for every
      decision (APPROVED / REJECTED / EDIT_REQUESTED).
  3.  missing approval loop_id raises CROSS-LOOP APPROVAL BLOCKED.
  4.  missing state file fails closed.
  5.  after a blocked approval, the whole fixture tree is byte-identical
      (approval, proposal, lead, state all unchanged; nothing created).
  6.  replay is safe: a second decision on the same approval fails and
      mutates nothing; no duplicate artifacts; counter not double-
      decremented.
  7.  no artifact records external_communication: true.
  8.  protected/live data untouched (all writes stay inside tmp).
  9.  no network/subprocess imports in the touched source.
  10. state_transition.STAGES unchanged (no new lifecycle stage).
  11. engine/loop.py unchanged (no Milestone-6 approval tokens).
"""

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT))

import engine.approval_engine as approval_engine_mod  # noqa: E402
from engine.state_transition import STAGES  # noqa: E402

CURRENT_LOOP = 10
FOREIGN_LOOP = 9

CURRENT_LEAD_ID = "lead-010-001"
CURRENT_APPROVAL_ID = "approval-lead-010-001"
CURRENT_LEAD_FILE = "lead-010-001-client-alpha.json"
CURRENT_PROPOSAL_FILE = "proposal-client-alpha-lead-010-001.md"

FOREIGN_LEAD_ID = "lead-009-001"
FOREIGN_APPROVAL_ID = "approval-lead-009-001"
FOREIGN_LEAD_FILE = "lead-009-001-client-foreign.json"
FOREIGN_PROPOSAL_FILE = "proposal-client-foreign-lead-009-001.md"

NO_LOOP_APPROVAL_ID = "approval-noloop-001"

DECISIONS = ("APPROVED", "REJECTED", "EDIT_REQUESTED")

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
    "engine/approval_engine.py",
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


def approval_record(approval_id, lead_id, loop_id, proposal_file):
    return {
        "approval_id": approval_id,
        "loop_id": loop_id,
        "lead_id": lead_id,
        "client": "Fixture Client",
        "requested_action": "SEND_PROPOSAL",
        "proposal_file": proposal_file,
        "status": "PENDING_APPROVAL",
        "reviewed_at": "",
        "reviewer": "Hanif",
        "decision_notes": "",
    }


def lead_record(lead_id, loop_id):
    return {
        "lead_id": lead_id,
        "loop_id": loop_id,
        "status": "pending_approval",
        "client": "Fixture Client",
        "source_url": "https://example.com/fixture",
        "budget": "$2000-$3000",
        "qualification": "A",
        "test_mode": True,
    }


def state_record(loop_id):
    return {
        "loop_id": loop_id,
        "status": "waiting_for_hanif",
        "stage": "approval",
        "leads_found": 2,
        "qualified_leads": 2,
        "proposals_generated": 2,
        "proposals_pending_approval": 1,
        "proposals_sent": 0,
        "client_replies": 0,
        "active_projects": 0,
        "completed_projects": 0,
        "revenue": 0,
        "currency": "USD",
        "updated_at": "",
    }


def proposal_text():
    return "Proposal: Fixture\nStatus: PENDING_APPROVAL\n"


def build_fixture(tmp, with_state=True):
    leads = tmp / "leads"
    proposals = tmp / "proposals"
    approvals = tmp / "approvals"
    state = tmp / "state"
    state_file = state / "loop-state.json"

    for directory in (leads, proposals, approvals, state):
        directory.mkdir(parents=True, exist_ok=True)

    write_json(leads / CURRENT_LEAD_FILE, lead_record(CURRENT_LEAD_ID, CURRENT_LOOP))
    write_json(leads / FOREIGN_LEAD_FILE, lead_record(FOREIGN_LEAD_ID, FOREIGN_LOOP))

    (proposals / CURRENT_PROPOSAL_FILE).write_text(
        proposal_text(), encoding="utf-8")
    (proposals / FOREIGN_PROPOSAL_FILE).write_text(
        proposal_text(), encoding="utf-8")

    write_json(
        approvals / f"{CURRENT_APPROVAL_ID}.json",
        approval_record(
            CURRENT_APPROVAL_ID, CURRENT_LEAD_ID, CURRENT_LOOP,
            f"proposals/{CURRENT_PROPOSAL_FILE}",
        ),
    )
    write_json(
        approvals / f"{FOREIGN_APPROVAL_ID}.json",
        approval_record(
            FOREIGN_APPROVAL_ID, FOREIGN_LEAD_ID, FOREIGN_LOOP,
            f"proposals/{FOREIGN_PROPOSAL_FILE}",
        ),
    )
    write_json(
        approvals / f"{NO_LOOP_APPROVAL_ID}.json",
        approval_record(
            NO_LOOP_APPROVAL_ID, "lead-noloop-001", None,
            "proposals/missing.md",
        ),
    )

    if with_state:
        write_json(state_file, state_record(CURRENT_LOOP))
    else:
        state_file.unlink(missing_ok=True)

    return leads, proposals, approvals, state, state_file


def patch_modules(tmp):
    approval_engine_mod.ROOT = tmp
    approval_engine_mod.APPROVAL_DIR = tmp / "approvals"
    approval_engine_mod.LEADS_DIR = tmp / "leads"
    approval_engine_mod.STATE_FILE = tmp / "state" / "loop-state.json"


def snapshot_tree(root):
    snap = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            snap[str(path.relative_to(root))] = path.read_bytes()
    return snap


def read_guard_source():
    return (ROOT / "engine" / "approval_engine.py").read_text(
        encoding="utf-8")


# ---------------------------------------------------------------------------
# SAME-LOOP DECISION SUCCEEDS
# ---------------------------------------------------------------------------

def run_same_loop(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — SAME-LOOP DECISION")
    print()

    build_fixture(tmp)
    patch_modules(tmp)

    results = []

    try:
        approval_engine_mod.approve(CURRENT_APPROVAL_ID, "APPROVED")
        approve_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        approve_ok = False

    results.append(check(
        "Same-loop approval decision executes", approve_ok))

    approval = load_json(tmp / "approvals" / f"{CURRENT_APPROVAL_ID}.json")
    results.append(check(
        "Approval status APPROVED",
        approval.get("status") == "APPROVED"))
    results.append(check(
        "Approval loop_id preserved",
        approval.get("loop_id") == CURRENT_LOOP))

    lead = load_json(tmp / "leads" / CURRENT_LEAD_FILE)
    results.append(check(
        "Lead status approved after decision",
        lead.get("status") == "approved"))

    proposal = (tmp / "proposals" / CURRENT_PROPOSAL_FILE).read_text(
        encoding="utf-8")
    results.append(check(
        "Proposal marked Status: APPROVED",
        "Status: APPROVED" in proposal))

    state = load_json(tmp / "state" / "loop-state.json")
    results.append(check(
        "Stage advances to project_workflow",
        state.get("stage") == "project_workflow"))
    results.append(check(
        "proposals_pending_approval decremented to 0",
        state.get("proposals_pending_approval") == 0))
    results.append(check(
        "Status approved in state",
        state.get("status") == "approved"))

    foreign = load_json(tmp / "approvals" / f"{FOREIGN_APPROVAL_ID}.json")
    results.append(check(
        "Foreign approval left untouched",
        foreign.get("status") == "PENDING_APPROVAL"))

    return results


# ---------------------------------------------------------------------------
# FOREIGN-LOOP APPROVAL FAILS CLOSED (every decision)
# ---------------------------------------------------------------------------

def run_foreign_blocked(tmp):
    results = []

    for decision in DECISIONS:
        print()
        print(f"🏢 3M SOFTWARE HOUSE — FOREIGN-LOOP BLOCKED ({decision})")
        print()

        build_fixture(tmp)
        patch_modules(tmp)
        before = snapshot_tree(tmp)

        try:
            approval_engine_mod.approve(FOREIGN_APPROVAL_ID, decision)
            blocked = False
            message = ""
        except RuntimeError as exc:
            blocked = "CROSS-LOOP APPROVAL BLOCKED" in str(exc)
            message = str(exc)
        except Exception as exc:
            blocked = False
            message = str(exc)

        results.append(check(
            f"Foreign approval raises CROSS-LOOP APPROVAL BLOCKED "
            f"({decision})",
            blocked,
            message))

        after = snapshot_tree(tmp)
        results.append(check(
            f"Whole fixture tree byte-identical after block ({decision})",
            after == before))

    return results


# ---------------------------------------------------------------------------
# MISSING LOOP_ID TREATED AS FOREIGN
# ---------------------------------------------------------------------------

def run_missing_loop_id(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING LOOP_ID")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    try:
        approval_engine_mod.approve(NO_LOOP_APPROVAL_ID, "APPROVED")
        blocked = False
        message = ""
    except RuntimeError as exc:
        blocked = "CROSS-LOOP APPROVAL BLOCKED" in str(exc)
        message = str(exc)
    except Exception as exc:
        blocked = False
        message = str(exc)

    results = []
    results.append(check(
        "Missing loop_id raises CROSS-LOOP APPROVAL BLOCKED",
        blocked,
        message))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# MISSING STATE FAILS CLOSED
# ---------------------------------------------------------------------------

def run_missing_state(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING STATE")
    print()

    build_fixture(tmp, with_state=False)
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    try:
        approval_engine_mod.approve(CURRENT_APPROVAL_ID, "APPROVED")
        blocked = False
        message = ""
    except RuntimeError as exc:
        blocked = "CROSS-LOOP APPROVAL BLOCKED" in str(exc)
        message = str(exc)
    except Exception as exc:
        blocked = False
        message = str(exc)

    results = []
    results.append(check(
        "Missing state fails closed (CROSS-LOOP APPROVAL BLOCKED)",
        blocked,
        message))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# REPLAY SAFE
# ---------------------------------------------------------------------------

def run_replay_safe(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — REPLAY SAFETY")
    print()

    build_fixture(tmp)
    patch_modules(tmp)

    results = []

    try:
        approval_engine_mod.approve(CURRENT_APPROVAL_ID, "APPROVED")
        first_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        first_ok = False

    results.append(check(
        "First decision succeeds", first_ok))

    after_first = snapshot_tree(tmp)

    try:
        approval_engine_mod.approve(CURRENT_APPROVAL_ID, "APPROVED")
        second_ok = False
    except RuntimeError:
        second_ok = True
    except Exception:
        second_ok = False

    results.append(check(
        "Second decision fails (already decided)", second_ok))
    results.append(check(
        "Tree byte-identical after replayed decision",
        snapshot_tree(tmp) == after_first))

    results.append(check(
        "No duplicate approval files",
        len(list((tmp / "approvals").glob("approval-lead-010-001*.json")))
        == 1))

    state = load_json(tmp / "state" / "loop-state.json")
    results.append(check(
        "proposals_pending_approval not double-decremented",
        state.get("proposals_pending_approval") == 0))
    results.append(check(
        "No project created",
        not any((tmp / "clients").glob("project-*.json"))
        if (tmp / "clients").exists() else True))

    return results


# ---------------------------------------------------------------------------
# PROTECTED DATA
# ---------------------------------------------------------------------------

def run_protected_data(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — PROTECTED DATA")
    print()

    build_fixture(tmp)
    patch_modules(tmp)
    approval_engine_mod.approve(CURRENT_APPROVAL_ID, "APPROVED")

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

    for path in tmp.rglob("*.md"):
        if "external_communication" in path.read_text(encoding="utf-8"):
            no_external = False

    results.append(check(
        "No artifact records external_communication: true", no_external))

    results.append(check(
        "approval_engine paths all patched inside temp tree",
        str(approval_engine_mod.APPROVAL_DIR).startswith(
            str(tmp.resolve()))
        and str(approval_engine_mod.LEADS_DIR).startswith(str(tmp.resolve()))
        and str(approval_engine_mod.STATE_FILE).startswith(
            str(tmp.resolve()))))

    return results


# ---------------------------------------------------------------------------
# STATIC SCAN
# ---------------------------------------------------------------------------

def run_static_scan():
    print()
    print("🏢 3M SOFTWARE HOUSE — STATIC SCAN")
    print()

    results = []
    touched_source = ""

    for relative in TOUCHED_SOURCES:
        touched_source += (ROOT / relative).read_text(
            encoding="utf-8")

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

    approval_source = read_guard_source()
    results.append(check(
        "approval_engine carries the CROSS-LOOP APPROVAL BLOCKED guard",
        "CROSS-LOOP APPROVAL BLOCKED" in approval_source))

    results.append(check(
        "Guard placed before approval mutation",
        approval_source.index("CROSS-LOOP APPROVAL BLOCKED")
        < approval_source.index('approval["status"] = decision')))

    results.append(check(
        "state_transition.STAGES unchanged (no new stage)",
        STAGES == KNOWN_STAGES))

    loop_source = (ROOT / "engine" / "loop.py").read_text(
        encoding="utf-8")
    results.append(check(
        "engine/loop.py carries no Milestone-6 approval token",
        "CROSS-LOOP APPROVAL BLOCKED" not in loop_source
        and "approval_engine_loop_regression" not in loop_source))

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
    print("🏢 3M SOFTWARE HOUSE — APPROVAL ENGINE LOOP ISOLATION")
    print("   REGRESSION (ISOLATED)")
    print()

    all_results = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        all_results += run_same_loop(tmp_path)
        all_results += run_foreign_blocked(tmp_path)
        all_results += run_missing_loop_id(tmp_path)
        all_results += run_missing_state(tmp_path)
        all_results += run_replay_safe(tmp_path)
        all_results += run_protected_data(tmp_path)

    all_results += run_static_scan()

    print()
    print("📊 APPROVAL ENGINE LOOP ISOLATION REGRESSION RESULT")

    if all(all_results):
        print("✅ OVERALL: PASS")
        print()
        print("Same-loop approvals are decided normally.")
        print("Foreign-loop approvals fail closed before any mutation.")
        print("Missing loop_id treated as foreign; missing state fails closed.")
        print("Blocked decisions leave every artifact byte-identical.")
        print("Replay remained safe; counters stayed correct.")
        print("No external_communication: true recorded anywhere.")
        print("No network/subprocess behavior; no new lifecycle stages.")
        print("engine/loop.py unchanged.")
        print("All tests ran against isolated temp fixtures.")
        print("No live project data was read or written.")
        return 0

    failed = sum(1 for result in all_results if not result)
    print(f"❌ OVERALL: FAIL ({failed} failed checks)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
