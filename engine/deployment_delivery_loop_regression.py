#!/usr/bin/env python3
"""
3M SOFTWARE HOUSE — DEPLOYMENT/DELIVERY APPROVAL LOOP ISOLATION REGRESSION
==========================================================================

Validates Milestone 8: deployment_approval_engine.approve_deployment() and
delivery_approval_engine.approve_delivery() may only act on artifacts whose
project's lead belongs to state.loop_id. A foreign-loop artifact (or one with
a missing project lead_id, missing lead record, or missing lead loop_id,
all treated as foreign) must fail closed with CROSS-LOOP DEPLOYMENT/DELIVERY
APPROVAL BLOCKED before any mutation. A missing state file must also fail
closed. Deployment approval must additionally pre-validate the lifecycle
transition (delivery_preparation) before any write.

All fixtures (state, leads, projects, deployments, deliveries, invoices) are
created inside a temporary directory. The module-level path constants of both
approval engines are monkeypatched to point at that temp tree, so every
success/failure path is exercised against disposable files. Nothing in the
live repo is read or written.

Fixture model
-------------
Loop 10 (current), FOREIGN loop 9:
  * lead-010-001 (loop 10) -> project-lead-010-001 -> deployment/delivery
    -> the current-loop artifacts that may be approved.
  * lead-009-001 (loop 9)  -> project-lead-009-001 -> deployment/delivery
    -> the foreign-loop artifacts that must fail closed.
  * lead-noloop-001 (no loop_id) -> project-noloop-001 -> deployment/delivery
  * project-nolead-001 (no lead_id) -> deployment/delivery
    -> missing-loop/missing-lead artifacts that must fail closed.

Covers (minimum):
  A.  same-loop deployment approval succeeds and advances the stage.
  B.  foreign-loop deployment approval raises CROSS-LOOP DEPLOYMENT APPROVAL
      BLOCKED; whole fixture tree stays byte-identical.
  C.  same-loop delivery approval succeeds and advances the stage.
  D.  foreign-loop delivery approval raises CROSS-LOOP DELIVERY APPROVAL
      BLOCKED; whole fixture tree stays byte-identical.
  E.  missing loop_id / missing lead_id fail closed for both engines.
  F.  missing state file fails closed for both engines.
  G.  replay is safe: a second approval on the same artifact fails and
      mutates nothing; no duplicate artifacts.
  H.  all writes stay inside the temp tree; no external_communication: true.
  I.  static scans: no network/subprocess imports, guards placed before any
      mutation, transitions prevalidated before any write.
  J.  engine/loop.py contains zero Milestone-8 tokens.
  Live repo data is snapshot-verified byte-identical across the run.
"""

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT))

import engine.deployment_approval_engine as deployment_approval_engine_mod  # noqa: E402
import engine.delivery_approval_engine as delivery_approval_engine_mod  # noqa: E402
from engine.state_transition import STAGES  # noqa: E402

CURRENT_LOOP = 10
FOREIGN_LOOP = 9

CURRENT_LEAD_ID = "lead-010-001"
CURRENT_LEAD_FILE = "lead-010-001-client-alpha.json"
CURRENT_PROJECT_ID = "project-lead-010-001"

FOREIGN_LEAD_ID = "lead-009-001"
FOREIGN_LEAD_FILE = "lead-009-001-client-foreign.json"
FOREIGN_PROJECT_ID = "project-lead-009-001"

NO_LOOP_LEAD_ID = "lead-noloop-001"
NO_LOOP_LEAD_FILE = "lead-noloop-001.json"
NO_LOOP_PROJECT_ID = "project-noloop-001"

NO_LEAD_PROJECT_ID = "project-nolead-001"

DEPLOYMENT_BLOCKED = "CROSS-LOOP DEPLOYMENT APPROVAL BLOCKED"
DELIVERY_BLOCKED = "CROSS-LOOP DELIVERY APPROVAL BLOCKED"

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
    "engine/delivery_approval_engine.py",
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
        "source_url": "https://example.com/fixture",
        "budget": "$2000-$3000",
        "qualification": "A",
        "test_mode": True,
    }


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


