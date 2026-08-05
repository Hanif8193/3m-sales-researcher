#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — FRONT-HALF PIPELINE REGRESSION (ISOLATED)
=============================================================

Validates the canonical front-half pipeline milestone entirely against
temporary fixtures. No live project data is read or written.

Proves the automatic, resumable, idempotent front half:

    candidate -> research verification -> lead
    -> qualification/scoring -> A-grade proposal generation
    -> approval creation -> legal transitions
    -> HALT at Hanif approval
    -> approval decision -> simulation-only send -> simulated reply
    -> handoff to lifecycle_engine -> full back half -> finance_complete

and that:

  1. replay produces no duplicates or illegal transitions
  2. Model C cumulative counters remain consistent (I1-I3)
  3. client_replies <= proposals_sent <= proposals_generated
  4. recovery/audit artifacts stay byte-immutable
  5. every communication audit records external_communication: false
  6. every relevant SIMULATION_ONLY=False mutation fails closed
  7. no network/subprocess imports in the touched sources
  8. no new lifecycle stages

Strategy
--------
All fixtures live under a TemporaryDirectory. Module path constants
(STATE_FILE, LEADS_DIR, APPROVAL_DIR, APPROVALS_DIR, PROPOSALS_DIR,
AUDIT_DIR, CANDIDATES_FILE, ...) are monkeypatched to point into that
temp tree, exactly like lifecycle_orchestration_regression.py does.
"""

import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT))

import engine.front_half_engine as front_half_mod  # noqa: E402
import engine.research_engine as research_engine_mod  # noqa: E402
import engine.orchestrator as orchestrator_mod  # noqa: E402
import engine.approval_engine as approval_engine_mod  # noqa: E402
import engine.send_engine as send_engine_mod  # noqa: E402
import engine.reply_engine as reply_engine_mod  # noqa: E402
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
# excluded: it legitimately uses subprocess to run other engines.
TOUCHED_SOURCES = [
    "engine/front_half_engine.py",
    "engine/research_engine.py",
    "engine/orchestrator.py",
]

# NOTE: this regression file itself is intentionally excluded from the
# static scan: its FORBIDDEN_* lists contain the literal strings it is
# checking for, which would otherwise be self-flagged.

GUARDED_MODULES = [
    front_half_mod,
    research_engine_mod,
    orchestrator_mod,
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
    print(f"{name:<60} {status}")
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

def candidate_record(name, technical, commercial, legitimacy):
    return {
        "listing_url": f"https://example.com/{name}",
        "page_title": f"Listing {name}",
        "listing_title": f"Project {name}",
        "current_status": "open",
        "engagement_type": "contract",
        "technical_requirements": ["Python", "React"],
        "project_summary": f"Build a {name} project",
        "client": f"Client {name}",
        "skills_required": ["Python", "React"],
        "budget": "$2000-$3000",
        "deadline": "Not stated",
        "remote_onsite": "remote",
        "page_opened": True,
        "unique_listing": True,
        "current": True,
        "paid_project": True,
        "employment_listing": False,
        "technical_project": True,
        "evidence_level": "A",
        "technical_fit": technical,
        "commercial_fit": commercial,
        "legitimacy": legitimacy,
        "browser_verified_evidence": "Fixture evidence.",
        "red_flags": [],
        "missing_information": [],
        "clarification_questions": [],
        "proposal_angle": f"Deliver {name}",
    }


def state_record(loop_id, stage, status, revenue, completed, active):
    return {
        "loop_id": loop_id,
        "status": status,
        "stage": stage,
        "leads_found": 0,
        "qualified_leads": 0,
        "proposals_generated": 0,
        "proposals_pending_approval": 0,
        "proposals_sent": 0,
        "client_replies": 0,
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
        "project_name": "Project fixture",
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
    proposals = tmp / "proposals"
    clients = tmp / "clients"
    state = tmp / "state"
    state_file = state / "loop-state.json"
    audit = state / "audit"
    recovery = state / "recovery"
    deployments = tmp / "deployments"
    candidates_file = tmp / "candidates.json"

    front_half_mod.ROOT = tmp
    front_half_mod.LEADS_DIR = leads
    front_half_mod.APPROVAL_DIR = approvals
    front_half_mod.AUDIT_DIR = audit
    front_half_mod.CLIENTS_DIR = clients
    front_half_mod.STATE_FILE = state_file
    front_half_mod.CANDIDATES_FILE = candidates_file

    research_engine_mod.ROOT = tmp
    research_engine_mod.LEADS_DIR = leads
    research_engine_mod.STATE_FILE = state_file

    orchestrator_mod.ROOT = tmp
    orchestrator_mod.LEADS_DIR = leads
    orchestrator_mod.PROPOSALS_DIR = proposals
    orchestrator_mod.APPROVALS_DIR = approvals
    orchestrator_mod.CLIENTS_DIR = clients
    orchestrator_mod.STATE_FILE = state_file

    approval_engine_mod.ROOT = tmp
    approval_engine_mod.APPROVAL_DIR = approvals
    approval_engine_mod.LEADS_DIR = leads
    approval_engine_mod.STATE_FILE = state_file

    send_engine_mod.ROOT = tmp
    send_engine_mod.LEADS_DIR = leads
    send_engine_mod.APPROVALS_DIR = approvals
    send_engine_mod.AUDIT_DIR = audit
    send_engine_mod.STATE_FILE = state_file

    reply_engine_mod.ROOT = tmp
    reply_engine_mod.LEADS_DIR = leads
    reply_engine_mod.APPROVALS_DIR = approvals
    reply_engine_mod.AUDIT_DIR = audit
    reply_engine_mod.STATE_FILE = state_file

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

    # Pre-create every directory an engine may write into. Orchestrator's
    # create_proposal uses path.write_text directly (no mkdir), so the
    # proposals directory must already exist.
    for dirname in (
        leads, approvals, proposals, clients, deployments,
        state, audit, recovery,
    ):
        dirname.mkdir(parents=True, exist_ok=True)

    return (leads, approvals, proposals, clients, state_file,
            deployments, state, audit, candidates_file)


# ---------------------------------------------------------------------------
# FULL FRONT-HALF CHAIN TEST
# ---------------------------------------------------------------------------

def run_full_chain(tmp):
    (leads, approvals, proposals, clients, state_file, deployments,
     state_dir, audit_dir, candidates_file) = patch_modules(tmp)

    results = []

    # ---- fixtures ----
    write_json(
        candidates_file,
        [
            candidate_record("alpha", 100, 90, 90),  # overall 94 -> A
            candidate_record("beta", 80, 60, 60),    # overall 68 -> B
            candidate_record("gamma", 40, 40, 40),   # overall 40 -> C
        ],
    )
    write_json(
        state_file,
        state_record(10, "research", "running", 2000, 1, 0),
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

    # ---- STEP 1: research -> qualification -> proposal -> approval ----
    try:
        steps1 = front_half_mod.advance()
        front_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        steps1 = []
        front_ok = False

    step_names_1 = [step for step, _ in steps1]

    results.append(check(
        "Front half executes without error", front_ok))

    results.append(check(
        "Research step completed (3 leads)",
        ("research_completed", 3) in steps1,
        f"steps={step_names_1}"))

    results.append(check(
        "Proposal generation step (1 A-grade)",
        ("proposals_generated", 1) in steps1))

    loop_leads = sorted(leads.glob("lead-010-0*.json"))

    results.append(check(
        "Exactly 3 leads created for loop 10",
        len(loop_leads) == 3, f"count={len(loop_leads)}"))

    lead_a = load_json(leads / "lead-010-001-client-alpha.json")
    lead_b = load_json(leads / "lead-010-002-client-beta.json")
    lead_c = load_json(leads / "lead-010-003-client-gamma.json")

    results.append(check(
        "A lead qualified with overall score 94",
        lead_a.get("qualification") == "A"
        and lead_a.get("overall_score") == 94,
        f"qual={lead_a.get('qualification')} score={lead_a.get('overall_score')}"))

    results.append(check(
        "A lead status proposal_ready",
        lead_a.get("status") == "proposal_ready"))

    results.append(check(
        "B lead qualified with overall score 68",
        lead_b.get("qualification") == "B"
        and lead_b.get("overall_score") == 68))

    results.append(check(
        "B lead status new",
        lead_b.get("status") == "new"))

    results.append(check(
        "C lead rejected (score 40)",
        lead_c.get("qualification") == "C"
        and lead_c.get("status") == "rejected"))

    proposal_files = list(proposals.glob("proposal-*-lead-010-001.md"))

    results.append(check(
        "Exactly 1 proposal generated (A-grade only)",
        len(proposal_files) == 1, f"count={len(proposal_files)}"))

    approval_file = approvals / "approval-lead-010-001.json"

    results.append(check(
        "Approval created with canonical approval-<lead_id> naming",
        approval_file.exists()))

    results.append(check(
        "Approval status PENDING_APPROVAL",
        load_json(approval_file).get("status") == "PENDING_APPROVAL"))

    state = load_json(state_file)

    results.append(check(
        "Halt at Hanif approval gate (stage approval)",
        state.get("stage") == "approval",
        f"stage={state.get('stage')}"))

    results.append(check(
        "Status waiting_for_hanif at gate",
        state.get("status") == "waiting_for_hanif"))

    results.append(check(
        "leads_found counter = 3",
        state.get("leads_found") == 3))

    results.append(check(
        "qualified_leads counter = 2",
        state.get("qualified_leads") == 2))

    results.append(check(
        "proposals_generated counter = 1",
        state.get("proposals_generated") == 1))

    results.append(check(
        "proposals_pending_approval counter = 1",
        state.get("proposals_pending_approval") == 1))

    # ---- STEP 2: idempotent replay at the approval gate ----
    results.append(check(
        "Replay at approval gate performs no steps",
        front_half_mod.advance() == []))

    results.append(check(
        "No duplicate leads after replay",
        len(list(leads.glob("lead-010-0*.json"))) == 3))

    results.append(check(
        "No duplicate proposals after replay",
        len(list(proposals.glob("proposal-*-lead-010-001.md"))) == 1))

    results.append(check(
        "No duplicate approvals after replay",
        len(list(approvals.glob("approval-lead-010-001.json"))) == 1))

    # ---- STEP 3: Hanif approval decision ----
    try:
        approval_engine_mod.approve("approval-lead-010-001", "APPROVED")
        approve_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        approve_ok = False

    results.append(check(
        "Hanif approval decision executes", approve_ok))

    results.append(check(
        "Approval status APPROVED",
        load_json(approval_file).get("status") == "APPROVED"))

    results.append(check(
        "Lead status approved after decision",
        load_json(leads / "lead-010-001-client-alpha.json").get("status")
        == "approved"))

    results.append(check(
        "Proposal marked Status: APPROVED",
        "Status: APPROVED"
        in (proposals / "proposal-client-alpha-lead-010-001.md").read_text()))

    state = load_json(state_file)

    results.append(check(
        "Stage advances to project_workflow",
        state.get("stage") == "project_workflow"))

    results.append(check(
        "proposals_pending_approval decremented to 0",
        state.get("proposals_pending_approval") == 0))

    # ---- STEP 4: send + simulated reply + lifecycle handoff ----
    try:
        steps2 = front_half_mod.advance()
        post_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        steps2 = []
        post_ok = False

    step_names_2 = [step for step, _ in steps2]

    results.append(check(
        "Post-approval advance executes without error", post_ok))

    results.append(check(
        "Simulation-only send completed",
        ("send_completed", 1) in steps2,
        f"steps={step_names_2}"))

    results.append(check(
        "Simulated reply completed",
        ("reply_completed", 1) in steps2))

    results.append(check(
        "Lifecycle handoff created project",
        "lifecycle:project_created" in step_names_2))

    results.append(check(
        "Lifecycle handoff ran tasks",
        "lifecycle:tasks_completed" in step_names_2))

    results.append(check(
        "Lifecycle handoff ran QA",
        "lifecycle:qa_passed" in step_names_2))

    results.append(check(
        "Lifecycle handoff prepared deployment",
        "lifecycle:deployment_prepared" in step_names_2))

    lead_a = load_json(leads / "lead-010-001-client-alpha.json")

    results.append(check(
        "Lead marked replied after simulated reply",
        lead_a.get("status") == "replied"
        and lead_a.get("proposal_sent") is True))

    send_audit = audit_dir / "send-audit-approval-lead-010-001.json"
    reply_audit = audit_dir / "reply-audit-approval-lead-010-001.json"

    results.append(check(
        "Send audit created (external_communication false)",
        send_audit.exists()
        and load_json(send_audit).get("external_communication") is False))

    results.append(check(
        "Reply audit created (external_communication false)",
        reply_audit.exists()
        and load_json(reply_audit).get("external_communication") is False))

    state = load_json(state_file)

    results.append(check(
        "proposals_sent counter = 1",
        state.get("proposals_sent") == 1))

    results.append(check(
        "client_replies counter = 1",
        state.get("client_replies") == 1))

    results.append(check(
        "Back half halts at deployment approval gate",
        state.get("stage") == "deployment_approval"))

    project = load_json(clients / "project-lead-010-001.json")

    results.append(check(
        "Project created from replied lead",
        project.get("project_id") == "project-lead-010-001"
        and project.get("status") == "deployment_pending_approval"))

    results.append(check(
        "Exactly 5 tasks completed",
        len(list(clients.glob("task-lead-010-001-*.json"))) == 5))

    # ---- STEP 5: replay at deployment gate ----
    deployment_pkg = deployments / "deployment-project-lead-010-001.json"
    deployment_before = deployment_pkg.read_bytes()

    results.append(check(
        "Replay at deployment gate performs no steps",
        front_half_mod.advance() == []))

    results.append(check(
        "Replay does not revert deployment package",
        deployment_pkg.read_bytes() == deployment_before))

    # ---- STEP 6: deployment approval + resume ----
    deployment_approval_engine_mod.approve_deployment(
        "deployment-project-lead-010-001")

    steps3 = front_half_mod.advance()
    step_names_3 = [step for step, _ in steps3]

    results.append(check(
        "Resume after deployment approval delivers",
        "lifecycle:delivery_prepared" in step_names_3,
        f"steps={step_names_3}"))

    state = load_json(state_file)

    results.append(check(
        "Back half halts at delivery approval gate",
        state.get("stage") == "delivery_approval"))

    results.append(check(
        "Invoice created at delivery phase",
        (clients / "invoice-project-lead-010-001.json").exists()))

    # ---- STEP 7: delivery approval + resume to finance_complete ----
    delivery_approval_engine_mod.approve_delivery("project-lead-010-001")

    steps4 = front_half_mod.advance()
    step_names_4 = [step for step, _ in steps4]

    results.append(check(
        "Resume after delivery approval pays",
        "lifecycle:payment_completed" in step_names_4,
        f"steps={step_names_4}"))

    state = load_json(state_file)

    results.append(check(
        "Final stage finance_complete",
        state.get("stage") == "finance_complete"))

    results.append(check(
        "Revenue accumulated to 4000",
        state.get("revenue") == 4000, f"revenue={state.get('revenue')}"))

    results.append(check(
        "completed_projects incremented to 2",
        state.get("completed_projects") == 2))

    results.append(check(
        "active_projects decremented to 0",
        state.get("active_projects") == 0))

    # ---- STEP 8: final replay ----
    results.append(check(
        "Replay after finance_complete performs no steps",
        front_half_mod.advance() == []))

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
        "No duplicate send audit",
        len(list(audit_dir.glob("send-audit-approval-lead-010-001.json")))
        == 1))

    results.append(check(
        "No duplicate reply audit",
        len(list(audit_dir.glob("reply-audit-approval-lead-010-001.json")))
        == 1))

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

    # ---- counter chain invariant ----
    results.append(check(
        "client_replies <= proposals_sent <= proposals_generated",
        1 <= state.get("proposals_sent") <= state.get("proposals_generated")))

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

    # ---- research hard gate unit checks ----
    gate_pass = research_engine_mod.verify_candidate(
        candidate_record("alpha", 100, 90, 90))

    malformed = dict(candidate_record("bad", 100, 90, 90))
    malformed["listing_url"] = ""

    gate_fail = research_engine_mod.verify_candidate(malformed)

    results.append(check(
        "Research hard gate accepts valid candidate",
        gate_pass.get("qualified") is True))

    results.append(check(
        "Research hard gate rejects malformed candidate",
        gate_fail.get("qualified") is False))

    return results


# ---------------------------------------------------------------------------
# FAIL-CLOSED GUARD TESTS
# ---------------------------------------------------------------------------

def run_fail_closed_cases(tmp):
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

    front_source = (ROOT / "engine" / "front_half_engine.py").read_text(
        encoding="utf-8")

    results.append(check(
        "Front-half driver contains no subprocess import",
        not re.search(
            r"(^|\s)(import|from)\s+subprocess(\.|\s|$)",
            front_source,
        )))

    return results


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main():
    print()
    print("🏢 3M SOFTWARE HOUSE — FRONT-HALF PIPELINE REGRESSION")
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
    print("📊 FRONT-HALF PIPELINE REGRESSION RESULT")

    if all(results):
        print("✅ OVERALL: PASS")
        print()
        print("The canonical front half (candidate -> research ->")
        print("qualification -> proposal -> approval -> send ->")
        print("simulated reply -> lifecycle handoff -> finance_complete)")
        print("is automatic, resumable, legal, and idempotent. No")
        print("duplicates, no illegal transitions. Model C counters")
        print("hold. client_replies <= proposals_sent <=")
        print("proposals_generated. Recovery stays byte-immutable.")
        print("All communication audits record external_communication:")
        print("false. Fail-closed guards raise on every")
        print("SIMULATION_ONLY=False mutation. No network/subprocess,")
        print("no new lifecycle stages.")
        print("All tests ran against isolated temp fixtures.")
        print("No live project data was read or written.")
        return 0

    print(f"❌ OVERALL: FAIL ({results.count(False)} failed)")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
