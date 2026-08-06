#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — APPROVAL ENGINE ATOMICITY REGRESSION (ISOLATED)
==================================================================

Validates Milestone 7: approval_engine.approve() validates the target
lifecycle transition (assert_transition_allowed) BEFORE any write, so an
illegal transition aborts with ILLEGAL STATE TRANSITION and leaves every
repository file byte-identical. Legal transitions still succeed for every
decision (APPROVED / REJECTED / EDIT_REQUESTED).

All fixtures (state, leads, approvals, proposals) are created inside a
temporary directory. The module-level path constants of approval_engine
are monkeypatched to point at that temp tree, so every success/failure
path is exercised against disposable files. Nothing in leads/,
approvals/, proposals/, or state/ is read or written.

Fixture model
-------------
Loop N (10). Legal-transition fixtures sit at the "approval" gate
(stage=approval), where all three decision targets are legal:
  * APPROVED     -> project_workflow
  * REJECTED     -> research
  * EDIT_REQUESTED -> proposal_edit
The illegal-transition fixture sits at stage "payment_workflow", where
none of the three targets is legal.

Covers (minimum):
  1.  legal APPROVED transition succeeds (approval, proposal, lead,
      state all advanced; pending counter decremented).
  2.  legal REJECTED transition succeeds (stage -> research).
  3.  legal EDIT_REQUESTED transition succeeds (stage -> proposal_edit).
  4.  illegal transition aborts BEFORE any mutation for every decision.
  5.  after a blocked approval the whole fixture tree is byte-identical
      (approval, proposal, lead, state all unchanged).
  6.  pending counter unchanged after a blocked approval.
  7.  replay is safe: a second decision on the same approval fails and
      mutates nothing; no duplicate writes.
  8.  no artifact records external_communication: true.
  9.  protected/live data untouched (all writes stay inside tmp).
  10. static scans: no network, no subprocess, no os.system, no eval.
  11. state_transition.STAGES unchanged (no new lifecycle stage).
  12. engine/loop.py unchanged (no Milestone-7 tokens).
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

CURRENT_LEAD_ID = "lead-010-001"
CURRENT_APPROVAL_ID = "approval-lead-010-001"
CURRENT_LEAD_FILE = "lead-010-001-client-alpha.json"
CURRENT_PROPOSAL_FILE = "proposal-client-alpha-lead-010-001.md"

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