def project_record(project_id, lead_id):
    return {
        "project_id": project_id,
        "client_id": f"client-{project_id}",
        "lead_id": lead_id,
        "project_name": "Fixture Dashboard",
        "status": "deployment_pending_approval",
        "payment_status": "unpaid",
        "amount_received": 0,
        "currency": "USD",
        "repository": "",
        "deployment_url": "",
        "notes": "",
        "updated_at": "",
    }


def no_lead_project_record(project_id):
    return {
        "project_id": project_id,
        "client_id": f"client-{project_id}",
        "project_name": "Fixture Dashboard",
        "status": "deployment_pending_approval",
        "payment_status": "unpaid",
        "amount_received": 0,
        "currency": "USD",
        "repository": "",
        "deployment_url": "",
        "notes": "",
        "updated_at": "",
    }


def deployment_record(deployment_id, project_id):
    return {
        "deployment_id": deployment_id,
        "project_id": project_id,
        "project_name": "Fixture Dashboard",
        "repository": "https://example.com/repo",
        "deployment_url": "https://example.com/dashboard",
        "environment": "staging",
        "status": "READY_FOR_HANIF_APPROVAL",
        "checks": {
            "qa_passed": True,
            "tasks_completed": True,
            "production_deployment_authorized": False,
            "client_delivery_authorized": False,
        },
        "safety": {
            "production_deployment": False,
            "external_communication": False,
        },
        "deployment_checklist": [],
        "notes": "Fixture deployment.",
        "prepared_at": "",
        "approved_at": "",
        "approved_by": "",
    }


def delivery_record(delivery_id, project_id):
    return {
        "delivery_id": delivery_id,
        "project_id": project_id,
        "deployment_id": f"deployment-{project_id}",
        "deployment_url": "https://example.com/dashboard",
        "environment": "staging",
        "status": "READY_FOR_HANIF_APPROVAL",
        "client_delivery_authorized": False,
        "external_communication": False,
        "notes": "Fixture delivery.",
        "created_at": "",
        "approved_at": "",
        "approved_by": "",
    }


