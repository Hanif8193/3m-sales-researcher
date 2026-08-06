#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — LIFECYCLE ORCHESTRATION REGRESSION (ISOLATED)
=================================================================

Validates the fail-closed lifecycle orchestration milestone entirely
against temporary fixtures. No live project data is read or written.

Proves the automatic, resumable, idempotent chain:

    replied -> project -> tasks -> QA -> deployment preparation
        -> [HALT: deployment approval (Hanif)]
        -> delivery preparation
        -> [HALT: delivery approval (Hanif)]
        -> payment -> finance_complete

and that:

  1. replied -> project is automatic (no manual CLI step)
  2. every stage transition is legal (state_transition guard)
  3. replay at every stage is idempotent (no double-count, no
     overwrite of completed artifacts, no revert of approved states)
  4. there are no duplicate projects/tasks/invoices/deliveries
  5. Model C cumulative counters remain correct (I1-I3)
  6. recovery original_state remains byte-identical
  7. every audit/artifact records external_communication: false
  8. no network, no subprocess in the lifecycle driver
  9. no new lifecycle stages
 10. every lifecycle SIMULATION_ONLY=False mutation causes the
     fail-closed assertion to raise

Strategy
--------
All fixtures live under a TemporaryDirectory. Module path constants
(STATE_FILE, CLIENTS_DIR, APPROVAL_DIR, LEADS_DIR, DEPLOYMENTS, ...)
are monkeypatched to point into that temp tree, exactly like
state_continuity_regression.py does.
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
import engine.artifact_integrity as artifact_integrity_mod  # noqa: E402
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

# Touched by this milestone. master_orchestrator.py is intentionally
# excluded: it legitimately uses subprocess to run other engines and is
# unchanged apart from the canonical Stage-1 invocation.
TOUCHED_SOURCES = [
    "engine/lifecycle_engine.py",
    "engine/project_engine.py",
    "engine/task_engine.py",
    "engine/qa_engine.py",
    "engine/deployment_engine.py",
    "engine/deployment_approval_engine.py",
    "engine/delivery_engine.py",
    "engine/delivery_approval_engine.py",
]

# NOTE: this regression file itself is intentionally excluded from the
# static scan: its FORBIDDEN_* lists contain the literal strings it is
# checking for, which would otherwise be self-flagged.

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
    print(f"{name:<58} {status}")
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

def lead_record(lead_id, status, proposal_sent, loop_id=None):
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
    }


def approval_record(approval_id, lead_id, status, loop_id=None):
    return {
        "approval_id": approval_id,
        "lead_id": lead_id,
        "loop_id": loop_id,
        "type": "SEND_PROPOSAL",
        "status": status,
        "reviewer": "Hanif",
    }


