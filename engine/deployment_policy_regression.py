#!/usr/bin/env python3

"""
Milestone 15 regression: deployment policy automation and auto-remediation
(engine/deployment_policy_engine.py).

Covered:
  A. healthy deployment system (no policies, no actions)
  B. repeated deployment failures (BLOCK_DEPLOYMENT)
  C. rollback threshold exceeded (PAUSE_DEPLOYMENTS)
  D. recovery threshold exceeded (PAUSE_DEPLOYMENTS)
  E. approval rejection spike (REQUIRE_APPROVAL)
  F. unhealthy deployment health (PAUSE_DEPLOYMENTS)
  G. stale deployment queue (NOTIFY / REQUIRE_APPROVAL / NONE)
  H. corrupted metrics report
  I. corrupted alert report
  J. missing required fields + inconsistent monitoring inputs
  K. duplicate policy detection
  L. deterministic report generation
  M. protected data + isolated temp fixtures + read-only engine
  N. static safety scan

The regression drives the real M13 metrics engine and the real M14
monitoring engine (paths patched into isolated temp fixtures) to generate
deployment-health.json and deployment-alerts.json, then runs the M15
policy engine over them. The policy engine is read-only: its only write is
state/reports/deployment-policy.json inside the temp fixtures. The live
repository is never read or written.
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

from engine import deployment_metrics_engine as metrics_mod
from engine import deployment_monitoring_engine as monitoring_mod
from engine import deployment_policy_engine as policy_mod
from engine.deployment_policy_engine import (
    PolicyValidationError,
    make_policy_id,
    duplicate_policy_ids,
    ACTIONS,
    SEVERITIES,
)

ROOT = Path(__file__).resolve().parent.parent

CURRENT_LOOP = 15

D001 = "deployment-project-lead-015-001"
D002 = "deployment-project-lead-015-002"
D003 = "deployment-project-lead-015-003"
D004 = "deployment-project-lead-015-004"

P001 = "project-lead-015-001"
P002 = "project-lead-015-002"
P003 = "project-lead-015-003"
P004 = "project-lead-015-004"

L001 = "lead-015-001"
L002 = "lead-015-002"
L003 = "lead-015-003"
L004 = "lead-015-004"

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
    "engine/deployment_policy_engine.py",
    "engine/deployment_policy_regression.py",
]

M15_TOKENS = [
    "deployment_policy_engine",
    "deployment-policy",
    "POLICY VALIDATION ERROR",
    "DEPLOYMENT POLICY ENGINE IS READ-ONLY",
]

EXPECTED_POLICIES = {
    "repeated-failures",
    "excessive-rollback-rate",
    "excessive-recovery-rate",
    "approval-rejection-spike",
    "unhealthy-success-rate",
    "stale-deployment-queue",
    "missing-audit-records",
    "inconsistent-loop-provenance",
    "corrupted-metrics-report",
}

EXPECTED_ACTIONS = {
    "NONE", "NOTIFY", "REQUIRE_APPROVAL", "PAUSE_DEPLOYMENTS",
    "REQUIRE_REVIEW", "BLOCK_DEPLOYMENT",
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
                  rollback_audits=(), recoveries=(), loop_id=CURRENT_LOOP):
    shutil.rmtree(tmp, ignore_errors=True)

    leads = tmp / "leads"
    clients = tmp / "clients"
    deployments = tmp / "deployments"
    state = tmp / "state"
    audit = state / "audit"
    recovery = state / "recovery"
    reports = state / "reports"
    state_file = state / "loop-state.json"

    for directory in (leads, clients, deployments, audit, recovery,
                      reports):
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

    write_json(state_file, state_record(loop_id))

    return (leads, clients, deployments, state, audit, recovery, reports,
            state_file)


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


def policy_file(tmp):
    return tmp / "state" / "reports" / "deployment-policy.json"


def generate_full(tmp):
    """Drive the real M13 + M14 engines, then evaluate M15 policies."""
    metrics_mod.generate_report(generated_at=FIXED_TIMESTAMP)
    monitoring_mod.monitor(monitoring_timestamp=FIXED_TIMESTAMP)
    return policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP)


def expect_policy_error(action, name, *tokens):
    try:
        action()
        return [check(name, False, "expected a policy validation error")]
    except PolicyValidationError as exc:
        message = str(exc)
        return [check(
            name,
            all(token in message for token in tokens),
            message.splitlines()[0] if message else "",
        )]
    except Exception as exc:
        return [check(name, False, f"unexpected: {exc}")]


def policies_by_category(report_data, category):
    return [
        entry for entry in report_data["active_policies"]
        if entry["category"] == category
    ]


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


def validate_policy_shape(report_data):
    results = []
    valid = True
    for entry in report_data["active_policies"]:
        for field in ("policy_id", "timestamp", "triggering_alert",
                      "category", "severity", "deployment_id", "loop_id",
                      "action", "reason", "recommended_resolution"):
            if field not in entry:
                valid = False
        if entry.get("action") not in ACTIONS:
            valid = False
        if entry.get("severity") not in SEVERITIES:
            valid = False
        if entry.get("timestamp") != FIXED_TIMESTAMP:
            valid = False
        if entry.get("loop_id") != CURRENT_LOOP:
            valid = False
    results.append(check(
        "Every policy action carries the full deterministic shape",
        valid))
    return results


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


# ---------------------------------------------------------------------------
# A. HEALTHY DEPLOYMENT SYSTEM
# ---------------------------------------------------------------------------

def run_healthy_system(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — HEALTHY DEPLOYMENT SYSTEM")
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

    results.append(check(
        "Policy report generates for a healthy system", generated))
    if not generated:
        return results

    report = load_json(policy_file(tmp))

    results.append(check("Policy report carries report_id",
                         report.get("report_id") == "deployment-policy"))
    results.append(check("Policy report marks simulation only",
                         report.get("simulation") is True
                         and report.get("mode") == "SIMULATION"
                         and report.get("external_communication") is False))
    results.append(check("Policy version captured",
                         report.get("policy_version") == "1.0"))
    results.append(check("Monitoring version carried from alerts report",
                         report.get("monitoring_version") == "1.0"))
    results.append(check("Policy timestamp captured",
                         report.get("policy_timestamp") == FIXED_TIMESTAMP))
    results.append(check("Active loop captured",
                         report.get("active_loop") == CURRENT_LOOP))
    results.append(check("Current health carried from metrics report",
                         report.get("current_health") == "HEALTHY"))
    results.append(check("Healthy system emits no policies",
                         report.get("active_policies") == []))
    results.append(check("Healthy system recommends no actions",
                         report.get("recommended_actions") == []))
    results.append(check("Healthy system is not paused",
                         report.get("paused") is False))
    results.append(check("Healthy system blocks no deployments",
                         report.get("blocked_deployments") == []))

    return results


# ---------------------------------------------------------------------------
# B. REPEATED DEPLOYMENT FAILURES
# ---------------------------------------------------------------------------

def run_repeated_failures(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — REPEATED DEPLOYMENT FAILURES")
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

    results.append(check(
        "Policy evaluation runs with a repeatedly failed deployment",
        generated))
    if not generated:
        return results

    repeated = policies_by_category(report_data, "repeated-failures")
    results.append(check(
        "Repeated failures policy blocks the failed deployment",
        len(repeated) == 1
        and repeated[0]["deployment_id"] == D003
        and repeated[0]["action"] == "BLOCK_DEPLOYMENT"))
    results.append(check(
        "Blocked deployments list carries the failed deployment",
        report_data["blocked_deployments"] == [D003]))
    results.append(check(
        "Repeated failures policy links its triggering alert",
        repeated and repeated[0]["triggering_alert"]
        == monitoring_mod.make_alert_id("repeated-failures", D003)))
    results.append(check(
        "Unhealthy success rate 0.6667 warns for review",
        len(policies_by_category(report_data,
                                 "unhealthy-success-rate")) == 1
        and policies_by_category(report_data,
                                 "unhealthy-success-rate")[0]["action"]
        == "REQUIRE_REVIEW"))
    results.append(check(
        "Recommended actions are deterministic and sorted",
        report_data["recommended_actions"]
        == ["BLOCK_DEPLOYMENT", "REQUIRE_REVIEW"]))
    results.append(check(
        "System is not paused for a blocked deployment",
        report_data["paused"] is False))

    results += validate_policy_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# C. ROLLBACK THRESHOLD EXCEEDED
# ---------------------------------------------------------------------------

def run_rollback_threshold(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — ROLLBACK THRESHOLD EXCEEDED")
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

    results.append(check("Policy evaluation runs with a rolled-back base",
                         generated))
    if not generated:
        return results

    rollback_policies = policies_by_category(report_data,
                                             "excessive-rollback-rate")
    results.append(check(
        "Excessive rollback rate pauses deployments",
        len(rollback_policies) == 1
        and rollback_policies[0]["action"] == "PAUSE_DEPLOYMENTS"))
    results.append(check(
        "All CRITICAL rate policies pause deployments",
        report_data["paused"] is True
        and all(entry["action"] == "PAUSE_DEPLOYMENTS"
                for entry in report_data["active_policies"])))
    results.append(check(
        "Rolled-back base blocks no deployments",
        report_data["blocked_deployments"] == []))
    results.append(check(
        "Recommended actions collapse to the pause action",
        report_data["recommended_actions"] == ["PAUSE_DEPLOYMENTS"]))

    results += validate_policy_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# D. RECOVERY THRESHOLD EXCEEDED
# ---------------------------------------------------------------------------

def run_recovery_threshold(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — RECOVERY THRESHOLD EXCEEDED")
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

    results.append(check("Policy evaluation runs with a recovered base",
                         generated))
    if not generated:
        return results

    recovery_policies = policies_by_category(report_data,
                                             "excessive-recovery-rate")
    results.append(check(
        "Excessive recovery rate pauses deployments",
        len(recovery_policies) == 1
        and recovery_policies[0]["action"] == "PAUSE_DEPLOYMENTS"))
    results.append(check(
        "No rollback policy when no rollbacks occurred",
        policies_by_category(report_data, "excessive-rollback-rate") == []))
    results.append(check(
        "Recovery base pauses deployments",
        report_data["paused"] is True
        and all(entry["action"] == "PAUSE_DEPLOYMENTS"
                for entry in report_data["active_policies"])))

    results += validate_policy_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# E. APPROVAL REJECTION SPIKE
# ---------------------------------------------------------------------------

def run_approval_rejection_spike(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — APPROVAL REJECTION SPIKE")
    print()

    specs = [
        (D001, P001, L001, "READY_FOR_HANIF_APPROVAL",
         "2026-07-01T10:00:00+00:00", "", "2026-08-01T09:00:00+00:00"),
        (D002, P002, L002, "READY_FOR_HANIF_APPROVAL",
         "2026-07-02T10:00:00+00:00", "", "2026-08-02T09:00:00+00:00"),
    ]
    audits = [
        deployment_audit_record(D001, "REJECTED",
                                "2026-07-04T10:00:00+00:00"),
        deployment_audit_record(D002, "REJECTED",
                                "2026-07-05T10:00:00+00:00"),
    ]

    build_fixture(tmp, specs, dep_audits=audits)
    patch_modules(tmp)

    results = []

    try:
        report_data = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Policy evaluation runs with a fully rejected base",
                         generated))
    if not generated:
        return results

    spike = policies_by_category(report_data, "approval-rejection-spike")
    results.append(check(
        "Approval rejection spike requires approval",
        len(spike) == 1
        and spike[0]["action"] == "REQUIRE_APPROVAL"))
    results.append(check(
        "Rejection spike reason carries the rejection rate",
        spike and "1.0000" in spike[0]["reason"]))
    results.append(check(
        "Rejection base pauses deployments",
        report_data["paused"] is True))
    results.append(check(
        "Recommended actions for the rejection base",
        report_data["recommended_actions"]
        == ["PAUSE_DEPLOYMENTS", "REQUIRE_APPROVAL"]))

    results += validate_policy_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# F. UNHEALTHY DEPLOYMENT HEALTH
# ---------------------------------------------------------------------------

def run_unhealthy_health(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — UNHEALTHY DEPLOYMENT HEALTH")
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

    results.append(check("Policy evaluation runs with a failing base",
                         generated))
    if not generated:
        return results

    results.append(check(
        "CRITICAL health is carried into the policy report",
        report_data["current_health"] == "CRITICAL"))
    unhealthy = policies_by_category(report_data, "unhealthy-success-rate")
    results.append(check(
        "Unhealthy success rate 0.25 pauses deployments",
        len(unhealthy) == 1
        and unhealthy[0]["action"] == "PAUSE_DEPLOYMENTS"))
    results.append(check(
        "Recovery rate 0.75 warns for review",
        len(policies_by_category(report_data,
                                 "excessive-recovery-rate")) == 1
        and policies_by_category(report_data,
                                 "excessive-recovery-rate")[0]["action"]
        == "REQUIRE_REVIEW"))
    results.append(check(
        "Recommended actions for the unhealthy base",
        report_data["recommended_actions"]
        == ["PAUSE_DEPLOYMENTS", "REQUIRE_REVIEW"]))
    results.append(check(
        "Unhealthy base pauses deployments",
        report_data["paused"] is True))

    results += validate_policy_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# G. STALE DEPLOYMENT QUEUE
# ---------------------------------------------------------------------------

def run_stale_queue(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — STALE DEPLOYMENT QUEUE")
    print()

    specs = [
        (D001, P001, L001, "READY_FOR_HANIF_APPROVAL",
         "2026-06-27T00:00:00+00:00", "", "2026-06-27T00:00:00+00:00"),
        (D002, P002, L002, "READY_FOR_HANIF_APPROVAL",
         "2026-07-27T00:00:00+00:00", "", "2026-07-27T00:00:00+00:00"),
    ]

    build_fixture(tmp, specs)
    patch_modules(tmp)

    results = []

    try:
        report_data = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Policy evaluation runs with a stale queue",
                         generated))
    if not generated:
        return results

    stale = policies_by_category(report_data, "stale-deployment-queue")
    by_id = {entry["deployment_id"]: entry for entry in stale}

    results.append(check(
        "40-day stale deployment requires approval",
        D001 in by_id
        and by_id[D001]["action"] == "REQUIRE_APPROVAL"
        and "40 days" in by_id[D001]["reason"]))
    results.append(check(
        "10-day stale deployment notifies",
        D002 in by_id
        and by_id[D002]["action"] == "NOTIFY"
        and "10 days" in by_id[D002]["reason"]))

    results.append(check(
        "Queued deployments without audits resolve to NONE",
        len(policies_by_category(report_data, "missing-audit-records")) == 2
        and all(entry["action"] == "NONE"
                for entry in policies_by_category(
                    report_data, "missing-audit-records"))))

    results.append(check(
        "Stale queue base pauses deployments",
        report_data["paused"] is True))
    results.append(check(
        "Stale queue base blocks no deployments",
        report_data["blocked_deployments"] == []))
    results.append(check(
        "Recommended actions cover every action class used",
        report_data["recommended_actions"]
        == ["NONE", "NOTIFY", "PAUSE_DEPLOYMENTS", "REQUIRE_APPROVAL"]))

    results += validate_policy_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# H. CORRUPTED METRICS REPORT
# ---------------------------------------------------------------------------

def run_corrupted_metrics_report(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — CORRUPTED METRICS REPORT")
    print()

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    results = []

    metrics_mod.generate_report(generated_at=FIXED_TIMESTAMP)
    monitoring_mod.monitor(monitoring_timestamp=FIXED_TIMESTAMP)

    report = tmp / "state" / "reports" / "deployment-health.json"

    report.unlink()
    results += expect_policy_error(
        lambda: policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP),
        "Missing metrics report is rejected",
        "POLICY VALIDATION ERROR",
        "required monitoring input missing", "metrics report")

    metrics_mod.generate_report(generated_at=FIXED_TIMESTAMP)
    report.write_text("not json {", encoding="utf-8")
    results += expect_policy_error(
        lambda: policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP),
        "Corrupted metrics report is rejected with the category marker",
        "POLICY VALIDATION ERROR",
        "corrupted metrics report",
        "corrupted-metrics-report",
        "BLOCK_DEPLOYMENT")

    metrics_mod.generate_report(generated_at=FIXED_TIMESTAMP)
    write_json(report, [1, 2, 3])
    results += expect_policy_error(
        lambda: policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP),
        "Non-object metrics report is rejected",
        "POLICY VALIDATION ERROR",
        "corrupted metrics report",
        "not a JSON object")

    metrics_mod.generate_report(generated_at=FIXED_TIMESTAMP)
    write_json(report, {"deployment_health": "HEALTHY"})
    results += expect_policy_error(
        lambda: policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP),
        "Incomplete metrics report is rejected",
        "POLICY VALIDATION ERROR",
        "metrics report missing required field",
        "success_rate")

    return results


# ---------------------------------------------------------------------------
# I. CORRUPTED ALERT REPORT
# ---------------------------------------------------------------------------

def run_corrupted_alerts_report(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — CORRUPTED ALERT REPORT")
    print()

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    results = []

    metrics_mod.generate_report(generated_at=FIXED_TIMESTAMP)
    monitoring_mod.monitor(monitoring_timestamp=FIXED_TIMESTAMP)

    report = tmp / "state" / "reports" / "deployment-alerts.json"

    report.unlink()
    results += expect_policy_error(
        lambda: policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP),
        "Missing alerts report is rejected",
        "POLICY VALIDATION ERROR",
        "required monitoring input missing", "alerts report")

    monitoring_mod.monitor(monitoring_timestamp=FIXED_TIMESTAMP)
    report.write_text("{ broken", encoding="utf-8")
    results += expect_policy_error(
        lambda: policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP),
        "Corrupted alerts report is rejected with the category marker",
        "POLICY VALIDATION ERROR",
        "corrupted alerts report",
        "corrupted-alert-report",
        "BLOCK_DEPLOYMENT")

    monitoring_mod.monitor(monitoring_timestamp=FIXED_TIMESTAMP)
    write_json(report, [1, 2, 3])
    results += expect_policy_error(
        lambda: policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP),
        "Non-object alerts report is rejected",
        "POLICY VALIDATION ERROR",
        "corrupted alerts report",
        "not a JSON object")

    monitoring_mod.monitor(monitoring_timestamp=FIXED_TIMESTAMP)
    write_json(report, {"active_alerts": []})
    results += expect_policy_error(
        lambda: policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP),
        "Incomplete alerts report is rejected",
        "POLICY VALIDATION ERROR",
        "alerts report missing required field",
        "monitoring_version")

    return results


# ---------------------------------------------------------------------------
# J. MISSING FIELDS + INCONSISTENT MONITORING INPUTS
# ---------------------------------------------------------------------------

def run_missing_and_inconsistent(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING FIELDS / INCONSISTENT INPUTS")
    print()

    specs, audits, failures, rollbacks = repeated_failure_base()

    results = []

    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)
    generate_full(tmp)

    alerts_report_path = tmp / "state" / "reports" / "deployment-alerts.json"

    alerts = load_json(alerts_report_path)
    alerts["active_loop"] = 999
    write_json(alerts_report_path, alerts)
    results += expect_policy_error(
        lambda: policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP),
        "Alerts/metrics active loop disagreement is rejected",
        "POLICY VALIDATION ERROR",
        "monitoring inputs inconsistent",
        "active loop")

    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)
    generate_full(tmp)

    alerts = load_json(alerts_report_path)
    alerts["active_alerts"][0]["loop_id"] = 999
    write_json(alerts_report_path, alerts)
    results += expect_policy_error(
        lambda: policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP),
        "Alert loop mismatch is rejected",
        "POLICY VALIDATION ERROR",
        "monitoring inputs inconsistent",
        "does not match the active loop")

    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)
    generate_full(tmp)

    alerts = load_json(alerts_report_path)
    alerts["current_health"] = "HEALTHY"
    write_json(alerts_report_path, alerts)
    results += expect_policy_error(
        lambda: policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP),
        "Alerts/metrics health disagreement is rejected",
        "POLICY VALIDATION ERROR",
        "monitoring inputs inconsistent",
        "current health")

    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)
    generate_full(tmp)

    alerts = load_json(alerts_report_path)
    del alerts["active_alerts"][0]["message"]
    write_json(alerts_report_path, alerts)
    results += expect_policy_error(
        lambda: policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP),
        "Alert missing required field is rejected",
        "POLICY VALIDATION ERROR",
        "alert missing required field",
        "message")

    return results


# ---------------------------------------------------------------------------
# K. DUPLICATE POLICY DETECTION
# ---------------------------------------------------------------------------

def run_duplicate_policies(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — DUPLICATE POLICY DETECTION")
    print()

    results = []

    first = {"policy_id": "policy-aaaa"}
    second = {"policy_id": "policy-aaaa"}
    third = {"policy_id": "policy-bbbb"}

    results.append(check(
        "Duplicate policy ids are detected",
        duplicate_policy_ids([first, second]) == ["policy-aaaa"]))
    results.append(check(
        "Unique policy ids pass",
        duplicate_policy_ids([first, third]) == []))
    results.append(check(
        "Policy id derivation is deterministic",
        make_policy_id("repeated-failures", "x")
        == make_policy_id("repeated-failures", "x")
        and make_policy_id("repeated-failures", "x")
        != make_policy_id("repeated-failures", "y")
        and make_policy_id("repeated-failures", "x")
        != make_policy_id("unhealthy-success-rate", "x")))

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

    results.append(check("Policy report generates for the id check base",
                         generated))
    if not generated:
        return results

    ids = [entry["policy_id"] for entry in report_data["active_policies"]]
    results.append(check(
        "Generated report contains no duplicate policy ids",
        len(ids) == len(set(ids))))
    results.append(check(
        "Every policy id matches its deterministic derivation",
        all(
            entry["policy_id"] == make_policy_id(
                entry["category"], entry["deployment_id"])
            for entry in report_data["active_policies"]
        )))

    return results


# ---------------------------------------------------------------------------
# L. DETERMINISTIC REPORT GENERATION
# ---------------------------------------------------------------------------

def run_determinism(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — DETERMINISTIC POLICY REPORT")
    print()

    specs, audits, failures, rollbacks = repeated_failure_base()

    results = []

    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)

    try:
        first = generate_full(tmp)
        first_bytes = policy_file(tmp).read_bytes()
        second = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Policy evaluation runs twice without error",
                         generated))
    if not generated:
        return results

    results.append(check(
        "Identical inputs give identical policy entries",
        first["active_policies"] == second["active_policies"]))
    results.append(check(
        "Policy report file is byte-identical across runs",
        first_bytes == policy_file(tmp).read_bytes()))

    later = policy_mod.evaluate(policy_timestamp=LATER_TIMESTAMP)
    results.append(check(
        "A different timestamp changes the policy timestamp",
        later["policy_timestamp"] == LATER_TIMESTAMP
        and later["policy_timestamp"] != first["policy_timestamp"]))
    results.append(check(
        "Action timestamps follow the injectable timestamp",
        all(entry["timestamp"] == LATER_TIMESTAMP
            for entry in later["active_policies"])))

    return results


# ---------------------------------------------------------------------------
# M. PROTECTED DATA + ISOLATED TEMP FIXTURES + READ-ONLY ENGINE
# ---------------------------------------------------------------------------

def run_protected_data(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — PROTECTED DATA / ISOLATION")
    print()

    specs, audits, failures, rollbacks = repeated_failure_base()
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)

    results = []
    metrics_mod.generate_report(generated_at=FIXED_TIMESTAMP)
    monitoring_mod.monitor(monitoring_timestamp=FIXED_TIMESTAMP)

    before = snapshot_tree(tmp)

    try:
        report_data = policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Policy evaluation completes for the isolation base",
                         generated))
    if not generated:
        return results

    after = snapshot_tree(tmp)

    added = set(after) - set(before)
    results.append(check(
        "Policy evaluation only adds the policy report",
        added == {"state/reports/deployment-policy.json"}))

    results.append(check(
        "No source data changed during policy evaluation",
        all(
            before[key] == after[key]
            for key in set(before) & set(after)
        )))

    results.append(check(
        "Policy report written inside the temp tree",
        str(policy_file(tmp)).startswith(str(tmp.resolve()))))

    engine = policy_mod
    results.append(check(
        "Policy engine paths all patched inside the temp tree",
        str(engine.ROOT).startswith(str(tmp.resolve()))
        and str(engine.DEPLOYMENTS).startswith(str(tmp.resolve()))
        and str(engine.AUDIT_DIR).startswith(str(tmp.resolve()))
        and str(engine.RECOVERY_DIR).startswith(str(tmp.resolve()))
        and str(engine.REPORTS_DIR).startswith(str(tmp.resolve()))))

    results.append(check(
        "SIMULATION_ONLY remains enabled",
        engine.SIMULATION_ONLY is True))

    return results


# ---------------------------------------------------------------------------
# N. STATIC SAFETY SCAN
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

    policy_source = (ROOT / "engine" /
                     "deployment_policy_engine.py").read_text(
                         encoding="utf-8")

    results.append(check(
        "Engine carries the read-only guard token",
        "DEPLOYMENT POLICY ENGINE IS READ-ONLY" in policy_source))
    results.append(check(
        "Engine never writes to deployment source directories",
        "save(DEPLOYMENTS" not in policy_source
        and "save(AUDIT_DIR" not in policy_source
        and "save(RECOVERY_DIR" not in policy_source
        and "save(STATE_FILE" not in policy_source))
    results.append(check(
        "Engine carries the full policy taxonomy",
        "POLICIES" in policy_source
        and all(category in policy_source
                for category in EXPECTED_POLICIES)))
    results.append(check(
        "Engine carries the full action vocabulary",
        "ACTIONS" in policy_source
        and all(action in policy_source
                for action in EXPECTED_ACTIONS)))
    results.append(check(
        "Engine carries policy version and report identity",
        "POLICY_VERSION" in policy_source
        and "deployment-policy.json" in policy_source))
    results.append(check(
        "Engine surfaces structured validation errors",
        "POLICY VALIDATION ERROR" in policy_source
        and "PolicyValidationError" in policy_source))
    results.append(check(
        "Engine policy report path is deterministic",
        "deployment-policy.json" in policy_source
        and "sort_keys=True" in policy_source))

    loop_source = (ROOT / "engine" / "loop.py").read_text(
        encoding="utf-8")
    loop_tokens = [
        token for token in M15_TOKENS
        if token in loop_source
    ]
    results.append(check(
        "engine/loop.py carries no Milestone-15 token",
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
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT POLICY AUTOMATION")
    print("   POLICY REGRESSION (ISOLATED)")
    print()

    all_results = []
    live_before = snapshot_live()

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        all_results += run_healthy_system(tmp_path)
        all_results += run_repeated_failures(tmp_path)
        all_results += run_rollback_threshold(tmp_path)
        all_results += run_recovery_threshold(tmp_path)
        all_results += run_approval_rejection_spike(tmp_path)
        all_results += run_unhealthy_health(tmp_path)
        all_results += run_stale_queue(tmp_path)
        all_results += run_corrupted_metrics_report(tmp_path)
        all_results += run_corrupted_alerts_report(tmp_path)
        all_results += run_missing_and_inconsistent(tmp_path)
        all_results += run_duplicate_policies(tmp_path)
        all_results += run_determinism(tmp_path)
        all_results += run_protected_data(tmp_path)

    all_results += run_static_scan()

    live_after = snapshot_live()
    all_results.append(check(
        "Live repo data untouched by entire regression",
        live_after == live_before))

    print()
    print("📊 DEPLOYMENT POLICY AUTOMATION REGRESSION RESULT")

    if all(all_results):
        print("✅ OVERALL: PASS")
        print()
        print("Policies are evaluated deterministically from the M13 health")
        print("  report and the M14 alerts report, one remediation action")
        print("  per active alert.")
        print("Actions are advisory only: no deployment, approval, audit")
        print("  or recovery data is ever modified; the engine's only write")
        print("  is the deterministic policy report.")
        print("Validation rejects invalid/corrupted metrics and alerts")
        print("  reports, duplicate policy ids, missing required fields and")
        print("  inconsistent monitoring inputs with structured errors.")
        print("No new lifecycle stages; engine/loop.py unchanged.")
        print("All tests ran against isolated temp fixtures.")
        print("Live repo data was not read or written by the engine.")
        return 0

    failed = sum(1 for result in all_results if not result)
    print(f"❌ OVERALL: FAIL ({failed} failed checks)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