def invoice_record(invoice_id, project_id):
    return {
        "invoice_id": invoice_id,
        "project_id": project_id,
        "client_id": f"client-{project_id}",
        "status": "PENDING",
        "amount": 2000,
        "currency": "USD",
        "notes": "",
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


def build_fixture(tmp, stage, with_state=True):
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
    write_json(leads / FOREIGN_LEAD_FILE,
               lead_record(FOREIGN_LEAD_ID, FOREIGN_LOOP))
    write_json(leads / NO_LOOP_LEAD_FILE,
               lead_record(NO_LOOP_LEAD_ID, None))

    # Milestone 11: deployment approval requires a valid current-loop
    # APPROVED approval record. The current-loop lead gets one so the
    # same-loop approval path is exercised; foreign/missing-loop paths are
    # blocked by the loop guard before any approval lookup.
    write_json(
        approvals / f"approval-{CURRENT_LEAD_ID}.json",
        approval_record(f"approval-{CURRENT_LEAD_ID}", CURRENT_LEAD_ID,
                        "APPROVED", CURRENT_LOOP),
    )

    write_json(clients / f"{CURRENT_PROJECT_ID}.json",
               project_record(CURRENT_PROJECT_ID, CURRENT_LEAD_ID))
    write_json(clients / f"{FOREIGN_PROJECT_ID}.json",
               project_record(FOREIGN_PROJECT_ID, FOREIGN_LEAD_ID))
    write_json(clients / f"{NO_LOOP_PROJECT_ID}.json",
               project_record(NO_LOOP_PROJECT_ID, NO_LOOP_LEAD_ID))
    write_json(clients / f"{NO_LEAD_PROJECT_ID}.json",
               no_lead_project_record(NO_LEAD_PROJECT_ID))

    for project_id in (
        CURRENT_PROJECT_ID,
        FOREIGN_PROJECT_ID,
        NO_LOOP_PROJECT_ID,
        NO_LEAD_PROJECT_ID,
    ):
        write_json(
            deployments / f"deployment-{project_id}.json",
            deployment_record(f"deployment-{project_id}", project_id),
        )
        write_json(
            clients / f"delivery-{project_id}.json",
            delivery_record(f"delivery-{project_id}", project_id),
        )
        write_json(
            clients / f"invoice-{project_id}.json",
            invoice_record(f"invoice-{project_id}", project_id),
        )

    if with_state:
        write_json(state_file, state_record(CURRENT_LOOP, stage))
    else:
        state_file.unlink(missing_ok=True)

    return leads, clients, deployments, state, state_file


def patch_modules(tmp):
    deployment_approval_engine_mod.ROOT = tmp
    deployment_approval_engine_mod.DEPLOYMENTS = tmp / "deployments"
    deployment_approval_engine_mod.CLIENTS = tmp / "clients"
    deployment_approval_engine_mod.STATE_FILE = tmp / "state" / "loop-state.json"

    delivery_approval_engine_mod.ROOT = tmp
    delivery_approval_engine_mod.CLIENTS_DIR = tmp / "clients"
    delivery_approval_engine_mod.STATE_FILE = tmp / "state" / "loop-state.json"


def snapshot_tree(root):
    snap = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            snap[str(path.relative_to(root))] = path.read_bytes()
    return snap


def snapshot_without_audit(root):
    # Milestone 11: current-loop deployment attempts are recorded in
    # state/audit/deployment-audit-<deployment_id>.json. Replay overwrites
    # the same audit record with a REJECTED entry, so byte-identity checks
    # for deployment/project/state exclude the (expected) audit delta.
    snap = root if isinstance(root, dict) else snapshot_tree(root)
    return {
        key: value
        for key, value in snap.items()
        if not key.startswith("state/audit/")
    }


def snapshot_live():
    snap = {}
    for directory in ("approvals", "deployments", "clients", "leads",
                      "state"):
        base = ROOT / directory
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.json")):
            snap[str(path.relative_to(ROOT))] = path.read_bytes()
    return snap


# ---------------------------------------------------------------------------
# A. SAME-LOOP DEPLOYMENT APPROVAL SUCCEEDS
# ---------------------------------------------------------------------------

def run_same_loop_deployment(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — SAME-LOOP DEPLOYMENT APPROVAL")
    print()

    build_fixture(tmp, stage="deployment_approval")
    patch_modules(tmp)

    results = []

    try:
        deployment_approval_engine_mod.approve_deployment(
            f"deployment-{CURRENT_PROJECT_ID}")
        approve_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        approve_ok = False

    results.append(check(
        "Same-loop deployment approval executes", approve_ok))

    deployment = load_json(
        tmp / "deployments" / f"deployment-{CURRENT_PROJECT_ID}.json")
    results.append(check(
        "Deployment status APPROVED_FOR_DEPLOYMENT",
        deployment.get("status") == "APPROVED_FOR_DEPLOYMENT"))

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

    foreign = load_json(
        tmp / "deployments" / f"deployment-{FOREIGN_PROJECT_ID}.json")
    results.append(check(
        "Foreign deployment left untouched",
        foreign.get("status") == "READY_FOR_HANIF_APPROVAL"))

    return results


# ---------------------------------------------------------------------------
# B. FOREIGN-LOOP DEPLOYMENT APPROVAL FAILS CLOSED
# ---------------------------------------------------------------------------

def run_foreign_deployment_blocked(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — FOREIGN-LOOP DEPLOYMENT BLOCKED")
    print()

    build_fixture(tmp, stage="deployment_approval")
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    try:
        deployment_approval_engine_mod.approve_deployment(
            f"deployment-{FOREIGN_PROJECT_ID}")
        blocked = False
        message = ""
    except RuntimeError as exc:
        blocked = DEPLOYMENT_BLOCKED in str(exc)
        message = str(exc)
    except Exception as exc:
        blocked = False
        message = str(exc)

    results = []
    results.append(check(
        "Foreign deployment raises CROSS-LOOP DEPLOYMENT APPROVAL BLOCKED",
        blocked,
        message))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# C. SAME-LOOP DELIVERY APPROVAL SUCCEEDS
# ---------------------------------------------------------------------------

def run_same_loop_delivery(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — SAME-LOOP DELIVERY APPROVAL")
    print()

    build_fixture(tmp, stage="delivery_approval")
    patch_modules(tmp)

    results = []

    try:
        delivery_approval_engine_mod.approve_delivery(CURRENT_PROJECT_ID)
        approve_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        approve_ok = False

    results.append(check(
        "Same-loop delivery approval executes", approve_ok))

    delivery = load_json(tmp / "clients" / f"delivery-{CURRENT_PROJECT_ID}.json")
    results.append(check(
        "Delivery status APPROVED_INTERNAL",
        delivery.get("status") == "APPROVED_INTERNAL"))
    results.append(check(
        "Delivery client_delivery_authorized false",
        delivery.get("client_delivery_authorized") is False))
    results.append(check(
        "Delivery external_communication false",
        delivery.get("external_communication") is False))

    invoice = load_json(tmp / "clients" / f"invoice-{CURRENT_PROJECT_ID}.json")
    results.append(check(
        "Invoice READY_FOR_HANIF_PAYMENT_WORKFLOW",
        invoice.get("status") == "READY_FOR_HANIF_PAYMENT_WORKFLOW"))

    state = load_json(tmp / "state" / "loop-state.json")
    results.append(check(
        "Stage advances to payment_workflow",
        state.get("stage") == "payment_workflow"))
    results.append(check(
        "State status delivery_approved",
        state.get("status") == "delivery_approved"))

    return results


# ---------------------------------------------------------------------------
# D. FOREIGN-LOOP DELIVERY APPROVAL FAILS CLOSED
# ---------------------------------------------------------------------------

def run_foreign_delivery_blocked(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — FOREIGN-LOOP DELIVERY BLOCKED")
    print()

    build_fixture(tmp, stage="delivery_approval")
    patch_modules(tmp)
    before = snapshot_tree(tmp)

    try:
        delivery_approval_engine_mod.approve_delivery(FOREIGN_PROJECT_ID)
        blocked = False
        message = ""
    except RuntimeError as exc:
        blocked = DELIVERY_BLOCKED in str(exc)
        message = str(exc)
    except Exception as exc:
        blocked = False
        message = str(exc)

    results = []
    results.append(check(
        "Foreign delivery raises CROSS-LOOP DELIVERY APPROVAL BLOCKED",
        blocked,
        message))
    results.append(check(
        "Whole fixture tree byte-identical after block",
        snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# E. MISSING LOOP_ID / MISSING LEAD_ID FAILS CLOSED
# ---------------------------------------------------------------------------

def run_missing_loop_id(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING LOOP_ID / LEAD_ID")
    print()

    results = []

    scenarios = [
        (
            "Missing lead loop_id (deployment)",
            "deployment_approval",
            lambda: deployment_approval_engine_mod.approve_deployment(
                f"deployment-{NO_LOOP_PROJECT_ID}"),
            DEPLOYMENT_BLOCKED,
        ),
        (
            "Missing lead loop_id (delivery)",
            "delivery_approval",
            lambda: delivery_approval_engine_mod.approve_delivery(
                NO_LOOP_PROJECT_ID),
            DELIVERY_BLOCKED,
        ),
        (
            "Missing project lead_id (deployment)",
            "deployment_approval",
            lambda: deployment_approval_engine_mod.approve_deployment(
                f"deployment-{NO_LEAD_PROJECT_ID}"),
            DEPLOYMENT_BLOCKED,
        ),
        (
            "Missing project lead_id (delivery)",
            "delivery_approval",
            lambda: delivery_approval_engine_mod.approve_delivery(
                NO_LEAD_PROJECT_ID),
            DELIVERY_BLOCKED,
        ),
    ]

    for name, stage, call, blocked_token in scenarios:
        build_fixture(tmp, stage=stage)
        patch_modules(tmp)
        before = snapshot_tree(tmp)

        try:
            call()
            blocked = False
            message = ""
        except RuntimeError as exc:
            blocked = blocked_token in str(exc)
            message = str(exc)
        except Exception as exc:
            blocked = False
            message = str(exc)

        results.append(check(
            f"{name} fails closed", blocked, message))
        results.append(check(
            f"Whole fixture tree byte-identical after block ({name})",
            snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# F. MISSING STATE FAILS CLOSED
# ---------------------------------------------------------------------------

def run_missing_state(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING STATE")
    print()

    results = []

    scenarios = [
        (
            "Missing state (deployment)",
            "deployment_approval",
            lambda: deployment_approval_engine_mod.approve_deployment(
                f"deployment-{CURRENT_PROJECT_ID}"),
            DEPLOYMENT_BLOCKED,
        ),
        (
            "Missing state (delivery)",
            "delivery_approval",
            lambda: delivery_approval_engine_mod.approve_delivery(
                CURRENT_PROJECT_ID),
            DELIVERY_BLOCKED,
        ),
    ]

    for name, stage, call, blocked_token in scenarios:
        build_fixture(tmp, stage=stage, with_state=False)
        patch_modules(tmp)
        before = snapshot_tree(tmp)

        try:
            call()
            blocked = False
            message = ""
        except RuntimeError as exc:
            blocked = blocked_token in str(exc)
            message = str(exc)
        except Exception as exc:
            blocked = False
            message = str(exc)

        results.append(check(
            f"{name} fails closed", blocked, message))
        results.append(check(
            f"Whole fixture tree byte-identical after block ({name})",
            snapshot_tree(tmp) == before))

    return results


# ---------------------------------------------------------------------------
# G. REPLAY SAFE
# ---------------------------------------------------------------------------

def run_replay_safe(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — REPLAY SAFETY")
    print()

    results = []

    # ---- deployment replay ----
    build_fixture(tmp, stage="deployment_approval")
    patch_modules(tmp)

    try:
        deployment_approval_engine_mod.approve_deployment(
            f"deployment-{CURRENT_PROJECT_ID}")
        first_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        first_ok = False

    results.append(check(
        "First deployment approval succeeds", first_ok))

    after_first = snapshot_tree(tmp)

    try:
        deployment_approval_engine_mod.approve_deployment(
            f"deployment-{CURRENT_PROJECT_ID}")
        second_ok = False
    except RuntimeError:
        second_ok = True
    except Exception:
        second_ok = True

    results.append(check(
        "Replayed deployment approval fails (already decided)", second_ok))
    results.append(check(
        "Deployment/project/state unchanged after replay "
        "(audit excluded)",
        snapshot_without_audit(tmp)
        == snapshot_without_audit(after_first)))
    results.append(check(
        "Replay records a REJECTED deployment audit",
        (tmp / "state" / "audit" /
         f"deployment-audit-deployment-{CURRENT_PROJECT_ID}.json").exists()
        and load_json(tmp / "state" / "audit" /
                      f"deployment-audit-deployment-{CURRENT_PROJECT_ID}.json")
        .get("result") == "REJECTED"))
    results.append(check(
        "No duplicate deployment files",
        len(list((tmp / "deployments").glob(
            f"deployment-{CURRENT_PROJECT_ID}*.json"))) == 1))

    # ---- delivery replay ----
    build_fixture(tmp, stage="delivery_approval")
    patch_modules(tmp)

    try:
        delivery_approval_engine_mod.approve_delivery(CURRENT_PROJECT_ID)
        first_ok = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        first_ok = False

    results.append(check(
        "First delivery approval succeeds", first_ok))

    after_first = snapshot_tree(tmp)

    try:
        delivery_approval_engine_mod.approve_delivery(CURRENT_PROJECT_ID)
        second_ok = False
    except RuntimeError:
        second_ok = True
    except Exception:
        second_ok = True

    results.append(check(
        "Replayed delivery approval fails (already decided)", second_ok))
    results.append(check(
        "Tree byte-identical after replayed delivery approval",
        snapshot_tree(tmp) == after_first))
    results.append(check(
        "No duplicate delivery records",
        len(list((tmp / "clients").glob(
            f"delivery-{CURRENT_PROJECT_ID}*.json"))) == 1))
    results.append(check(
        "No duplicate invoice records",
        len(list((tmp / "clients").glob(
            f"invoice-{CURRENT_PROJECT_ID}*.json"))) == 1))

    return results


# ---------------------------------------------------------------------------
# H. PROTECTED DATA
# ---------------------------------------------------------------------------

def run_protected_data(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — PROTECTED DATA")
    print()

    build_fixture(tmp, stage="deployment_approval")
    patch_modules(tmp)
    deployment_approval_engine_mod.approve_deployment(
        f"deployment-{CURRENT_PROJECT_ID}")

    build_fixture(tmp, stage="delivery_approval")
    patch_modules(tmp)
    delivery_approval_engine_mod.approve_delivery(CURRENT_PROJECT_ID)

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

    deployment_engine = deployment_approval_engine_mod
    delivery_engine = delivery_approval_engine_mod

    results.append(check(
        "deployment_approval_engine paths all patched inside temp tree",
        str(deployment_engine.ROOT).startswith(str(tmp.resolve()))
        and str(deployment_engine.DEPLOYMENTS).startswith(str(tmp.resolve()))
        and str(deployment_engine.CLIENTS).startswith(str(tmp.resolve()))
        and str(deployment_engine.STATE_FILE).startswith(str(tmp.resolve()))))

    results.append(check(
        "delivery_approval_engine paths all patched inside temp tree",
        str(delivery_engine.ROOT).startswith(str(tmp.resolve()))
        and str(delivery_engine.CLIENTS_DIR).startswith(str(tmp.resolve()))
        and str(delivery_engine.STATE_FILE).startswith(str(tmp.resolve()))))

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

    deployment_source = (ROOT / "engine" /
                         "deployment_approval_engine.py").read_text(
                             encoding="utf-8")
    delivery_source = (ROOT / "engine" /
                       "delivery_approval_engine.py").read_text(
                           encoding="utf-8")

    results.append(check(
        "deployment engine carries CROSS-LOOP DEPLOYMENT APPROVAL BLOCKED",
        DEPLOYMENT_BLOCKED in deployment_source))

    results.append(check(
        "delivery engine carries CROSS-LOOP DELIVERY APPROVAL BLOCKED",
        DELIVERY_BLOCKED in delivery_source))

    results.append(check(
        "Deployment guard placed before deployment mutation",
        deployment_source.index(DEPLOYMENT_BLOCKED)
        < deployment_source.index('deployment["status"] = '
                                  '"APPROVED_FOR_DEPLOYMENT"')))

    results.append(check(
        "Delivery guard placed before delivery mutation",
        delivery_source.index(DELIVERY_BLOCKED)
        < delivery_source.index('delivery["status"] = "APPROVED_INTERNAL"')))

    results.append(check(
        "Deployment transition prevalidated before any write",
        deployment_source.index('transition_state(state, '
                                '"delivery_preparation")')
        < deployment_source.index("save(deployment_path, deployment)")))

    results.append(check(
        "Delivery transition prevalidated before any write",
        delivery_source.index('transition_state(state, '
                              '"payment_workflow")')
        < delivery_source.index("save_json(delivery_path, delivery)")))

    results.append(check(
        "state_transition.STAGES unchanged (no new stage)",
        STAGES == KNOWN_STAGES))

    loop_source = (ROOT / "engine" / "loop.py").read_text(
        encoding="utf-8")
    results.append(check(
        "engine/loop.py carries no Milestone-8 token",
        DEPLOYMENT_BLOCKED not in loop_source
        and DELIVERY_BLOCKED not in loop_source
        and "deployment_delivery_loop_regression" not in loop_source))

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
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT/DELIVERY APPROVAL LOOP")
    print("   ISOLATION REGRESSION (ISOLATED)")
    print()

    all_results = []
    live_before = snapshot_live()

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        all_results += run_same_loop_deployment(tmp_path)
        all_results += run_foreign_deployment_blocked(tmp_path)
        all_results += run_same_loop_delivery(tmp_path)
        all_results += run_foreign_delivery_blocked(tmp_path)
        all_results += run_missing_loop_id(tmp_path)
        all_results += run_missing_state(tmp_path)
        all_results += run_replay_safe(tmp_path)
        all_results += run_protected_data(tmp_path)

    all_results += run_static_scan()

    live_after = snapshot_live()
    all_results.append(check(
        "Live repo data untouched by entire regression",
        live_after == live_before))

    print()
    print("📊 DEPLOYMENT/DELIVERY LOOP ISOLATION REGRESSION RESULT")

    if all(all_results):
        print("✅ OVERALL: PASS")
        print()
        print("Same-loop deployment/delivery approvals are decided normally.")
        print("Foreign-loop approvals fail closed before any mutation.")
        print("Missing loop_id/lead_id treated as foreign; "
              "missing state fails closed.")
        print("Blocked approvals leave every artifact byte-identical.")
        print("Replay remained safe; no duplicate artifacts.")
        print("Deployment transition is prevalidated before any write.")
        print("No external_communication: true recorded anywhere.")
        print("No network/subprocess behavior; no new lifecycle stages.")
        print("engine/loop.py unchanged and contains no Milestone-8 token.")
        print("All tests ran against isolated temp fixtures.")
        print("Live repo data was not read or written by the engines.")
        return 0

    failed = sum(1 for result in all_results if not result)
    print(f"❌ OVERALL: FAIL ({failed} failed checks)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