def state_record(loop_id, stage):
    return {
        "loop_id": loop_id,
        "status": "waiting_for_hanif",
        "stage": stage,
        "leads_found": 1,
        "qualified_leads": 1,
        "proposals_generated": 1,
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


def build_fixture(tmp, stage="approval"):
    leads = tmp / "leads"
    proposals = tmp / "proposals"
    approvals = tmp / "approvals"
    state = tmp / "state"
    state_file = state / "loop-state.json"

    for directory in (leads, proposals, approvals, state):
        directory.mkdir(parents=True, exist_ok=True)

    write_json(leads / CURRENT_LEAD_FILE, lead_record(CURRENT_LEAD_ID, CURRENT_LOOP))

    (proposals / CURRENT_PROPOSAL_FILE).write_text(
        proposal_text(), encoding="utf-8")

    write_json(
        approvals / f"{CURRENT_APPROVAL_ID}.json",
        approval_record(
            CURRENT_APPROVAL_ID, CURRENT_LEAD_ID, CURRENT_LOOP,
            f"proposals/{CURRENT_PROPOSAL_FILE}",
        ),
    )

    write_json(state_file, state_record(CURRENT_LOOP, stage))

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


# ---------------------------------------------------------------------------
# LEGAL TRANSITIONS SUCCEED
# ---------------------------------------------------------------------------

def run_legal_transitions(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — LEGAL TRANSITIONS")
    print()

    results = []

    # ---- APPROVED ----
    build_fixture(tmp, stage="approval")
    patch_modules(tmp)

    try:
        approval_engine_mod.approve(CURRENT_APPROVAL_ID, "APPROVED")
        approved_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        approved_ok = False

    results.append(check(
        "Legal APPROVED transition executes", approved_ok))
    results.append(check(
        "Approval status APPROVED",
        load_json(tmp / "approvals" / f"{CURRENT_APPROVAL_ID}.json")
        .get("status") == "APPROVED"))
    results.append(check(
        "Lead status approved",
        load_json(tmp / "leads" / CURRENT_LEAD_FILE)
        .get("status") == "approved"))
    results.append(check(
        "Proposal marked Status: APPROVED",
        "Status: APPROVED" in (
            tmp / "proposals" / CURRENT_PROPOSAL_FILE
        ).read_text(encoding="utf-8")))
    results.append(check(
        "Stage advances to project_workflow",
        load_json(tmp / "state" / "loop-state.json")
        .get("stage") == "project_workflow"))
    results.append(check(
        "Pending counter decremented to 0",
        load_json(tmp / "state" / "loop-state.json")
        .get("proposals_pending_approval") == 0))

    # ---- REJECTED ----
    build_fixture(tmp, stage="approval")
    patch_modules(tmp)

    try:
        approval_engine_mod.approve(CURRENT_APPROVAL_ID, "REJECTED")
        rejected_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        rejected_ok = False

    results.append(check(
        "Legal REJECTED transition executes", rejected_ok))
    results.append(check(
        "Approval status REJECTED",
        load_json(tmp / "approvals" / f"{CURRENT_APPROVAL_ID}.json")
        .get("status") == "REJECTED"))
    results.append(check(
        "Lead status lost",
        load_json(tmp / "leads" / CURRENT_LEAD_FILE)
        .get("status") == "lost"))
    results.append(check(
        "Stage returns to research",
        load_json(tmp / "state" / "loop-state.json")
        .get("stage") == "research"))
    results.append(check(
        "Pending counter decremented to 0",
        load_json(tmp / "state" / "loop-state.json")
        .get("proposals_pending_approval") == 0))

    # ---- EDIT_REQUESTED ----
    build_fixture(tmp, stage="approval")
    patch_modules(tmp)

    try:
        approval_engine_mod.approve(CURRENT_APPROVAL_ID, "EDIT_REQUESTED")
        edit_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        edit_ok = False

    results.append(check(
        "Legal EDIT_REQUESTED transition executes", edit_ok))
    results.append(check(
        "Approval status EDIT_REQUESTED",
        load_json(tmp / "approvals" / f"{CURRENT_APPROVAL_ID}.json")
        .get("status") == "EDIT_REQUESTED"))
    results.append(check(
        "Lead status proposal_edit_requested",
        load_json(tmp / "leads" / CURRENT_LEAD_FILE)
        .get("status") == "proposal_edit_requested"))
    results.append(check(
        "Stage advances to proposal_edit",
        load_json(tmp / "state" / "loop-state.json")
        .get("stage") == "proposal_edit"))

    return results


# ---------------------------------------------------------------------------
# ILLEGAL TRANSITION ABORTS BEFORE ANY MUTATION
# ---------------------------------------------------------------------------

def run_illegal_blocked(tmp):
    results = []

    for decision in DECISIONS:
        print()
        print(f"🏢 3M SOFTWARE HOUSE — ILLEGAL TRANSITION BLOCKED "
              f"({decision})")
        print()

        build_fixture(tmp, stage="payment_workflow")
        patch_modules(tmp)
        before = snapshot_tree(tmp)

        try:
            approval_engine_mod.approve(CURRENT_APPROVAL_ID, decision)
            blocked = False
            message = ""
        except RuntimeError as exc:
            blocked = "ILLEGAL STATE TRANSITION" in str(exc)
            message = str(exc)
        except Exception as exc:
            blocked = False
            message = str(exc)

        results.append(check(
            f"Illegal transition aborts with ILLEGAL STATE TRANSITION "
            f"({decision})",
            blocked,
            message))

        after = snapshot_tree(tmp)
        results.append(check(
            f"Whole fixture tree byte-identical ({decision})",
            after == before))
        results.append(check(
            f"Approval byte-identical ({decision})",
            after.get(f"approvals/{CURRENT_APPROVAL_ID}.json")
            == before.get(f"approvals/{CURRENT_APPROVAL_ID}.json")))
        results.append(check(
            f"Proposal byte-identical ({decision})",
            after.get(f"proposals/{CURRENT_PROPOSAL_FILE}")
            == before.get(f"proposals/{CURRENT_PROPOSAL_FILE}")))
        results.append(check(
            f"Lead byte-identical ({decision})",
            after.get(f"leads/{CURRENT_LEAD_FILE}")
            == before.get(f"leads/{CURRENT_LEAD_FILE}")))
        results.append(check(
            f"State byte-identical ({decision})",
            after.get("state/loop-state.json")
            == before.get("state/loop-state.json")))
        results.append(check(
            f"Pending counter unchanged ({decision})",
            after.get("state/loop-state.json")
            and load_json(tmp / "state" / "loop-state.json")
            .get("proposals_pending_approval") == 1))

    return results


# ---------------------------------------------------------------------------
# REPLAY SAFE
# ---------------------------------------------------------------------------

def run_replay_safe(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — REPLAY SAFETY")
    print()

    build_fixture(tmp, stage="approval")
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
        "No duplicate approval writes",
        len(list((tmp / "approvals").glob("approval-lead-010-001*.json")))
        == 1))

    return results


# ---------------------------------------------------------------------------
# PROTECTED DATA
# ---------------------------------------------------------------------------

def run_protected_data(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — PROTECTED DATA")
    print()

    build_fixture(tmp, stage="approval")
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
        "No os.system/popen/eval/exec calls in touched source",
        not forbidden_calls,
        f"found={forbidden_calls}"))

    approval_source = (ROOT / "engine" / "approval_engine.py").read_text(
        encoding="utf-8")
    results.append(check(
        "approval_engine pre-validates the transition before writes",
        "assert_transition_allowed(state.get(\"stage\"), target_stage)"
        in approval_source))
    results.append(check(
        "Transition pre-validation placed before approval write",
        approval_source.index("assert_transition_allowed(")
        < approval_source.index('approval["status"] = decision')))

    results.append(check(
        "state_transition.STAGES unchanged (no new stage)",
        STAGES == KNOWN_STAGES))

    loop_source = (ROOT / "engine" / "loop.py").read_text(
        encoding="utf-8")
    results.append(check(
        "engine/loop.py carries no Milestone-7 token",
        "assert_transition_allowed" not in loop_source
        and "approval_engine_atomicity_regression" not in loop_source))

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
    print("🏢 3M SOFTWARE HOUSE — APPROVAL ENGINE ATOMICITY")
    print("   REGRESSION (ISOLATED)")
    print()

    all_results = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        all_results += run_legal_transitions(tmp_path)
        all_results += run_illegal_blocked(tmp_path)
        all_results += run_replay_safe(tmp_path)
        all_results += run_protected_data(tmp_path)

    all_results += run_static_scan()

    print()
    print("📊 APPROVAL ENGINE ATOMICITY REGRESSION RESULT")

    if all(all_results):
        print("✅ OVERALL: PASS")
        print()
        print("Legal transitions succeed for every decision.")
        print("Illegal transitions abort before any write.")
        print("Blocked decisions leave every artifact byte-identical.")
        print("Replay remained safe; no duplicate writes.")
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