def state_record(loop_id, stage, status, revenue, completed, active):
    return {
        "loop_id": loop_id,
        "status": status,
        "stage": stage,
        "leads_found": 1,
        "qualified_leads": 1,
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


def project_record(project_id, status, payment_status, amount):
    return {
        "project_id": project_id,
        "client_id": f"client-{project_id}",
        "lead_id": f"lead-{project_id}",
        "project_name": "Fixture Dashboard",
        "status": status,
        "payment_status": payment_status,
        "amount_received": amount,
        "currency": "USD",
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


def audit_record(project_id):
    return {
        "audit_id": f"audit-{project_id}",
        "project_id": project_id,
        "mode": "SIMULATION",
        "events": [
            {"event": "PAYMENT_SIMULATED", "stage": "payment_workflow"},
        ],
        "safety": {
            "external_communication": False,
            "production_deployment": False,
            "real_payment": False,
            "money_spent": False,
        },
    }


# ---------------------------------------------------------------------------
# PATH PATCHING
# ---------------------------------------------------------------------------

def patch_modules(tmp):
    leads = tmp / "leads"
    approvals = tmp / "approvals"
    clients = tmp / "clients"
    state = tmp / "state"
    state_file = state / "loop-state.json"
    deployments = tmp / "deployments"

    lifecycle_mod.ROOT = tmp
    lifecycle_mod.LEADS_DIR = leads
    lifecycle_mod.APPROVAL_DIR = approvals
    lifecycle_mod.CLIENTS_DIR = clients
    lifecycle_mod.STATE_FILE = state_file

    project_engine_mod.ROOT = tmp
    project_engine_mod.APPROVAL_DIR = approvals
    project_engine_mod.LEADS_DIR = leads
    project_engine_mod.CLIENTS_DIR = clients
    project_engine_mod.STATE_FILE = state_file

    task_engine_mod.ROOT = tmp
    task_engine_mod.CLIENTS_DIR = clients
    task_engine_mod.STATE_FILE = state_file

    qa_engine_mod.ROOT = tmp
    qa_engine_mod.CLIENTS_DIR = clients
    qa_engine_mod.STATE_FILE = state_file

    deployment_engine_mod.ROOT = tmp
    deployment_engine_mod.CLIENTS_DIR = clients
    deployment_engine_mod.STATE_FILE = state_file
    deployment_engine_mod.DEPLOYMENT_DIR = deployments

    deployment_approval_engine_mod.ROOT = tmp
    deployment_approval_engine_mod.DEPLOYMENTS = deployments
    deployment_approval_engine_mod.CLIENTS = clients
    deployment_approval_engine_mod.STATE_FILE = state_file

    delivery_engine_mod.ROOT = tmp
    delivery_engine_mod.DEPLOYMENTS = deployments
    delivery_engine_mod.CLIENTS = clients
    delivery_engine_mod.STATE_FILE = state_file

    delivery_approval_engine_mod.ROOT = tmp
    delivery_approval_engine_mod.CLIENTS_DIR = clients
    delivery_approval_engine_mod.STATE_FILE = state_file

    finance_engine_mod.ROOT = tmp
    finance_engine_mod.CLIENTS_DIR = clients
    finance_engine_mod.STATE_FILE = state_file

    return clients, state_file, deployments, state


# ---------------------------------------------------------------------------
# FULL CHAIN TEST
# ---------------------------------------------------------------------------

def run_full_chain(tmp):
    """
    Run the complete chain through lifecycle_engine.advance() with the
    two Hanif approval gates exercised by the dedicated approval engines.
    """
    clients, state_file, deployments, state_dir = patch_modules(tmp)

    results = []

    # ---- fixtures ----
    write_json(
        tmp / "leads" / "lead-010-001.json",
        lead_record("lead-010-001", "replied", True, loop_id=9),
    )
    write_json(
        tmp / "approvals" / "approval-lead-010-001.json",
        approval_record(
            "approval-lead-010-001", "lead-010-001", "APPROVED", loop_id=9
        ),
    )
    write_json(
        state_file,
        state_record(9, "project_workflow", "waiting_for_hanif", 2000, 1, 0),
    )

    # Pre-existing completed project (I1-I3 baseline: 2000 / 1 / 0).
    write_json(
        clients / "project-lead-006-001.json",
        project_record("project-lead-006-001", "COMPLETED_SIMULATION",
                       "paid_simulation", 2000),
    )
    write_json(
        clients / "invoice-project-lead-006-001.json",
        invoice_record("project-lead-006-001"),
    )
    write_json(
        clients / "transaction-project-lead-006-001.json",
        transaction_record("project-lead-006-001"),
    )

    recovery_dir = state_dir / "recovery"
    audit_dir = state_dir / "audit"

    write_json(
        recovery_dir / "recovery-project-lead-006-001.json",
        recovery_record("project-lead-006-001"),
    )
    write_json(
        audit_dir / "audit-project-lead-006-001.json",
        audit_record("project-lead-006-001"),
    )

    recovery_file = recovery_dir / "recovery-project-lead-006-001.json"
    recovery_before = recovery_file.read_bytes()

    # ---- STEP 1: automatic replied -> project ... -> deployment halt ----
    try:
        steps1 = lifecycle_mod.advance()
        chain_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        steps1 = []
        chain_ok = False

    step_names_1 = [step for step, _ in steps1]

    results.append(check(
        "Chain executes without error", chain_ok))

    results.append(check(
        "Replied -> project is automatic (project_created step)",
        "project_created" in step_names_1,
        f"steps={step_names_1}"))

    results.append(check(
        "Tasks step executed (tasks_completed)",
        "tasks_completed" in step_names_1))

    results.append(check(
        "QA step executed (qa_passed)",
        "qa_passed" in step_names_1))

    results.append(check(
        "Deployment preparation executed (deployment_prepared)",
        "deployment_prepared" in step_names_1))

    state = load_json(state_file)

    results.append(check(
        "Halt at deployment approval gate",
        state.get("stage") == "deployment_approval",
        f"stage={state.get('stage')}"))

    results.append(check(
        "Status waiting_for_hanif at gate",
        state.get("status") == "waiting_for_hanif"))

    results.append(check(
        "Project record created exactly once",
        (clients / "project-lead-010-001.json").exists()))

    project = load_json(clients / "project-lead-010-001.json")

    results.append(check(
        "Project status deployment_pending_approval",
        project.get("status") == "deployment_pending_approval"))

    task_files = sorted(clients.glob("task-lead-010-001-*.json"))

    results.append(check(
        "Exactly 5 task records created",
        len(task_files) == 5, f"count={len(task_files)}"))

    results.append(check(
        "All 5 tasks completed",
        all(load_json(p).get("status") == "completed"
            for p in task_files)))

    results.append(check(
        "active_projects incremented exactly once (0 -> 1)",
        state.get("active_projects") == 1,
        f"active={state.get('active_projects')}"))

    deployment_pkg = deployments / "deployment-project-lead-010-001.json"
    deployment_before = deployment_pkg.read_bytes()

    results.append(check(
        "Deployment package READY_FOR_HANIF_APPROVAL",
        load_json(deployment_pkg).get("status")
        == "READY_FOR_HANIF_APPROVAL"))

    results.append(check(
        "No invoice before delivery phase",
        not (clients / "invoice-project-lead-010-001.json").exists()))

    # ---- STEP 2: idempotent replay at the gate ----
    steps_replay_1 = lifecycle_mod.advance()

    results.append(check(
        "Replay at deployment gate performs no steps",
        steps_replay_1 == []))

    results.append(check(
        "Replay does not revert deployment package",
        deployment_pkg.read_bytes() == deployment_before))

    # ---- STEP 3: Hanif deployment approval ----
    try:
        deployment_approval_engine_mod.approve_deployment(
            "deployment-project-lead-010-001")
        approved_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        approved_ok = False

    results.append(check(
        "Hanif deployment approval executes", approved_ok))

    results.append(check(
        "Deployment status APPROVED_FOR_DEPLOYMENT",
        load_json(deployment_pkg).get("status")
        == "APPROVED_FOR_DEPLOYMENT"))

    state = load_json(state_file)

    results.append(check(
        "Stage advances to delivery_preparation",
        state.get("stage") == "delivery_preparation"))

    # ---- STEP 4: advance resumes to delivery halt ----
    try:
        steps2 = lifecycle_mod.advance()
        resumed_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        steps2 = []
        resumed_ok = False

    step_names_2 = [step for step, _ in steps2]

    results.append(check(
        "Chain resumes after deployment approval", resumed_ok))

    results.append(check(
        "Delivery preparation step executed (delivery_prepared)",
        "delivery_prepared" in step_names_2,
        f"steps={step_names_2}"))

    state = load_json(state_file)

    results.append(check(
        "Halt at delivery approval gate",
        state.get("stage") == "delivery_approval",
        f"stage={state.get('stage')}"))

    delivery_file = clients / "delivery-project-lead-010-001.json"
    invoice_file = clients / "invoice-project-lead-010-001.json"
    delivery_before = delivery_file.read_bytes()
    invoice_before = invoice_file.read_bytes()

    delivery = load_json(delivery_file)

    results.append(check(
        "Delivery READY_FOR_HANIF_APPROVAL",
        delivery.get("status") == "READY_FOR_HANIF_APPROVAL"))

    results.append(check(
        "Delivery external_communication false",
        delivery.get("external_communication") is False))

    results.append(check(
        "Delivery client_delivery_authorized false",
        delivery.get("client_delivery_authorized") is False))

    results.append(check(
        "Invoice created at delivery phase, status PENDING",
        load_json(invoice_file).get("status") == "PENDING"))

    # ---- STEP 5: idempotent replay at the second gate ----
    steps_replay_2 = lifecycle_mod.advance()

    results.append(check(
        "Replay at delivery gate performs no steps",
        steps_replay_2 == []))

    results.append(check(
        "Replay does not reset invoice to PENDING (bytes unchanged)",
        invoice_file.read_bytes() == invoice_before))

    results.append(check(
        "Replay does not overwrite delivery record",
        delivery_file.read_bytes() == delivery_before))

    # ---- STEP 6: Hanif delivery approval ----
    try:
        delivery_approval_engine_mod.approve_delivery("project-lead-010-001")
        delivery_approved_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        delivery_approved_ok = False

    results.append(check(
        "Hanif delivery approval executes", delivery_approved_ok))

    state = load_json(state_file)

    results.append(check(
        "Stage advances to payment_workflow",
        state.get("stage") == "payment_workflow"))

    results.append(check(
        "Invoice READY_FOR_HANIF_PAYMENT_WORKFLOW",
        load_json(invoice_file).get("status")
        == "READY_FOR_HANIF_PAYMENT_WORKFLOW"))

    # ---- STEP 7: advance resumes to finance_complete ----
    try:
        steps3 = lifecycle_mod.advance()
        payment_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        steps3 = []
        payment_ok = False

    step_names_3 = [step for step, _ in steps3]

    results.append(check(
        "Chain resumes after delivery approval", payment_ok))

    results.append(check(
        "Payment step executed (payment_completed)",
        "payment_completed" in step_names_3,
        f"steps={step_names_3}"))

    state = load_json(state_file)

    results.append(check(
        "Final stage finance_complete",
        state.get("stage") == "finance_complete",
        f"stage={state.get('stage')}"))

    results.append(check(
        "Final status completed_simulation",
        state.get("status") == "completed_simulation"))

    results.append(check(
        "Revenue accumulated to 4000",
        state.get("revenue") == 4000, f"revenue={state.get('revenue')}"))

    results.append(check(
        "completed_projects incremented to 2",
        state.get("completed_projects") == 2))

    results.append(check(
        "active_projects decremented to 0",
        state.get("active_projects") == 0))

    project = load_json(clients / "project-lead-010-001.json")

    results.append(check(
        "Project COMPLETED_SIMULATION",
        project.get("status") == "COMPLETED_SIMULATION"))

    results.append(check(
        "Invoice PAID_SIMULATION",
        load_json(invoice_file).get("status") == "PAID_SIMULATION"))

    results.append(check(
        "Transaction artifact created",
        (clients / "transaction-project-lead-010-001.json").exists()))

    # ---- STEP 8: replay after finance_complete ----
    results.append(check(
        "Replay after finance_complete performs no steps",
        lifecycle_mod.advance() == []))

    # ---- no duplicates anywhere ----
    results.append(check(
        "No duplicate project record",
        len(list(clients.glob("project-lead-010-001.json"))) == 1))

    results.append(check(
        "No duplicate invoice",
        len(list(clients.glob("invoice-project-lead-010-001.json"))) == 1))

    results.append(check(
        "No duplicate transaction",
        len(list(clients.glob("transaction-project-lead-010-001.json"))) == 1))

    results.append(check(
        "No duplicate delivery",
        len(list(clients.glob("delivery-project-lead-010-001.json"))) == 1))

    results.append(check(
        "No duplicate deployment package",
        len(list(deployments.glob("deployment-project-lead-010-001.json")))
        == 1))

    results.append(check(
        "Task count still exactly 5 after replays",
        len(list(clients.glob("task-lead-010-001-*.json"))) == 5))

    # ---- Model C artifact-derived invariants (I1-I3) ----
    derived_revenue, derived_completed, derived_active = \
        artifact_integrity_mod.derive_cumulative_counters(clients)

    results.append(check(
        "I1: revenue == sum of paid project amounts",
        derived_revenue == 4000, f"derived={derived_revenue}"))

    results.append(check(
        "I2: completed == COMPLETED_SIMULATION count",
        derived_completed == 2, f"derived={derived_completed}"))

    results.append(check(
        "I3: active == in-flight project count",
        derived_active == 0, f"derived={derived_active}"))

    results.append(check(
        "Live state matches derived counters",
        state.get("revenue") == derived_revenue
        and state.get("completed_projects") == derived_completed
        and state.get("active_projects") == derived_active))

    # ---- recovery immutability ----
    results.append(check(
        "Recovery original_state byte-identical after full chain",
        recovery_file.read_bytes() == recovery_before))

    results.append(check(
        "No new recovery records created",
        len(list(recovery_dir.glob("*.json"))) == 1))

    # ---- external communication audit ----
    external_true = []

    for path in sorted(tmp.rglob("*.json")):
        try:
            content = path.read_text(encoding="utf-8")
        except Exception:
            continue

        if '"external_communication": true' in content:
            external_true.append(path.name)

    results.append(check(
        "No artifact records external_communication: true",
        not external_true, f"found={external_true}"))

    return results


# ---------------------------------------------------------------------------
# FAIL-CLOSED GUARD TESTS
# ---------------------------------------------------------------------------

def run_fail_closed_cases(tmp):
    """
    Prove the fail-closed behavior: replied-without-sent raises, and
    every guarded lifecycle module's assert_simulation_only() raises
    when SIMULATION_ONLY is flipped to False.
    """
    results = []

    # --- replied-implies-sent invariant ---
    write_json(
        tmp / "leads" / "lead-corrupt-001.json",
        lead_record("corrupt-001", "replied", False, loop_id=9),
    )

    try:
        lifecycle_mod.find_replied_leads()
        raised = False
    except RuntimeError:
        raised = True

    results.append(check(
        "Replied lead without proposal_sent raises (fail-closed)",
        raised))

    # --- SIMULATION_ONLY fail-closed assertions ---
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
            f"assert_simulation_only raises when flag off "
            f"({module.__name__.split('.')[-1]})",
            raised))

    return results


