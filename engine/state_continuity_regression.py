#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — STATE CONTINUITY REGRESSION (ISOLATED)
==========================================================

Validates the Model C cumulative-state milestone in engine code WITHOUT
touching any live project data.

Model C semantics
-----------------
state/loop-state.json mixes two scopes:

  * current-loop workflow fields  (leads_found, qualified_leads,
    proposals_generated, proposals_pending_approval, proposals_sent,
    client_replies)  -> reset at the canonical loop boundary
  * cumulative counters (revenue, completed_projects, active_projects)
    -> accumulate across loops and are NEVER reset by the boundary

Artifact-derived invariants (I1-I3), used identically by the five
corrected validators and checked here:

    revenue            = sum of amount_received over project records
                         with status == "COMPLETED_SIMULATION"
    completed_projects = count of those records
    active_projects    = count of project records with status !=
                         "COMPLETED_SIMULATION" (in-flight)

This regression proves:

  1. finance completion accumulates cumulative revenue/completed counts
  2. starting a new loop preserves cumulative counters
  3. per-loop counters reset correctly at the canonical boundary
  4. project_engine increments active_projects instead of overwriting
  5. I1-I3 artifact-derived invariants hold
  6. recovery original_state remains byte-identical
  7. all five corrected validator conditions pass against fixtures
  8. no network/subprocess/external communication in touched sources
  9. no new lifecycle stages

