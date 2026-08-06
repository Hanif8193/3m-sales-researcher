#!/usr/bin/env python3

"""
Milestone 16 regression: deployment governance, compliance and decision
engine (engine/deployment_governance_engine.py).

Covered:
  A. healthy deployment governance (ALLOW / GOVERNED)
  B. policy compliance (BLOCK_DEPLOYMENT -> BLOCK)
  C. approval compliance (queued -> REQUIRE_APPROVAL; non-APPROVED
     approval record -> REQUIRE_REVIEW)
  D. repeated failures (FAILED -> BLOCK)
  E. excessive rollback (system paused -> RESTRICT)
  F. excessive recovery (system paused -> RESTRICT)
  G. unhealthy monitoring (CRITICAL health -> RESTRICT/BLOCK)
  H. invalid policy report (+ invalid metrics report)
  I. invalid monitoring report
  J. inconsistent provenance + unresolvable references + missing fields
  K. duplicate governance IDs
  L. deterministic report generation
  M. protected data verification
  N. isolated temp fixtures + read-only engine
  O. static safety scan

The regression drives the real M13 metrics engine, the real M14 monitoring
engine and the real M15 policy engine (paths patched into isolated temp
fixtures) to generate deployment-health.json, deployment-alerts.json and
deployment-policy.json, then runs the M16 governance engine over them
together with approval records. The governance engine is read-only: its
only write is state/reports/deployment-governance.json inside the temp
fixtures. The live repository is never read or written.
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

from engine import deployment_metrics_engine as metrics_mod
from engine import deployment_monitoring_engine as monitoring_mod
from engine import deployment_policy_engine as policy_mod
from engine import deployment_governance_engine as governance_mod
from engine.deployment_governance_engine import (
    GovernanceValidationError,
    make_governance_id,
    duplicate_governance_ids,
    DECISIONS,
    SEVERITIES,
)

ROOT = Path(__file__).resolve().parent.parent

CURRENT_LOOP = 16

D001 = "deployment-project-lead-016-001"
D002 = "deployment-project-lead-016-002"
D003 = "deployment-project-lead-016-003"
D004 = "deployment-project-lead-016-004"

P001 = "project-lead-016-001"
P002 = "project-lead-016-002"
P003 = "project-lead-016-003"
P004 = "project-lead-016-004"

L001 = "lead-016-001"
L002 = "lead-016-002"
L003 = "lead-016-003"
L004 = "lead-016-004"

FIXED_TIMESTAMP = "2026-08-06T00:00:00+00:00"
LATER_TIMESTAMP = "2026-08-07T00:00:00+00:00"

FORBIDDEN_IMPORTS = [
    "import " + "urllib", "import " + "requests",
    "import " + "socket", "import " + "smtplib",
    "import " + "subprocess", "os." + "system",
    "import " + "http.client", "import " + "ftplib",
    "import " + "telnetlib",
]

FORBIDDEN_CALLS = [
    "subprocess." + "run", "subprocess." + "Popen",
    "os." + "system", "os." + "popen", "eval" + "(", "exec" + "(",
]

TOUCHED_SOURCES = [
    "engine/deployment_governance_engine.py",
    "engine/deployment_governance_regression.py",
]

M16_TOKENS = [
    "deployment_governance_engine",
    "deployment-governance",
    "GOVERNANCE VALIDATION ERROR",
    "DEPLOYMENT GOVERNANCE ENGINE IS READ-ONLY",
]

EXPECTED_DECISIONS = {
    "ALLOW", "REQUIRE_APPROVAL", "REQUIRE_REVIEW", "RESTRICT", "BLOCK",
}


def check(name, condition, detail=""):
    label = "PASS" if condition else "FAIL"
    print(f"{name:<70} {label}")
    if detail and not condition:
        print(f"    {detail}")
    return bool(condition)


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True, ensure_ascii=False)
        f.write("\n")


def lead_record(lead_id):
    return {
        "lead_id": lead_id,
        "client": "Fixture Client",
        "loop_id": CURRENT_LOOP,
        "status": "proposal_ready",
    }


def project_record(project_id, lead_id):
    return {
        "project_id": project_id,
        "lead_id": lead_id,
        "client_id": f"client-{project_id}",
        "project_name": "Fixture Dashboard",
        "status": "deployment_approved",
    }


def deployment_record(deployment_id, project_id, status,
                      prepared_at, approved_at="", updated_at=""):
    record = {
        "deployment_id": deployment_id,
        "project_id": project_id,
        "project_name": "Fixture Dashboard",
        "status": status,
        "environment": "test",
        "prepared_at": prepared_at,
        "approved_at": approved_at,
        "updated_at": updated_at,
        "repository": "",
        "deployment_url": "",
        "checks": {
            "qa_passed": True,
            "tasks_completed": True,
        },
        "safety": {
            "external_communication": False,
            "production_deployment": False,
        },
        "notes": "Fixture deployment.",
    }
    if approved_at:
        record["approved_by"] = "Hanif"
    return record


def deployment_audit_record(deployment_id, result, created_at):
    return {
        "audit_id": f"deployment-audit-{deployment_id}",
        "deployment_id": deployment_id,
        "loop_id": CURRENT_LOOP,
        "result": result,
        "event": ("DEPLOYMENT_APPROVED" if result == "APPROVED"
                  else "DEPLOYMENT_ATTEMPT_REJECTED"),
        "source": "deployment_approval_engine",
        "mode": "SIMULATION",
        "simulation": True,
        "external_communication": False,
        "created_at": created_at,
    }


def failure_audit_record(deployment_id, created_at, result="SUCCESS"):
    return {
        "audit_id": f"failure-audit-{deployment_id}",
        "deployment_id": deployment_id,
        "operation_type": "FAILURE_RECORDED",
        "loop_id": CURRENT_LOOP,
        "result": result,
        "source": "deployment_recovery_engine",
        "mode": "SIMULATION",
        "simulation": True,
        "external_communication": False,
        "created_at": created_at,
    }


def rollback_audit_record(deployment_id, created_at, result="SUCCESS"):
    return {
        "audit_id": f"rollback-audit-{deployment_id}",
        "deployment_id": deployment_id,
        "operation_type": "ROLLBACK",
        "loop_id": CURRENT_LOOP,
        "result": result,
        "source": "deployment_recovery_engine",
        "mode": "SIMULATION",
        "simulation": True,
        "external_communication": False,
        "created_at": created_at,
    }


def recovery_record(deployment_id, status, created_at):
    return {
        "recovery_id": f"deployment-recovery-{deployment_id}",
        "deployment_id": deployment_id,
        "loop_id": CURRENT_LOOP,
        "failure_stage": "deployment_execution",
        "failure_reason": "Fixture failure.",
        "recovery_action": "ROLLBACK",
        "status": status,
        "created_at": created_at,
        "recovered_at": "" if status == "FAILED" else created_at,
        "mode": "SIMULATION",
    }


def approval_record(approval_id, lead_id, status, loop_id):
    return {
        "approval_id": approval_id,
        "loop_id": loop_id,
        "lead_id": lead_id,
        "client": "Fixture Client",
        "requested_action": "PREPARE_DEPLOYMENT",
        "proposal_file": "",
        "source_url": "",
        "estimated_value": "",
        "proposal_summary": "Fixture deployment approval.",
        "risk_notes": "TEST MODE. No external communication permitted.",
        "status": status,
        "created_at": FIXED_TIMESTAMP,
        "reviewed_at": FIXED_TIMESTAMP if status == "APPROVED" else "",
        "reviewer": "Hanif",
        "decision_notes": "Fixture approval.",
    }


def state_record(loop_id):
    return {
        "loop_id": loop_id,
        "status": "delivery_approved",
        "stage": "payment_workflow",
        "leads_found": 0,
        "qualified_leads": 0,
        "proposals_generated": 0,
        "proposals_pending_approval": 0,
        "proposals_sent": 0,
        "client_replies": 0,
        "active_projects": 0,
        "completed_projects": 0,
        "revenue": 0,
        "currency": "USD",
        "updated_at": FIXED_TIMESTAMP,
    }


def build_fixture(tmp, specs, dep_audits=(), fail_audits=(),
                  rollback_audits=(), recoveries=(),
                  approval_records=(), loop_id=CURRENT_LOOP):
    shutil.rmtree(tmp, ignore_errors=True)

    leads = tmp / "leads"
    clients = tmp / "clients"
    deployments = tmp / "deployments"
    approvals = tmp / "approvals"
    state = tmp / "state"
    audit = state / "audit"
    recovery = state / "recovery"
    reports = state / "reports"
    state_file = state / "loop-state.json"

    for directory in (leads, clients, deployments, approvals, audit,
                      recovery, reports):
        directory.mkdir(parents=True, exist_ok=True)

    for lead_id in sorted({spec[2] for spec in specs}):
        write_json(leads / f"{lead_id}-fixture-client.json",
                   lead_record(lead_id))

    lead_by_project = {spec[1]: spec[2] for spec in specs}
    for project_id in sorted(lead_by_project):
        write_json(clients / f"{project_id}.json",
                   project_record(project_id, lead_by_project[project_id]))

    for (deployment_id, project_id, _lead_id, status, prepared_at,
         approved_at, updated_at) in specs:
        write_json(deployments / f"{deployment_id}.json",
                   deployment_record(
                       deployment_id, project_id, status, prepared_at,
                       approved_at, updated_at))

    for prefix, records in (
            ("deployment-audit-", dep_audits),
            ("failure-audit-", fail_audits),
            ("rollback-audit-", rollback_audits)):
        for record in records:
            write_json(
                audit / f"{prefix}{record['deployment_id']}.json", record)

    for record in recoveries:
        write_json(
            recovery / f"deployment-recovery-{record['deployment_id']}.json",
            record)

    for record in approval_records:
        write_json(approvals / f"{record['approval_id']}.json", record)

    write_json(state_file, state_record(loop_id))

    return (leads, clients, deployments, approvals, state, audit, recovery,
            reports, state_file)


def patch_modules(tmp):
    for mod in (metrics_mod, monitoring_mod, policy_mod):
        mod.ROOT = tmp
        mod.DEPLOYMENTS = tmp / "deployments"
        mod.LEADS = tmp / "leads"
        mod.CLIENTS = tmp / "clients"
        mod.STATE_FILE = tmp / "state" / "loop-state.json"
        mod.AUDIT_DIR = tmp / "state" / "audit"
        mod.RECOVERY_DIR = tmp / "state" / "recovery"
        mod.REPORTS_DIR = tmp / "state" / "reports"

    governance_mod.ROOT = tmp
    governance_mod.DEPLOYMENTS = tmp / "deployments"
    governance_mod.LEADS = tmp / "leads"
    governance_mod.CLIENTS = tmp / "clients"
    governance_mod.APPROVALS = tmp / "approvals"
    governance_mod.STATE_FILE = tmp / "state" / "loop-state.json"
    governance_mod.AUDIT_DIR = tmp / "state" / "audit"
    governance_mod.RECOVERY_DIR = tmp / "state" / "recovery"
    governance_mod.REPORTS_DIR = tmp / "state" / "reports"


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


def governance_file(tmp):
    return tmp / "state" / "reports" / "deployment-governance.json"


def generate_full(tmp):
    """Drive the real M13 + M14 + M15 engines, then evaluate governance."""
    metrics_mod.generate_report(generated_at=FIXED_TIMESTAMP)
    monitoring_mod.monitor(monitoring_timestamp=FIXED_TIMESTAMP)
    policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP)
    return governance_mod.go(governance_timestamp=FIXED_TIMESTAMP)


def expect_governance_error(action, name, *tokens):
    try:
        action()
        return [check(name, False, "expected a governance validation error")]
    except GovernanceValidationError as exc:
        message = str(exc)
        return [check(
            name,
            all(token in message for token in tokens),
            message.splitlines()[0] if message else "",
        )]
    except Exception as exc:
        return [check(name, False, f"unexpected: {exc}")]


def decision_by_deployment(report_data, deployment_id):
    matches = [
        decision for decision in report_data["deployment_decisions"]
        if decision["deployment_id"] == deployment_id
    ]
    return matches[0] if matches else None


def healthy_specs():
    return [
        (D001, P001, L001, "APPROVED_FOR_DEPLOYMENT",
         "2026-07-01T10:00:00+00:00", "2026-07-01T10:10:00+00:00",
         "2026-07-01T10:10:00+00:00"),
        (D002, P002, L002, "APPROVED_FOR_DEPLOYMENT",
         "2026-07-02T10:00:00+00:00", "2026-07-02T10:10:00+00:00",
         "2026-07-02T10:10:00+00:00"),
    ]


def healthy_audits():
    return [
        deployment_audit_record(D001, "APPROVED",
                                "2026-07-01T10:10:00+00:00"),
        deployment_audit_record(D002, "APPROVED",
                                "2026-07-02T10:10:00+00:00"),
    ]


def repeated_failure_base():
    specs = healthy_specs() + [
        (D003, P003, L003, "FAILED",
         "2026-07-03T10:00:00+00:00", "2026-07-03T10:10:00+00:00",
         "2026-07-04T09:00:00+00:00"),
    ]
    audits = healthy_audits() + [
        deployment_audit_record(D003, "APPROVED",
                                "2026-07-03T10:10:00+00:00"),
    ]
    failures = [
        failure_audit_record(D003, "2026-07-04T09:00:00+00:00"),
    ]
    rollbacks = [
        rollback_audit_record(D003, "2026-07-04T09:00:00+00:00"),
    ]
    return specs, audits, failures, rollbacks


def validate_decision_shape(report_data):
    results = []
    valid = True
    for decision in report_data["deployment_decisions"]:
        for field in ("governance_id", "timestamp", "deployment_id",
                      "loop_id", "policy_ids", "decision", "severity",
                      "reason", "required_actions"):
            if field not in decision:
                valid = False
        if decision.get("decision") not in DECISIONS:
            valid = False
        if decision.get("severity") not in SEVERITIES:
            valid = False
        if decision.get("timestamp") != FIXED_TIMESTAMP:
            valid = False
        if decision.get("loop_id") != CURRENT_LOOP:
            valid = False
        if not isinstance(decision.get("required_actions"), list):
            valid = False
    results.append(check(
        "Every governance decision carries the full deterministic shape",
        valid))
    return results


# ---------------------------------------------------------------------------
# A. HEALTHY DEPLOYMENT GOVERNANCE
# ---------------------------------------------------------------------------

def run_healthy_governance(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — HEALTHY DEPLOYMENT GOVERNANCE")
    print()

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    results = []

    try:
        report_data = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Governance report generates for a healthy system",
                         generated))
    if not generated:
        return results

    report = load_json(governance_file(tmp))

    results.append(check(
        "Governance report carries report_id",
        report.get("report_id") == "deployment-governance"))
    results.append(check("Governance report marks simulation only",
                         report.get("simulation") is True
                         and report.get("mode") == "SIMULATION"
                         and report.get("external_communication") is False))
    results.append(check("Governance version captured",
                         report.get("governance_version") == "1.0"))
    results.append(check("Policy version carried from policy report",
                         report.get("policy_version") == "1.0"))
    results.append(check("Governance timestamp captured",
                         report.get("governance_timestamp")
                         == FIXED_TIMESTAMP))
    results.append(check("Active loop captured",
                         report.get("active_loop") == CURRENT_LOOP))
    results.append(check("Healthy system is GOVERNED",
                         report.get("governance_status") == "GOVERNED"))
    results.append(check("Healthy system allows every deployment",
                         all(
                             decision["decision"] == "ALLOW"
                             for decision in report["deployment_decisions"]
                         )
                         and len(report["deployment_decisions"]) == 2))
    results.append(check("Healthy system blocks no deployments",
                         report.get("blocked_deployments") == []))
    results.append(check("Healthy system restricts no deployments",
                         report.get("restricted_deployments") == []))
    results.append(check("Healthy system has no pending reviews",
                         report.get("pending_reviews") == []))
    results.append(check("Policy summary reflects an unpaused system",
                         report["policy_summary"].get("paused") is False
                         and report["policy_summary"].get("active_policies") == 0))
    results.append(check("Monitoring summary reports zero alerts",
                         report["monitoring_summary"].get("active_alerts") == 0
                         and report["monitoring_summary"].get(
                             "total_deployments") == 2))

    results += validate_decision_shape(report)
    return results


# ---------------------------------------------------------------------------
# B. POLICY COMPLIANCE
# ---------------------------------------------------------------------------

def run_policy_compliance(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — POLICY COMPLIANCE")
    print()

    specs, audits, failures, rollbacks = repeated_failure_base()
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)

    results = []

    try:
        report_data = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Governance runs with a blocked deployment",
                         generated))
    if not generated:
        return results

    d003 = decision_by_deployment(report_data, D003)
    results.append(check(
        "Policy BLOCK_DEPLOYMENT maps to a BLOCK decision",
        d003 is not None and d003["decision"] == "BLOCK"))
    results.append(check(
        "Blocked decision links the blocking policy ids",
        d003 is not None
        and policy_mod.make_policy_id("repeated-failures", D003)
        in d003["policy_ids"]))
    results.append(check(
        "Blocked deployment listed as blocked",
        report_data["blocked_deployments"] == [D003]))
    results.append(check(
        "Governance status is BLOCKED",
        report_data["governance_status"] == "BLOCKED"))
    results.append(check(
        "Compliant deployments remain ALLOW",
        decision_by_deployment(report_data, D001)["decision"] == "ALLOW"
        and decision_by_deployment(report_data, D002)["decision"] == "ALLOW"))

    results += validate_decision_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# C. APPROVAL COMPLIANCE
# ---------------------------------------------------------------------------

def run_approval_compliance(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — APPROVAL COMPLIANCE")
    print()

    results = []

    # C1: two governed successes + two queued deployments awaiting approval.
    specs = healthy_specs() + [
        (D003, P003, L003, "READY_FOR_HANIF_APPROVAL",
         "2026-07-28T10:00:00+00:00", "", "2026-08-01T09:00:00+00:00"),
        (D004, P004, L004, "READY_FOR_HANIF_APPROVAL",
         "2026-07-29T10:00:00+00:00", "", "2026-08-02T09:00:00+00:00"),
    ]
    approvals = [
        approval_record("approval-016-001", L001, "APPROVED", CURRENT_LOOP),
        approval_record("approval-016-002", L002, "APPROVED", CURRENT_LOOP),
    ]

    build_fixture(tmp, specs, dep_audits=healthy_audits(),
                  approval_records=approvals)
    patch_modules(tmp)

    try:
        report_data = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Governance runs with queued deployments",
                         generated))
    if not generated:
        return results

    results.append(check(
        "Governed deployments with APPROVED approvals are ALLOW",
        decision_by_deployment(report_data, D001)["decision"] == "ALLOW"
        and decision_by_deployment(report_data, D002)["decision"] == "ALLOW"))
    results.append(check(
        "Queued deployments require approval",
        decision_by_deployment(report_data, D003)["decision"]
        == "REQUIRE_APPROVAL"
        and decision_by_deployment(report_data, D004)["decision"]
        == "REQUIRE_APPROVAL"))
    results.append(check(
        "Approval requirement carries the OBTAIN_APPROVAL action",
        decision_by_deployment(report_data, D003)["required_actions"]
        == ["OBTAIN_APPROVAL"]))
    results.append(check(
        "Queued deployments are pending reviews",
        report_data["pending_reviews"] == [D003, D004]))
    results.append(check(
        "Governance status is REQUIRES_APPROVAL",
        report_data["governance_status"] == "REQUIRES_APPROVAL"))

    results += validate_decision_shape(report_data)

    # C2: an executed deployment whose lead approval record is not APPROVED.
    specs = healthy_specs() + [
        (D003, P003, L003, "APPROVED_FOR_DEPLOYMENT",
         "2026-07-03T10:00:00+00:00", "2026-07-03T10:10:00+00:00",
         "2026-07-03T10:10:00+00:00"),
    ]
    audits = healthy_audits() + [
        deployment_audit_record(D003, "APPROVED",
                                "2026-07-03T10:10:00+00:00"),
    ]
    approvals = [
        approval_record("approval-016-001", L001, "APPROVED", CURRENT_LOOP),
        approval_record("approval-016-002", L002, "APPROVED", CURRENT_LOOP),
        approval_record("approval-016-003", L003, "PENDING_APPROVAL",
                        CURRENT_LOOP),
    ]

    build_fixture(tmp, specs, dep_audits=audits,
                  approval_records=approvals)
    patch_modules(tmp)

    try:
        report_data = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Governance runs with a pending approval record",
                         generated))
    if not generated:
        return results

    d003 = decision_by_deployment(report_data, D003)
    results.append(check(
        "Non-APPROVED approval record requires review",
        d003 is not None and d003["decision"] == "REQUIRE_REVIEW"
        and "approval record is not APPROVED" in d003["reason"]))
    results.append(check(
        "Governance status is REQUIRES_REVIEW for the approval gap",
        report_data["governance_status"] == "REQUIRES_REVIEW"
        and report_data["pending_reviews"] == [D003]))

    results += validate_decision_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# D. REPEATED FAILURES
# ---------------------------------------------------------------------------

def run_repeated_failures(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — REPEATED FAILURES")
    print()

    specs, audits, failures, rollbacks = repeated_failure_base()
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)

    results = []

    try:
        report_data = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Governance runs with a repeatedly failed deployment",
                         generated))
    if not generated:
        return results

    d003 = decision_by_deployment(report_data, D003)
    results.append(check(
        "Failed deployment is BLOCKED with HOLD_DEPLOYMENT",
        d003 is not None
        and d003["decision"] == "BLOCK"
        and d003["required_actions"] == ["HOLD_DEPLOYMENT"]
        and d003["severity"] == "CRITICAL"))
    results.append(check(
        "Block reason cites the failed status and policy",
        d003 is not None
        and "deployment status FAILED" in d003["reason"]
        and "policy requires BLOCK_DEPLOYMENT" in d003["reason"]))

    results += validate_decision_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# E. EXCESSIVE ROLLBACK
# ---------------------------------------------------------------------------

def run_excessive_rollback(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — EXCESSIVE ROLLBACK")
    print()

    specs = [
        (D001, P001, L001, "READY_FOR_HANIF_APPROVAL",
         "2026-07-01T10:00:00+00:00", "2026-07-01T10:10:00+00:00",
         "2026-08-01T09:00:00+00:00"),
        (D002, P002, L002, "READY_FOR_HANIF_APPROVAL",
         "2026-07-02T10:00:00+00:00", "2026-07-02T10:10:00+00:00",
         "2026-08-02T09:00:00+00:00"),
    ]
    audits = [
        deployment_audit_record(D001, "APPROVED",
                                "2026-07-01T10:10:00+00:00"),
        deployment_audit_record(D002, "APPROVED",
                                "2026-07-02T10:10:00+00:00"),
    ]
    failures = [
        failure_audit_record(D001, "2026-07-03T09:00:00+00:00"),
        failure_audit_record(D002, "2026-07-04T09:00:00+00:00"),
    ]
    rollbacks = [
        rollback_audit_record(D001, "2026-07-03T09:00:00+00:00"),
        rollback_audit_record(D002, "2026-07-04T09:00:00+00:00"),
    ]
    recoveries = [
        recovery_record(D001, "ROLLED_BACK", "2026-07-03T09:00:00+00:00"),
        recovery_record(D002, "ROLLED_BACK", "2026-07-04T09:00:00+00:00"),
    ]

    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks, recoveries=recoveries)
    patch_modules(tmp)

    results = []

    try:
        report_data = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Governance runs with an excessive rollback base",
                         generated))
    if not generated:
        return results

    results.append(check(
        "Excessive rollback restricts every deployment",
        all(
            decision["decision"] == "RESTRICT"
            for decision in report_data["deployment_decisions"]
        )))
    results.append(check(
        "Restricted deployments are listed",
        report_data["restricted_deployments"] == [D001, D002]))
    results.append(check(
        "Restricted decisions carry PAUSE_DEPLOYMENT",
        all(
            decision["required_actions"] == ["PAUSE_DEPLOYMENT"]
            and decision["severity"] == "CRITICAL"
            for decision in report_data["deployment_decisions"]
        )))
    results.append(check(
        "Governance status is RESTRICTED",
        report_data["governance_status"] == "RESTRICTED"))
    results.append(check(
        "Policy summary reflects the paused system",
        report_data["policy_summary"]["paused"] is True))

    results += validate_decision_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# F. EXCESSIVE RECOVERY
# ---------------------------------------------------------------------------

def run_excessive_recovery(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — EXCESSIVE RECOVERY")
    print()

    specs = [
        (D001, P001, L001, "READY_FOR_HANIF_APPROVAL",
         "2026-07-01T10:00:00+00:00", "2026-07-01T10:10:00+00:00",
         "2026-08-01T09:00:00+00:00"),
        (D002, P002, L002, "READY_FOR_HANIF_APPROVAL",
         "2026-07-02T10:00:00+00:00", "2026-07-02T10:10:00+00:00",
         "2026-08-02T09:00:00+00:00"),
    ]
    audits = [
        deployment_audit_record(D001, "APPROVED",
                                "2026-07-01T10:10:00+00:00"),
        deployment_audit_record(D002, "APPROVED",
                                "2026-07-02T10:10:00+00:00"),
    ]
    failures = [
        failure_audit_record(D001, "2026-07-03T09:00:00+00:00"),
        failure_audit_record(D002, "2026-07-04T09:00:00+00:00"),
    ]
    recoveries = [
        recovery_record(D001, "ROLLED_BACK", "2026-07-03T09:00:00+00:00"),
        recovery_record(D002, "ROLLED_BACK", "2026-07-04T09:00:00+00:00"),
    ]

    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  recoveries=recoveries)
    patch_modules(tmp)

    results = []

    try:
        report_data = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Governance runs with an excessive recovery base",
                         generated))
    if not generated:
        return results

    results.append(check(
        "Excessive recovery restricts every deployment",
        all(
            decision["decision"] == "RESTRICT"
            for decision in report_data["deployment_decisions"]
        )))
    results.append(check(
        "Governance status is RESTRICTED for recovery",
        report_data["governance_status"] == "RESTRICTED"
        and report_data["restricted_deployments"] == [D001, D002]))

    results += validate_decision_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# G. UNHEALTHY MONITORING
# ---------------------------------------------------------------------------

def run_unhealthy_monitoring(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — UNHEALTHY MONITORING")
    print()

    specs = [
        (D001, P001, L001, "APPROVED_FOR_DEPLOYMENT",
         "2026-07-01T10:00:00+00:00", "2026-07-01T10:10:00+00:00",
         "2026-07-01T10:10:00+00:00"),
        (D002, P002, L002, "FAILED",
         "2026-07-02T10:00:00+00:00", "2026-07-02T10:10:00+00:00",
         "2026-07-03T09:00:00+00:00"),
        (D003, P003, L003, "FAILED",
         "2026-07-03T10:00:00+00:00", "2026-07-03T10:10:00+00:00",
         "2026-07-04T09:00:00+00:00"),
        (D004, P004, L004, "FAILED",
         "2026-07-05T10:00:00+00:00", "2026-07-05T10:10:00+00:00",
         "2026-07-06T09:00:00+00:00"),
    ]
    audits = [
        deployment_audit_record(D001, "APPROVED",
                                "2026-07-01T10:10:00+00:00"),
        deployment_audit_record(D002, "APPROVED",
                                "2026-07-02T10:10:00+00:00"),
        deployment_audit_record(D003, "APPROVED",
                                "2026-07-03T10:10:00+00:00"),
        deployment_audit_record(D004, "APPROVED",
                                "2026-07-05T10:10:00+00:00"),
    ]
    failures = [
        failure_audit_record(D002, "2026-07-03T09:00:00+00:00"),
        failure_audit_record(D003, "2026-07-04T09:00:00+00:00"),
        failure_audit_record(D004, "2026-07-06T09:00:00+00:00"),
    ]
    recoveries = [
        recovery_record(D002, "FAILED", "2026-07-03T09:00:00+00:00"),
        recovery_record(D003, "FAILED", "2026-07-04T09:00:00+00:00"),
        recovery_record(D004, "FAILED", "2026-07-06T09:00:00+00:00"),
    ]

    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  recoveries=recoveries)
    patch_modules(tmp)

    results = []

    try:
        report_data = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Governance runs with an unhealthy monitoring base",
                         generated))
    if not generated:
        return results

    results.append(check(
        "CRITICAL health is carried into the governance report",
        report_data["policy_summary"]["current_health"] == "CRITICAL"))
    results.append(check(
        "Governed deployment is RESTRICTED while the system is paused",
        decision_by_deployment(report_data, D001)["decision"] == "RESTRICT"))
    results.append(check(
        "Failed deployments are BLOCKED",
        all(
            decision_by_deployment(report_data, deployment_id)["decision"]
            == "BLOCK"
            for deployment_id in (D002, D003, D004)
        )))
    results.append(check(
        "Blocked and restricted deployments are separated",
        report_data["blocked_deployments"] == [D002, D003, D004]
        and report_data["restricted_deployments"] == [D001]))
    results.append(check(
        "Governance status is BLOCKED under CRITICAL health",
        report_data["governance_status"] == "BLOCKED"))

    results += validate_decision_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# H. INVALID POLICY REPORT (+ INVALID METRICS REPORT)
# ---------------------------------------------------------------------------

def run_invalid_policy_report(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — INVALID POLICY REPORT")
    print()

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    results = []

    metrics_mod.generate_report(generated_at=FIXED_TIMESTAMP)
    monitoring_mod.monitor(monitoring_timestamp=FIXED_TIMESTAMP)
    policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP)

    policy_path = tmp / "state" / "reports" / "deployment-policy.json"

    policy_path.unlink()
    results += expect_governance_error(
        lambda: governance_mod.go(governance_timestamp=FIXED_TIMESTAMP),
        "Missing policy report is rejected",
        "GOVERNANCE VALIDATION ERROR",
        "required governance input missing", "policy report")

    policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP)
    policy_path.write_text("not json {", encoding="utf-8")
    results += expect_governance_error(
        lambda: governance_mod.go(governance_timestamp=FIXED_TIMESTAMP),
        "Corrupted policy report is rejected with the category marker",
        "GOVERNANCE VALIDATION ERROR",
        "corrupted policy report",
        "corrupted-policy-report")

    policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP)
    write_json(policy_path, [1, 2, 3])
    results += expect_governance_error(
        lambda: governance_mod.go(governance_timestamp=FIXED_TIMESTAMP),
        "Non-object policy report is rejected",
        "GOVERNANCE VALIDATION ERROR",
        "corrupted policy report",
        "not a JSON object")

    policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP)
    write_json(policy_path, {"active_policies": []})
    results += expect_governance_error(
        lambda: governance_mod.go(governance_timestamp=FIXED_TIMESTAMP),
        "Incomplete policy report is rejected",
        "GOVERNANCE VALIDATION ERROR",
        "policy report missing required field",
        "policy_version")

    metrics_path = tmp / "state" / "reports" / "deployment-health.json"
    metrics_path.write_text("{ broken", encoding="utf-8")
    results += expect_governance_error(
        lambda: governance_mod.go(governance_timestamp=FIXED_TIMESTAMP),
        "Corrupted metrics report is rejected",
        "GOVERNANCE VALIDATION ERROR",
        "corrupted metrics report",
        "corrupted-metrics-report")

    return results


# ---------------------------------------------------------------------------
# I. INVALID MONITORING REPORT
# ---------------------------------------------------------------------------

def run_invalid_monitoring_report(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — INVALID MONITORING REPORT")
    print()

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    results = []

    metrics_mod.generate_report(generated_at=FIXED_TIMESTAMP)
    monitoring_mod.monitor(monitoring_timestamp=FIXED_TIMESTAMP)
    policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP)

    alerts_path = tmp / "state" / "reports" / "deployment-alerts.json"

    alerts_path.unlink()
    results += expect_governance_error(
        lambda: governance_mod.go(governance_timestamp=FIXED_TIMESTAMP),
        "Missing monitoring report is rejected",
        "GOVERNANCE VALIDATION ERROR",
        "required governance input missing", "monitoring report")

    monitoring_mod.monitor(monitoring_timestamp=FIXED_TIMESTAMP)
    alerts_path.write_text("{ broken", encoding="utf-8")
    results += expect_governance_error(
        lambda: governance_mod.go(governance_timestamp=FIXED_TIMESTAMP),
        "Corrupted monitoring report is rejected with the category marker",
        "GOVERNANCE VALIDATION ERROR",
        "corrupted monitoring report",
        "corrupted-monitoring-report")

    monitoring_mod.monitor(monitoring_timestamp=FIXED_TIMESTAMP)
    write_json(alerts_path, [1, 2, 3])
    results += expect_governance_error(
        lambda: governance_mod.go(governance_timestamp=FIXED_TIMESTAMP),
        "Non-object monitoring report is rejected",
        "GOVERNANCE VALIDATION ERROR",
        "corrupted monitoring report",
        "not a JSON object")

    monitoring_mod.monitor(monitoring_timestamp=FIXED_TIMESTAMP)
    write_json(alerts_path, {"active_alerts": []})
    results += expect_governance_error(
        lambda: governance_mod.go(governance_timestamp=FIXED_TIMESTAMP),
        "Incomplete monitoring report is rejected",
        "GOVERNANCE VALIDATION ERROR",
        "monitoring report missing required field",
        "alert_counts")

    return results


# ---------------------------------------------------------------------------
# J. INCONSISTENT PROVENANCE + UNRESOLVABLE REFERENCES + MISSING FIELDS
# ---------------------------------------------------------------------------

def run_invalid_inputs(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — PROVENANCE / REFERENCES / FIELDS")
    print()

    specs, audits, failures, rollbacks = repeated_failure_base()
    results = []

    # Loop provenance: a deployment whose project link disappears.
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)
    generate_full(tmp)
    (tmp / "clients" / f"{P003}.json").unlink()
    results += expect_governance_error(
        lambda: governance_mod.go(governance_timestamp=FIXED_TIMESTAMP),
        "Inconsistent loop provenance is rejected",
        "GOVERNANCE VALIDATION ERROR",
        "loop provenance is inconsistent")

    # Approval record referencing an unknown lead.
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)
    generate_full(tmp)
    write_json(tmp / "approvals" / "approval-unknown.json",
               approval_record(
                   "approval-unknown", "lead-999", "APPROVED",
                   CURRENT_LOOP))
    results += expect_governance_error(
        lambda: governance_mod.go(governance_timestamp=FIXED_TIMESTAMP),
        "Approval record referencing an unknown lead is rejected",
        "GOVERNANCE VALIDATION ERROR",
        "referenced approval record cannot be resolved",
        "unknown lead")

    # Audit record referencing an unknown deployment.
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)
    generate_full(tmp)
    write_json(tmp / "state" / "audit"
               / "failure-audit-deployment-unknown.json",
               failure_audit_record(
                   "deployment-unknown", FIXED_TIMESTAMP))
    results += expect_governance_error(
        lambda: governance_mod.go(governance_timestamp=FIXED_TIMESTAMP),
        "Audit record referencing an unknown deployment is rejected",
        "GOVERNANCE VALIDATION ERROR",
        "referenced deployment record cannot be resolved",
        "unknown deployment")

    # Approval record with a foreign loop.
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)
    generate_full(tmp)
    write_json(tmp / "approvals" / "approval-foreign.json",
               approval_record(
                   "approval-foreign", L003, "APPROVED", 999))
    results += expect_governance_error(
        lambda: governance_mod.go(governance_timestamp=FIXED_TIMESTAMP),
        "Foreign-loop approval record is rejected",
        "GOVERNANCE VALIDATION ERROR",
        "loop provenance is inconsistent")

    # An alert whose loop does not match the active loop.
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)
    generate_full(tmp)
    alerts_path = tmp / "state" / "reports" / "deployment-alerts.json"
    alerts = load_json(alerts_path)
    alerts["active_alerts"][0]["loop_id"] = 999
    write_json(alerts_path, alerts)
    results += expect_governance_error(
        lambda: governance_mod.go(governance_timestamp=FIXED_TIMESTAMP),
        "Alert loop mismatch is rejected as inconsistent inputs",
        "GOVERNANCE VALIDATION ERROR",
        "governance inputs inconsistent")

    # A deployment audit record missing a required field.
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)
    generate_full(tmp)
    audit_path = tmp / "state" / "audit" / f"deployment-audit-{D003}.json"
    audit = load_json(audit_path)
    del audit["result"]
    write_json(audit_path, audit)
    results += expect_governance_error(
        lambda: governance_mod.go(governance_timestamp=FIXED_TIMESTAMP),
        "Audit record missing a required field is rejected",
        "GOVERNANCE VALIDATION ERROR",
        "required field missing",
        "result")

    return results


# ---------------------------------------------------------------------------
# K. DUPLICATE GOVERNANCE IDS
# ---------------------------------------------------------------------------

def run_duplicate_governance_ids(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — DUPLICATE GOVERNANCE IDS")
    print()

    results = []

    first = {"governance_id": "governance-aaaa"}
    second = {"governance_id": "governance-aaaa"}
    third = {"governance_id": "governance-bbbb"}

    results.append(check(
        "Duplicate governance ids are detected",
        duplicate_governance_ids([first, second])
        == ["governance-aaaa"]))
    results.append(check(
        "Unique governance ids pass",
        duplicate_governance_ids([first, third]) == []))
    results.append(check(
        "Governance id derivation is deterministic",
        make_governance_id(D001) == make_governance_id(D001)
        and make_governance_id(D001) != make_governance_id(D002)))

    specs, audits, failures, rollbacks = repeated_failure_base()
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)

    try:
        report_data = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Governance report generates for the id check base",
                         generated))
    if not generated:
        return results

    ids = [decision["governance_id"]
           for decision in report_data["deployment_decisions"]]
    results.append(check(
        "Generated report contains no duplicate governance ids",
        len(ids) == len(set(ids))))
    results.append(check(
        "Every governance id matches its deterministic derivation",
        all(
            decision["governance_id"] == make_governance_id(
                decision["deployment_id"])
            for decision in report_data["deployment_decisions"]
        )))

    return results


# ---------------------------------------------------------------------------
# L. DETERMINISTIC REPORT GENERATION
# ---------------------------------------------------------------------------

def run_determinism(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — DETERMINISTIC GOVERNANCE REPORT")
    print()

    specs, audits, failures, rollbacks = repeated_failure_base()

    results = []

    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)

    try:
        first = generate_full(tmp)
        first_bytes = governance_file(tmp).read_bytes()
        second = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Governance evaluation runs twice without error",
                         generated))
    if not generated:
        return results

    results.append(check(
        "Identical inputs give identical governance decisions",
        first["deployment_decisions"] == second["deployment_decisions"]))
    results.append(check(
        "Governance report file is byte-identical across runs",
        first_bytes == governance_file(tmp).read_bytes()))

    later = governance_mod.go(governance_timestamp=LATER_TIMESTAMP)
    results.append(check(
        "A different timestamp changes the governance timestamp",
        later["governance_timestamp"] == LATER_TIMESTAMP
        and later["governance_timestamp"] != first["governance_timestamp"]))
    results.append(check(
        "Decision timestamps follow the injectable timestamp",
        all(decision["timestamp"] == LATER_TIMESTAMP
            for decision in later["deployment_decisions"])))

    return results


# ---------------------------------------------------------------------------
# M. PROTECTED DATA VERIFICATION
# ---------------------------------------------------------------------------

def run_protected_data(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — PROTECTED DATA VERIFICATION")
    print()

    specs, audits, failures, rollbacks = repeated_failure_base()
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)

    results = []
    metrics_mod.generate_report(generated_at=FIXED_TIMESTAMP)
    monitoring_mod.monitor(monitoring_timestamp=FIXED_TIMESTAMP)
    policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP)

    before = snapshot_tree(tmp)

    try:
        report_data = governance_mod.go(governance_timestamp=FIXED_TIMESTAMP)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check(
        "Governance evaluation completes for the isolation base",
        generated))
    if not generated:
        return results

    after = snapshot_tree(tmp)

    added = set(after) - set(before)
    results.append(check(
        "Governance evaluation only adds the governance report",
        added == {"state/reports/deployment-governance.json"}))

    results.append(check(
        "No source data changed during governance evaluation",
        all(
            before[key] == after[key]
            for key in set(before) & set(after)
        )))

    return results


# ---------------------------------------------------------------------------
# N. ISOLATED TEMP FIXTURES + READ-ONLY ENGINE
# ---------------------------------------------------------------------------

def run_isolation(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — ISOLATED TEMP FIXTURES")
    print()

    specs, audits, failures, rollbacks = repeated_failure_base()
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)

    results = []

    try:
        report_data = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Governance report generates for the isolation base",
                         generated))
    if not generated:
        return results

    engine = governance_mod
    results.append(check(
        "Governance report written inside the temp tree",
        str(governance_file(tmp)).startswith(str(tmp.resolve()))))
    results.append(check(
        "Governance engine paths all patched inside the temp tree",
        str(engine.ROOT).startswith(str(tmp.resolve()))
        and str(engine.DEPLOYMENTS).startswith(str(tmp.resolve()))
        and str(engine.LEADS).startswith(str(tmp.resolve()))
        and str(engine.CLIENTS).startswith(str(tmp.resolve()))
        and str(engine.APPROVALS).startswith(str(tmp.resolve()))
        and str(engine.AUDIT_DIR).startswith(str(tmp.resolve()))
        and str(engine.RECOVERY_DIR).startswith(str(tmp.resolve()))
        and str(engine.REPORTS_DIR).startswith(str(tmp.resolve()))))
    results.append(check(
        "SIMULATION_ONLY remains enabled",
        engine.SIMULATION_ONLY is True))

    return results


# ---------------------------------------------------------------------------
# O. STATIC SAFETY SCAN
# ---------------------------------------------------------------------------

def run_static_scan():
    print()
    print("🏢 3M SOFTWARE HOUSE — STATIC SAFETY SCAN")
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

    governance_source = (ROOT / "engine" /
                         "deployment_governance_engine.py").read_text(
                             encoding="utf-8")

    results.append(check(
        "Engine carries the read-only guard token",
        "DEPLOYMENT GOVERNANCE ENGINE IS READ-ONLY" in governance_source))
    results.append(check(
        "Engine never writes to deployment source directories",
        "save(DEPLOYMENTS" not in governance_source
        and "save(AUDIT_DIR" not in governance_source
        and "save(RECOVERY_DIR" not in governance_source
        and "save(STATE_FILE" not in governance_source))
    results.append(check(
        "Engine carries the full decision vocabulary",
        "DECISIONS" in governance_source
        and all(decision in governance_source
                for decision in EXPECTED_DECISIONS)))
    results.append(check(
        "Engine carries governance version and report identity",
        "GOVERNANCE_VERSION" in governance_source
        and "deployment-governance.json" in governance_source))
    results.append(check(
        "Engine surfaces structured validation errors",
        "GOVERNANCE VALIDATION ERROR" in governance_source
        and "GovernanceValidationError" in governance_source))
    results.append(check(
        "Engine governance report path is deterministic",
        "deployment-governance.json" in governance_source
        and "sort_keys=True" in governance_source))

    loop_source = (ROOT / "engine" / "loop.py").read_text(
        encoding="utf-8")
    loop_tokens = [
        token for token in M16_TOKENS
        if token in loop_source
    ]
    results.append(check(
        "engine/loop.py carries no Milestone-16 token",
        not loop_tokens,
        f"found={loop_tokens}"))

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
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT GOVERNANCE")
    print("   GOVERNANCE REGRESSION (ISOLATED)")
    print()

    all_results = []
    live_before = snapshot_live()

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        all_results += run_healthy_governance(tmp_path)
        all_results += run_policy_compliance(tmp_path)
        all_results += run_approval_compliance(tmp_path)
        all_results += run_repeated_failures(tmp_path)
        all_results += run_excessive_rollback(tmp_path)
        all_results += run_excessive_recovery(tmp_path)
        all_results += run_unhealthy_monitoring(tmp_path)
        all_results += run_invalid_policy_report(tmp_path)
        all_results += run_invalid_monitoring_report(tmp_path)
        all_results += run_invalid_inputs(tmp_path)
        all_results += run_duplicate_governance_ids(tmp_path)
        all_results += run_determinism(tmp_path)
        all_results += run_protected_data(tmp_path)
        all_results += run_isolation(tmp_path)

    all_results += run_static_scan()

    live_after = snapshot_live()
    all_results.append(check(
        "Live repo data untouched by entire regression",
        live_after == live_before))

    print()
    print("📊 DEPLOYMENT GOVERNANCE REGRESSION RESULT")

    if all(all_results):
        print("✅ OVERALL: PASS")
        print()
        print("Governance decisions are computed deterministically from the")
        print("  M15 policy report, M14 monitoring report, M13 metrics")
        print("  report, deployment audits, recovery records and approval")
        print("  records, one decision per deployment.")
        print("Decisions are advisory only: no deployment, approval, audit")
        print("  or recovery data is ever modified; the engine's only write")
        print("  is the deterministic governance report.")
        print("Validation rejects invalid policy/monitoring/metrics reports,")
        print("  duplicate governance ids, missing required fields, loop")
        print("  provenance inconsistencies and unresolvable references")
        print("  with structured errors.")
        print("No new lifecycle stages; engine/loop.py unchanged.")
        print("All tests ran against isolated temp fixtures.")
        print("Live repo data was not read or written by the engine.")
        return 0

    failed = sum(1 for result in all_results if not result)
    print(f"❌ OVERALL: FAIL ({failed} failed checks)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