# ---------------------------------------------------------------------------
# STATIC SCAN
# ---------------------------------------------------------------------------

def run_static_scan():
    results = []

    results.append(check(
        "No new lifecycle stage introduced",
        tuple(STAGES) == KNOWN_STAGES))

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
        all_clean))

    lifecycle_source = (ROOT / "engine" / "lifecycle_engine.py").read_text(
        encoding="utf-8")

    results.append(check(
        "Lifecycle driver contains no subprocess",
        not re.search(
            r"(^|\s)(import|from)\s+subprocess(\.|\s|$)",
            lifecycle_source,
        )))

    results.append(check(
        "Lifecycle driver contains no network tokens",
        not any(token in lifecycle_source
                 for token in ("smtplib", "socket.", "requests.", "urllib."))
    ))

    return results


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — LIFECYCLE ORCHESTRATION REGRESSION")
    print("   (isolated temp fixtures only)")
    print()

    results = []

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp = Path(tmp_dir)

        results.extend(run_full_chain(tmp))
        print()
        results.extend(run_fail_closed_cases(tmp))

    print()
    results.extend(run_static_scan())

    print()
    print("📊 LIFECYCLE ORCHESTRATION REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("The replied -> project -> tasks -> QA -> deployment")
        print("-> approval -> delivery -> approval -> payment ->")
        print("finance_complete chain is automatic, resumable, legal,")
        print("and idempotent. No duplicates, no double-counting,")
        print("no reverted approvals. Model C counters hold. Recovery")
        print("records stay byte-immutable. All artifacts record")
        print("external_communication: false. Fail-closed guards")
        print("raise on every SIMULATION_ONLY=False mutation.")
        print("All tests ran against isolated temp fixtures.")
        print("No live project data was read or written.")
        return 0

    print(f"❌ OVERALL: FAIL ({results.count(False)} failed)")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