Strategy
--------
All fixtures (state, clients, audit, recovery) are created inside a
temporary directory. Module path constants (STATE_FILE, CLIENTS,
AUDIT_DIR, RECOVERY_DIR, ...) are monkeypatched to point at that temp
tree. Nothing in leads/, approvals/, state/, proposals/, reports/,
clients/, or deployments/ is read or written.
"""

import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT))

import engine.artifact_integrity as artifact_integrity_mod  # noqa: E402
import engine.authorization_boundary as authorization_boundary_mod  # noqa: E402
import engine.execution_duplicate_attempt as execution_duplicate_attempt_mod  # noqa: E402
import engine.execution_idempotency_guard as execution_idempotency_guard_mod  # noqa: E402
import engine.finance_engine as finance_engine_mod  # noqa: E402
import engine.project_engine as project_engine_mod  # noqa: E402
import engine.state_transition as state_transition  # noqa: E402
import engine.workflow_health as workflow_health_mod  # noqa: E402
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

# Touched by this milestone (excluding master_orchestrator, which
# legitimately uses subprocess to run other engines and was not changed).
TOUCHED_SOURCES = [
    "engine/state_transition.py",
    "engine/test_loop.py",
    "engine/project_engine.py",
    "engine/finance_engine.py",
    "engine/artifact_integrity.py",
    "engine/authorization_boundary.py",
    "engine/execution_duplicate_attempt.py",
    "engine/execution_idempotency_guard.py",
    "engine/workflow_health.py",
]

# NOTE: state_continuity_regression.py itself is intentionally excluded
# from the static scan: its FORBIDDEN_CALLS list legitimately contains
# the literal strings it is checking for (os.system, eval(, ...), which
# would otherwise be self-flagged.


def check(name, condition, details=""):
    status = "PASS" if condition else "FAIL"
    print(f"{name:<56} {status}")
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


# ---------------------------------------------------------------------------
# FIXTURE RECORDS
# ---------------------------------------------------------------------------

def project_record(project_id, status, payment_status, amount):
    return {
        "project_id": project_id,
        "client_id": f"client-{project_id}",
        "lead_id": f"lead-{project_id}",
        "project_name": "AI Customer Support Dashboard",
        "status": status,
        "payment_status": payment_status,
        "amount_received": amount,
        "currency": "USD",
    }


def transaction_record(project_id):
    return {
        "transaction_id": f"transaction-{project_id}",
        "project_id": project_id,
        "client_id": f"client-{project_id}",
        "invoice_id": f"invoice-{project_id}",
        "type": "payment",
        "status": "SIMULATED_RECEIVED",
        "amount": 2000,
        "currency": "USD",
        "payment_method": "simulation",
    }


def invoice_record(project_id, status="PAID_SIMULATION"):
    return {
        "invoice_id": f"invoice-{project_id}",
        "project_id": project_id,
        "client_id": f"client-{project_id}",
        "status": status,
        "amount": 2000,
        "currency": "USD",
    }


def audit_record(project_id):
    return {
        "audit_id": f"audit-{project_id}",
        "project_id": project_id,
        "mode": "SIMULATION",
        "events": [
            {
                "event": "PAYMENT_SIMULATED",
                "stage": "payment_workflow",
                "source": "finance_engine",
                "mode": "SIMULATION",
            },
            {
                "event": "PROJECT_COMPLETED",
                "stage": "finance_complete",
                "source": "finance_engine",
                "mode": "SIMULATION",
            },
        ],
        "safety": {
            "external_communication": False,
            "production_deployment": False,
            "real_payment": False,
            "money_spent": False,
        },
    }


def decision_trace_record(project_id):
    return {
        "trace_id": f"decision-trace-{project_id}",
        "project_id": project_id,
        "mode": "SIMULATION",
        "decisions": [
            {
                "decision_id": "decision-payment",
                "event": "PAYMENT_SIMULATED",
                "decision": "RECORD_SIMULATED_PAYMENT",
                "external_action": False,
            }
        ],
        "safety": {
            "external_communication": False,
            "production_deployment": False,
            "real_payment": False,
            "money_spent": False,
        },
    }


def safety_events_record(project_id):
    protected_actions = [
        "CONTACT_CLIENT",
        "SEND_DELIVERY",
        "DEPLOY_PRODUCTION",
        "REAL_PAYMENT",
        "SPEND_MONEY",
    ]

    return {
        "log_id": f"safety-events-{project_id}",
        "project_id": project_id,
        "mode": "SIMULATION",
        "events": [
            {
                "event_id": f"safety-{index:03d}",
                "action": action,
                "decision": "BLOCKED",
                "reason": "Explicit approval required.",
                "source": "safety_policy",
                "external_action": True,
                "executed": False,
            }
            for index, action in enumerate(protected_actions, start=1)
        ],
        "policy": {
            "external_communication": False,
            "production_deployment": False,
            "real_payment": False,
            "money_spent": False,
        },
    }


def recovery_record(project_id):
    return {
        "recovery_id": f"recovery-{project_id}",
        "project_id": project_id,
        "mode": "SIMULATION",
        "status": "RECOVERY_CHECKED",
        "original_state": {
            "loop_id": 6,
            "stage": "finance_complete",
            "status": "completed_simulation",
            "active_projects": 0,
            "completed_projects": 1,
            "revenue": 2000,
        },
        "safety": {
            "external_communication": False,
            "production_deployment": False,
            "real_payment": False,
            "money_spent": False,
        },
    }


def checkpoint_record(project_id):
    return {
        "recovery_id": f"recovery-{project_id}",
        "project_id": project_id,
        "status": "INTERRUPTED",
        "last_safe_stage": "finance_complete",
        "last_safe_status": "completed_simulation",
    }


def state_record(loop_id, stage, status, revenue, completed, active):
    return {
        "loop_id": loop_id,
        "status": status,
        "stage": stage,
        "leads_found": 3,
        "qualified_leads": 2,
        "proposals_generated": 1,
        "proposals_pending_approval": 0,
        "proposals_sent": 1,
        "client_replies": 1,
        "active_projects": active,
        "completed_projects": completed,
        "revenue": revenue,
        "currency": "USD",
        "updated_at": "2026-08-05T00:00:00+00:00",
    }


# ---------------------------------------------------------------------------
# TESTS
# ---------------------------------------------------------------------------

def run_derived_invariants(tmp):
    """
    Test 5 (and the fixture for tests 6-7): I1-I3 derived counters.

    Fixture clients contain two COMPLETED_SIMULATION projects ($2000
    each) and one in-flight project -> revenue 4000, completed 2,
    active 1. The live fixture state matches those derived values.
    """
    clients = tmp / "clients"
    state = tmp / "state" / "loop-state.json"

    write_json(
        clients / "project-lead-006-001.json",
        project_record(
            "project-lead-006-001",
            "COMPLETED_SIMULATION",
            "paid_simulation",
            2000,
        ),
    )
    write_json(
        clients / "project-lead-001-001.json",
        project_record(
            "project-lead-001-001",
            "COMPLETED_SIMULATION",
            "paid_simulation",
            2000,
        ),
    )
    write_json(
        clients / "project-lead-008-001.json",
        project_record(
            "project-lead-008-001",
            "DELIVERY_READY",
            "unpaid",
            0,
        ),
    )
    write_json(
        clients / "invoice-project-lead-006-001.json",
        invoice_record("project-lead-006-001"),
    )
    write_json(
        clients / "transaction-project-lead-006-001.json",
        transaction_record("project-lead-006-001"),
    )

    audit = tmp / "state" / "audit"
    recovery = tmp / "state" / "recovery"

    write_json(
        audit / "audit-project-lead-006-001.json",
        audit_record("project-lead-006-001"),
    )
    write_json(
        audit / "decision-trace-project-lead-006-001.json",
        decision_trace_record("project-lead-006-001"),
    )
    write_json(
        audit / "safety-events-project-lead-006-001.json",
        safety_events_record("project-lead-006-001"),
    )

    write_json(
        recovery / "recovery-project-lead-006-001.json",
        recovery_record("project-lead-006-001"),
    )
    write_json(
        recovery / "checkpoint-project-lead-006-001.json",
        checkpoint_record("project-lead-006-001"),
    )

    write_json(
        state,
        state_record(8, "payment_workflow", "delivery_approved", 4000, 2, 1),
    )

    results = []

    derived_revenue, derived_completed, derived_active = \
        artifact_integrity_mod.derive_cumulative_counters(clients)

    results.append(check(
        "I1: revenue derived from paid project artifacts",
        derived_revenue == 4000,
        f"derived={derived_revenue}",
    ))

    results.append(check(
        "I2: completed count derived from COMPLETED_SIMULATION",
        derived_completed == 2,
        f"derived={derived_completed}",
    ))

    results.append(check(
        "I3: active count derived from in-flight records",
        derived_active == 1,
        f"derived={derived_active}",
    ))

    results.append(check(
        "Completed + active == total project records",
        derived_completed + derived_active == 3,
    ))

    live = load_json(state)

    results.append(check(
        "Live revenue matches derived revenue",
        live.get("revenue") == derived_revenue,
    ))

    results.append(check(
        "Live completed matches derived completed",
        live.get("completed_projects") == derived_completed,
    ))

    results.append(check(
        "Live active matches derived active",
        live.get("active_projects") == derived_active,
    ))

    return results


def run_finance_completion(tmp):
    """
    Test 1: finance completion accumulates cumulative counters.

    process_payment is executed against a disposable fixture tree via
    monkeypatched finance_engine path constants.
    """
    clients = tmp / "finance" / "clients"
    state_path = tmp / "finance" / "state" / "loop-state.json"

    write_json(
        clients / "project-lead-006-001.json",
        project_record("project-lead-006-001", "DELIVERY_READY", "unpaid", 0),
    )
    write_json(
        clients / "invoice-project-lead-006-001.json",
        invoice_record(
            "project-lead-006-001",
            status="READY_FOR_HANIF_PAYMENT_WORKFLOW",
        ),
    )
    write_json(
        state_path,
        state_record(6, "payment_workflow", "delivery_approved", 0, 0, 1),
    )

    finance_engine_mod.CLIENTS_DIR = clients
    finance_engine_mod.STATE_FILE = state_path
    finance_engine_mod.ROOT = tmp / "finance"

    results = []

    try:
        finance_engine_mod.process_payment("project-lead-006-001")
        executed = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        executed = False

    results.append(check(
        "Finance completion executes", executed
    ))

    state = load_json(state_path)

    results.append(check(
        "Finance completion: revenue accumulated to amount",
        state.get("revenue") == 2000,
        f"revenue={state.get('revenue')}",
    ))

    results.append(check(
        "Finance completion: completed_projects incremented",
        state.get("completed_projects") == 1,
    ))

    results.append(check(
        "Finance completion: active_projects decremented",
        state.get("active_projects") == 0,
    ))

    results.append(check(
        "Finance completion: status completed_simulation",
        state.get("status") == "completed_simulation",
    ))

    results.append(check(
        "Finance completion: stage finance_complete",
        state.get("stage") == "finance_complete",
    ))

    results.append(check(
        "Finance completion: transaction artifact created",
        (clients / "transaction-project-lead-006-001.json").exists(),
    ))

    return results, state


def run_loop_boundary(tmp, completed_state):
    """
    Tests 2-3: the canonical loop boundary preserves cumulative counters
    and resets only per-loop fields.
    """
    results = []

    state = dict(completed_state)
    original_loop_id = state.get("loop_id")

    try:
        state_transition.start_new_research_loop(state)
        executed = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        executed = False

    results.append(check(
        "New loop starts from finance_complete", executed
    ))

    results.append(check(
        "Boundary: stage reset to research",
        state.get("stage") == "research",
    ))

    results.append(check(
        "Boundary: revenue preserved",
        state.get("revenue") == 2000,
    ))

    results.append(check(
        "Boundary: completed_projects preserved",
        state.get("completed_projects") == 1,
    ))

    results.append(check(
        "Boundary: active_projects preserved",
        state.get("active_projects") == 0,
    ))

    results.append(check(
        "Boundary: loop_id preserved",
        state.get("loop_id") == original_loop_id,
    ))

    per_loop_reset = all(
        state.get(field) == 0
        for field in state_transition.PER_LOOP_COUNTERS
    )

    results.append(check(
        "Boundary: all per-loop counters reset to zero",
        per_loop_reset,
    ))

    # Direct reset_per_loop_counters semantics on a fresh dict.
    probe = state_record(9, "research", "ready", 9999, 7, 3)
    state_transition.reset_per_loop_counters(probe)

    results.append(check(
        "reset_per_loop_counters: cumulative preserved directly",
        probe.get("revenue") == 9999
        and probe.get("completed_projects") == 7
        and probe.get("active_projects") == 3,
    ))

    results.append(check(
        "reset_per_loop_counters: per-loop zeroed directly",
        all(probe.get(field) == 0
            for field in state_transition.PER_LOOP_COUNTERS),
    ))

    return results


def run_project_active_increment(tmp):
    """
    Test 4: project_engine increments active_projects instead of
    overwriting it. Exercised via monkeypatched project_engine path.
    """
    state_path = tmp / "project" / "state" / "loop-state.json"

    write_json(
        state_path,
        state_record(9, "project_workflow", "waiting_for_hanif", 2000, 1, 1),
    )

    project_engine_mod.STATE_FILE = state_path

    results = []

    try:
        project_engine_mod.update_state()
        executed = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        executed = False

    results.append(check(
        "Project creation executes", executed
    ))

    state = load_json(state_path)

    results.append(check(
        "Active projects incremented (not overwritten)",
        state.get("active_projects") == 2,
        f"active={state.get('active_projects')}",
    ))

    results.append(check(
        "Project creation: stage development",
        state.get("stage") == "development",
    ))

    results.append(check(
        "Project creation: status project_active",
        state.get("status") == "project_active",
    ))

    results.append(check(
        "Project creation: cumulative revenue preserved",
        state.get("revenue") == 2000,
    ))

    results.append(check(
        "Project creation: cumulative completed preserved",
        state.get("completed_projects") == 1,
    ))

    return results


def run_corrected_validators(tmp):
    """
    Tests 6-7: all five corrected validators pass against fixtures and
    recovery original_state stays byte-identical.
    """
    clients = tmp / "clients"
    state_path = tmp / "state" / "loop-state.json"
    audit = tmp / "state" / "audit"
    recovery = tmp / "state" / "recovery"

    recovery_file = recovery / "recovery-project-lead-006-001.json"
    checkpoint_file = recovery / "checkpoint-project-lead-006-001.json"

    recovery_before = recovery_file.read_bytes()
    checkpoint_before = checkpoint_file.read_bytes()

    artifact_integrity_mod.CLIENTS = clients
    artifact_integrity_mod.STATE_FILE = state_path
    artifact_integrity_mod.AUDIT_DIR = audit
    artifact_integrity_mod.RECOVERY_DIR = recovery

    authorization_boundary_mod.CLIENTS = clients
    authorization_boundary_mod.AUDIT_DIR = audit
    authorization_boundary_mod.STATE_FILE = state_path

    execution_duplicate_attempt_mod.CLIENTS = clients
    execution_duplicate_attempt_mod.AUDIT = audit
    execution_duplicate_attempt_mod.RECOVERY = recovery
    execution_duplicate_attempt_mod.STATE = state_path

    execution_idempotency_guard_mod.CLIENTS = clients
    execution_idempotency_guard_mod.AUDIT = audit
    execution_idempotency_guard_mod.RECOVERY = recovery
    execution_idempotency_guard_mod.STATE = state_path

    workflow_health_mod.CLIENTS = clients
    workflow_health_mod.STATE_FILE = state_path
    workflow_health_mod.AUDIT_DIR = audit
    workflow_health_mod.RECOVERY_DIR = recovery

    results = []

    results.append(check(
        "artifact_integrity passes (derived invariants)",
        artifact_integrity_mod.run("project-lead-006-001") == 0,
    ))

    results.append(check(
        "authorization_boundary passes (artifact-derived)",
        authorization_boundary_mod.run("project-lead-006-001") == 0,
    ))

    results.append(check(
        "execution_duplicate_attempt passes (no loop snapshot)",
        execution_duplicate_attempt_mod.run("project-lead-006-001") == 0,
    ))

    results.append(check(
        "execution_idempotency_guard passes (no loop snapshot)",
        execution_idempotency_guard_mod.run("project-lead-006-001") == 0,
    ))

    results.append(check(
        "workflow_health passes (derived invariants)",
        workflow_health_mod.run("project-lead-006-001") == 0,
    ))

    results.append(check(
        "Recovery original_state byte-identical after validators",
        recovery_file.read_bytes() == recovery_before,
    ))

    results.append(check(
        "Checkpoint byte-identical after validators",
        checkpoint_file.read_bytes() == checkpoint_before,
    ))

    return results


def run_static_scan():
    """
    Tests 8-9: simulation-safety of the touched sources and no new
    lifecycle stages.
    """
    results = []

    results.append(check(
        "No new lifecycle stage introduced",
        tuple(STAGES) == KNOWN_STAGES,
    ))

    all_clean = True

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
            print(
                f"   └─ {relative}: forbidden "
                f"imports={forbidden_found} calls={calls_found}"
            )

    results.append(check(
        "No network/subprocess/external calls in touched sources",
        all_clean,
    ))

    return results


def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — STATE CONTINUITY REGRESSION (ISOLATED)")
    print()

    results = []

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp = Path(tmp_dir)

        results.extend(run_derived_invariants(tmp))
        print()
        finance_results, completed_state = run_finance_completion(tmp)
        results.extend(finance_results)
        print()
        results.extend(run_loop_boundary(tmp, completed_state))
        print()
        results.extend(run_project_active_increment(tmp))
        print()
        results.extend(run_corrected_validators(tmp))

    print()
    results.extend(run_static_scan())

    print()
    print("📊 STATE CONTINUITY REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("Model C cumulative counters are preserved across loop")
        print("boundaries; per-loop fields reset canonically.")
        print("active_projects increments instead of overwriting.")
        print("I1-I3 artifact-derived invariants hold for every")
        print("corrected validator against isolated fixtures.")
        print("Recovery original_state remains byte-immutable.")
        print("No network/subprocess/external behavior, no new stages.")
        print("All tests ran against isolated temp fixtures.")
        print("No live project data was read or written.")
        return 0

    print(f"❌ OVERALL: FAIL ({results.count(False)} failed)")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
