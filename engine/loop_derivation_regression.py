#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — LOOP DERIVATION REGRESSION (ISOLATED)
=========================================================

Validates the fail-closed counter-derivation milestone in
engine/loop.py WITHOUT touching any live project data.

Milestone invariant (central chain):
    client_replies <= proposals_sent <= proposals_generated

plus the replied-implies-sent prerequisite:

    lead.status == "replied"  ==>  lead.proposal_sent is True

The loop controller derives these counters from leads/index.json and
writes them into state/loop-state.json. This regression proves that:

  1. well-formed leads derive correct counters and write state
  2. a replied lead without proposal_sent fails closed (RuntimeError,
     nothing written)
  3. a replied lead with proposal_sent == False fails closed
  4. client_replies > proposals_sent fails closed (chain check,
     exercised directly against the validation gate)
  5. proposals_sent > proposals_generated fails closed through the
     real main() derivation path, nothing written
  6. static safety: no new lifecycle stage, no external-communication
     behavior, validation runs before any state write

Strategy
--------
All fixtures (state file, leads index, reports dir) are created inside
a temporary directory. engine.loop module constants (ROOT, STATE_FILE,
LEADS_INDEX, REPORT_DIR) are monkeypatched to point at that temp tree,
so every success/failure path is exercised against disposable files.
Nothing in leads/, approvals/, state/, proposals/, reports/, clients/,
or deployments/ is read or written.
"""

import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT))

import engine.loop as loop_engine  # noqa: E402
from engine.state_transition import STAGES  # noqa: E402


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


def check(name, condition, details=""):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<52} {status}")
    if details and not condition:
        print(f"   └─ {details}")
    return condition


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def base_state():
    """Minimal valid loop-8-shaped state used by the loop controller."""
    return {
        "loop_id": 8,
        "status": "ready",
        "stage": "research",
        "leads_found": 3,
        "qualified_leads": 2,
        "proposals_generated": 2,
        "proposals_pending_approval": 0,
        "proposals_sent": 2,
        "client_replies": 1,
        "active_projects": 0,
        "completed_projects": 0,
        "revenue": 0,
        "currency": "USD",
    }


def build_fixture(tmp, leads, state=None):
    """Create a disposable fixture tree inside tmp.

    Returns dict of paths.
    """
    fixture = {
        "state": tmp / "state" / "loop-state.json",
        "leads_index": tmp / "leads" / "index.json",
        "reports": tmp / "reports",
    }

    # loop.py writes the loop report into REPORT_DIR without creating it,
    # so the fixture must pre-create it (the live project has reports/).
    fixture["reports"].mkdir(parents=True, exist_ok=True)

    write_json(fixture["state"], state if state is not None else base_state())
    write_json(fixture["leads_index"], {"leads": leads})

    return fixture


def patch_engine(fixture):
    """Point engine.loop module constants at the temp fixture tree."""
    loop_engine.ROOT = fixture["state"].parent.parent
    loop_engine.STATE_FILE = fixture["state"]
    loop_engine.LEADS_INDEX = fixture["leads_index"]
    loop_engine.REPORT_DIR = fixture["reports"]


def snapshot(fixture):
    """Capture current bytes of every file the controller may write."""
    snap = {}

    for path in (
        fixture["state"],
        fixture["leads_index"],
        fixture["reports"] / "loop-008.md",
    ):
        if path.exists():
            snap[str(path)] = path.read_bytes()

    return snap


def assert_unchanged(fixture, before):
    """Every write target must be byte-identical to the pre-run snapshot."""
    for path, original in before.items():
        current = Path(path).read_bytes()
        if current != original:
            return False

    # No report may appear if it did not exist before.
    report = fixture["reports"] / "loop-008.md"
    if report.exists() and str(report) not in before:
        return False

    return True


def run_well_formed_success(tmp):
    """Test 1: valid leads derive correct counters and write state."""
    leads = [
        {
            "lead_id": "lead-test-a",
            "status": "proposal_ready",
        },
        {
            "lead_id": "lead-test-b",
            "status": "proposal_ready",
        },
        {
            "lead_id": "lead-test-c",
            "status": "sent",
            "proposal_sent": True,
        },
        {
            "lead_id": "lead-test-d",
            "status": "replied",
            "proposal_sent": True,
        },
    ]

    fixture = build_fixture(tmp / "well_formed", leads)
    patch_engine(fixture)

    results = []

    try:
        loop_engine.main()
        succeeded = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        succeeded = False

    results.append(check(
        "Well-formed: main() executes", succeeded
    ))

    state = json.loads(fixture["state"].read_text())

    results.append(check(
        "Well-formed: proposals_sent counted from proposal_sent",
        state.get("proposals_sent") == 2,
    ))

    results.append(check(
        "Well-formed: client_replies counted from status replied",
        state.get("client_replies") == 1,
    ))

    results.append(check(
        "Well-formed: proposals_generated counted from proposal_ready",
        state.get("proposals_generated") == 2,
    ))

    results.append(check(
        "Well-formed: invariant chain holds",
        state.get("client_replies", 0) <= state.get("proposals_sent", 0)
        <= state.get("proposals_generated", 0),
    ))

    results.append(check(
        "Well-formed: state file written",
        fixture["state"].exists()
        and bool(state.get("updated_at")),
    ))

    results.append(check(
        "Well-formed: leads index written",
        json.loads(fixture["leads_index"].read_text()).get(
            "total_leads"
        ) == 4,
    ))

    results.append(check(
        "Well-formed: loop report written",
        (fixture["reports"] / "loop-008.md").exists(),
    ))

    return results


def run_replied_without_sent(tmp):
    """Test 2: replied lead missing proposal_sent -> fail closed."""
    leads = [
        {
            "lead_id": "lead-test-x",
            "status": "replied",
        },
    ]

    fixture = build_fixture(tmp / "replied_missing_flag", leads)
    patch_engine(fixture)
    before = snapshot(fixture)

    results = []

    try:
        loop_engine.main()
        blocked = False
    except RuntimeError as exc:
        blocked = "REPLY DERIVATION BLOCKED" in str(exc)

    results.append(check(
        "Replied without proposal_sent: RuntimeError raised",
        blocked,
    ))

    results.append(check(
        "Replied without proposal_sent: state not written",
        assert_unchanged(fixture, before),
    ))

    return results


def run_replied_false_sent(tmp):
    """Test 3: replied lead with proposal_sent == False -> fail closed."""
    leads = [
        {
            "lead_id": "lead-test-x",
            "status": "replied",
            "proposal_sent": False,
        },
    ]

    fixture = build_fixture(tmp / "replied_false_flag", leads)
    patch_engine(fixture)
    before = snapshot(fixture)

    results = []

    try:
        loop_engine.main()
        blocked = False
    except RuntimeError as exc:
        blocked = "REPLY DERIVATION BLOCKED" in str(exc)

    results.append(check(
        "Replied with proposal_sent False: RuntimeError raised",
        blocked,
    ))

    results.append(check(
        "Replied with proposal_sent False: state not written",
        assert_unchanged(fixture, before),
    ))

    return results


def run_replies_exceed_sent(tmp):
    """
    Test 4: client_replies > proposals_sent -> fail closed.

    Through the real derivation path this can never be produced, because
    the replied-implies-sent prerequisite already forces every replied
    lead into the sent count. The chain check is therefore exercised
    directly against the validation gate with explicit inconsistent
    counters; the gate rejects the state and performs no writes.
    """
    fixture = build_fixture(tmp / "chain_replies_exceed", [])
    patch_engine(fixture)
    before = snapshot(fixture)

    results = []

    try:
        loop_engine.validate_derived_reply_counters(
            leads=[],
            proposals_sent=0,
            client_replies=1,
            proposals_generated=1,
        )
        blocked = False
    except RuntimeError as exc:
        blocked = "client_replies" in str(exc)

    results.append(check(
        "client_replies > proposals_sent: RuntimeError raised",
        blocked,
    ))

    results.append(check(
        "client_replies > proposals_sent: no derived-state write",
        assert_unchanged(fixture, before),
    ))

    return results


def run_sent_exceed_generated(tmp):
    """
    Test 5: proposals_sent > proposals_generated -> fail closed.

    A sent lead whose lead no longer carries status "proposal_ready"
    derives generated=0, sent=1. main() must refuse to write.
    """
    leads = [
        {
            "lead_id": "lead-test-x",
            "status": "sent",
            "proposal_sent": True,
        },
    ]

    fixture = build_fixture(tmp / "chain_sent_exceed", leads)
    patch_engine(fixture)
    before = snapshot(fixture)

    results = []

    try:
        loop_engine.main()
        blocked = False
    except RuntimeError as exc:
        blocked = "proposals_sent" in str(exc)

    results.append(check(
        "proposals_sent > proposals_generated: RuntimeError raised",
        blocked,
    ))

    results.append(check(
        "proposals_sent > proposals_generated: state not written",
        assert_unchanged(fixture, before),
    ))

    return results


def run_static_scan():
    """Test 6: static safety scans of the modified loop.py source."""
    source = (ROOT / "engine" / "loop.py").read_text(encoding="utf-8")

    results = []

    results.append(check(
        "Fail-closed validation gate present",
        "validate_derived_reply_counters" in source,
    ))

    results.append(check(
        "Validation gate precedes state write",
        source.index("validate_derived_reply_counters(")
        < source.index("save_json(STATE_FILE, state)"),
    ))

    forbidden_found = [
        name for name in FORBIDDEN_IMPORTS
        if re.search(rf"(^|\s)(import|from)\s+{re.escape(name)}(\.|\s|$)",
                     source)
    ]

    results.append(check(
        "No network/email/subprocess imports in source",
        not forbidden_found,
        f"found: {forbidden_found}",
    ))

    call_found = [c for c in FORBIDDEN_CALLS if c in source]
    results.append(check(
        "No unsafe shell/exec calls in source",
        not call_found,
        f"found: {call_found}",
    ))

    results.append(check(
        "No real-execution send event string emitted",
        '"SEND_PROPOSAL_EXECUTED"' not in source,
    ))

    results.append(check(
        "No real-execution reply event string emitted",
        '"CLIENT_REPLY_EXECUTED"' not in source
        and '"CLIENT_REPLY"' not in source,
    ))

    results.append(check(
        "state_transition.STAGES unchanged (no new lifecycle stage)",
        "replied" not in STAGES
        and tuple(STAGES) == KNOWN_STAGES,
    ))

    return results


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — LOOP DERIVATION REGRESSION (ISOLATED)")
    print()

    results = []

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp = Path(tmp_dir)

        results.extend(run_well_formed_success(tmp))
        print()
        results.extend(run_replied_without_sent(tmp))
        print()
        results.extend(run_replied_false_sent(tmp))
        print()
        results.extend(run_replies_exceed_sent(tmp))
        print()
        results.extend(run_sent_exceed_generated(tmp))
        print()
        results.extend(run_static_scan())

    print()
    print("📊 LOOP DERIVATION REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Well-formed derivations are unchanged.")
        print("Every fail-closed path blocks before any write.")
        print("The central invariant chain is preserved.")
        print("loop.py remains simulation-safe with no new lifecycle stage.")
        print("All tests ran against isolated temp fixtures.")
        print("No live project data was read or written.")
        return 0

    print(f"❌ OVERALL: FAIL ({results.count(False)} failed)")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
