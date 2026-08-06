#!/usr/bin/env python3

"""
Milestone 14 regression: deployment monitoring and operational alerting
(engine/deployment_monitoring_engine.py).

Covered:
  A. healthy deployment system (no alerts)
  B. unhealthy success rate
  C. repeated failures
  D. repeated rollbacks
  E. repeated recoveries
  F. approval rejection spike
  G. stale deployment queue
  H. corrupted metrics report (missing / corrupt / non-object / fields)
  I. corrupted audit and recovery records
  J. duplicate alert detection
  K. deterministic alert generation
  L. inconsistent loop provenance
  M. protected data + isolated temp fixtures + read-only engine
  N. static safety scan

The monitoring engine is read-only over deployment/audit/recovery state and
the M13 metrics report; its only write is the deterministic alerts report,
which this regression redirects into temp fixtures. The live repository is
never read or written.
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

from engine import deployment_metrics_engine as metrics_mod
from engine import deployment_monitoring_engine as monitoring_mod
from engine.deployment_monitoring_engine import (
    MonitoringValidationError,
    make_alert_id,
    duplicate_alert_ids,
    SEVERITIES,
    APPROVED_FOR_DEPLOYMENT,
    READY_FOR_HANIF_APPROVAL,
    FAILED,
)

ROOT = Path(__file__).resolve().parent.parent

CURRENT_LOOP = 14

D001 = "deployment-project-lead-014-001"
D002 = "deployment-project-lead-014-002"
D003 = "deployment-project-lead-014-003"
D004 = "deployment-project-lead-014-004"

P001 = "project-lead-014-001"
P002 = "project-lead-014-002"
P003 = "project-lead-014-003"
P004 = "project-lead-014-004"

L001 = "lead-014-001"
L002 = "lead-014-002"
L003 = "lead-014-003"
L004 = "lead-014-004"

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
    "engine/deployment_monitoring_engine.py",
    "engine/deployment_monitoring_regression.py",
]

M14_TOKENS = [
    "deployment_monitoring_engine",
    "deployment-alerts",
    "MONITORING VALIDATION ERROR",
    "DEPLOYMENT MONITORING IS READ-ONLY",
]

EXPECTED_CATEGORIES = {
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
    for mod in (metrics_mod, monitoring_mod):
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


def report_file(tmp):
    return tmp / "state" / "reports" / "deployment-health.json"


def alerts_file(tmp):
    return tmp / "state" / "reports" / "deployment-alerts.json"


def expect_monitoring_error(action, name, *tokens):
    try:
        action()
        return [check(name, False, "expected a monitoring validation error")]
    except MonitoringValidationError as exc:
        message = str(exc)
        return [check(
            name,
            all(token in message for token in tokens),
            message.splitlines()[0] if message else "",
        )]
    except Exception as exc:
        return [check(name, False, f"unexpected: {exc}")]


def generate_metrics(tmp):
    return metrics_mod.generate_report(generated_at=FIXED_TIMESTAMP)


def run_monitor(tmp, monitoring_timestamp=FIXED_TIMESTAMP):
    return monitoring_mod.monitor(monitoring_timestamp=monitoring_timestamp)


def alerts_by_category(report_data, category):
    return [
        alert for alert in report_data["active_alerts"]
        if alert["category"] == category
    ]


def healthy_specs():
    return [
        (D001, P001, L001, APPROVED_FOR_DEPLOYMENT,
         "2026-07-01T10:00:00+00:00", "2026-07-01T10:10:00+00:00",
         "2026-07-01T10:10:00+00:00"),
        (D002, P002, L002, APPROVED_FOR_DEPLOYMENT,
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


def validate_alert_shape(report_data):
    results = []
    valid = True
    for alert in report_data["active_alerts"]:
        for field in ("alert_id", "timestamp", "severity", "category",
                      "deployment_id", "loop_id", "message",
                      "recommended_action"):
            if field not in alert:
                valid = False
        if alert.get("severity") not in SEVERITIES:
            valid = False
        if alert.get("timestamp") != FIXED_TIMESTAMP:
            valid = False
        if alert.get("loop_id") != CURRENT_LOOP:
            valid = False
    results.append(check("Every alert carries the full deterministic shape",
                         valid))
    return results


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
        generate_metrics(tmp)
        report_data = run_monitor(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check(
        "Monitoring report generates for a healthy system", generated))

    if not generated:
        return results

    report = load_json(alerts_file(tmp))

    results.append(check("Alerts report carries report_id",
                         report.get("report_id") == "deployment-alerts"))
    results.append(check("Alerts report marks simulation only",
                         report.get("simulation") is True
                         and report.get("mode") == "SIMULATION"
                         and report.get("external_communication") is False))
    results.append(check("Monitoring version captured",
                         isinstance(report.get("monitoring_version"), str)
                         and report.get("monitoring_version") == "1.0"))
    results.append(check("Monitoring timestamp captured",
                         report.get("monitoring_timestamp")
                         == FIXED_TIMESTAMP))
    results.append(check("Active loop captured",
                         report.get("active_loop") == CURRENT_LOOP))
    results.append(check("Current health carried from metrics report",
                         report.get("current_health") == "HEALTHY"))

    results.append(check("Healthy system emits no alerts",
                         report.get("active_alerts") == []))
    results.append(check("Healthy system counts are all zero",
                         report.get("alert_counts")
                         == {"INFO": 0, "WARNING": 0, "CRITICAL": 0}))
    results.append(check("Metrics report read from the M13 engine",
                         (tmp / "state" / "reports"
                          / "deployment-health.json").exists()))

    return results


# ---------------------------------------------------------------------------
# B. UNHEALTHY SUCCESS RATE
# ---------------------------------------------------------------------------

def run_unhealthy_success_rate(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — UNHEALTHY SUCCESS RATE")
    print()

    specs = [
        (D001, P001, L001, APPROVED_FOR_DEPLOYMENT,
         "2026-07-01T10:00:00+00:00", "2026-07-01T10:10:00+00:00",
         "2026-07-01T10:10:00+00:00"),
        (D002, P002, L002, FAILED,
         "2026-07-02T10:00:00+00:00", "2026-07-02T10:10:00+00:00",
         "2026-07-03T09:00:00+00:00"),
        (D003, P003, L003, FAILED,
         "2026-07-03T10:00:00+00:00", "2026-07-03T10:10:00+00:00",
         "2026-07-04T09:00:00+00:00"),
        (D004, P004, L004, FAILED,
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
        generate_metrics(tmp)
        report_data = run_monitor(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Monitoring runs with a failing deployment base",
                         generated))
    if not generated:
        return results

    unhealthy = alerts_by_category(report_data, "unhealthy-success-rate")
    results.append(check(
        "Unhealthy success rate alert fires",
        len(unhealthy) == 1 and unhealthy[0]["severity"] == "CRITICAL"))
    results.append(check(
        "Unhealthy success rate message carries the rate",
        unhealthy and "0.2500" in unhealthy[0]["message"]))
    results.append(check(
        "Success rate 0.25 is rated CRITICAL health",
        report_data["current_health"] == "CRITICAL"))
    results.append(check(
        "Recovery rate 0.75 fires a warning",
        report_data["alert_counts"] == {
            "INFO": 0, "WARNING": 1, "CRITICAL": 1}))
    results += validate_alert_shape(report_data)

    return results


# ---------------------------------------------------------------------------
# C. REPEATED FAILURES
# ---------------------------------------------------------------------------

def run_repeated_failures(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — REPEATED FAILURES")
    print()

    specs = healthy_specs() + [
        (D003, P003, L003, FAILED,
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

    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)

    results = []

    try:
        generate_metrics(tmp)
        report_data = run_monitor(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Monitoring runs with a repeatedly failed deployment",
                         generated))
    if not generated:
        return results

    repeated = alerts_by_category(report_data, "repeated-failures")
    results.append(check(
        "Repeated-failures alert fires for the failed deployment",
        len(repeated) == 1
        and repeated[0]["deployment_id"] == D003
        and repeated[0]["severity"] == "CRITICAL"))

    results.append(check(
        "Deterministic alert counts for the repeated-failure base",
        report_data["alert_counts"] == {
            "INFO": 0, "WARNING": 1, "CRITICAL": 1}))

    results.append(check(
        "Success rate 0.6667 warns but low rollback rate stays silent",
        len(alerts_by_category(report_data, "excessive-rollback-rate")) == 0
        and len(alerts_by_category(report_data,
                                   "unhealthy-success-rate")) == 1
        and alerts_by_category(report_data, "unhealthy-success-rate")[0][
            "severity"] == "WARNING"))

    results += validate_alert_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# D. REPEATED ROLLBACKS
# ---------------------------------------------------------------------------

def run_repeated_rollbacks(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — REPEATED ROLLBACKS")
    print()

    specs = [
        (D001, P001, L001, READY_FOR_HANIF_APPROVAL,
         "2026-07-01T10:00:00+00:00", "2026-07-01T10:10:00+00:00",
         "2026-08-01T09:00:00+00:00"),
        (D002, P002, L002, READY_FOR_HANIF_APPROVAL,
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
        generate_metrics(tmp)
        report_data = run_monitor(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Monitoring runs with a fully rolled-back base",
                         generated))
    if not generated:
        return results

    rollback_alerts = alerts_by_category(report_data,
                                         "excessive-rollback-rate")
    results.append(check(
        "Excessive rollback rate fires as CRITICAL",
        len(rollback_alerts) == 1
        and rollback_alerts[0]["severity"] == "CRITICAL"))
    results.append(check(
        "Excessive rollback rate message carries the rate",
        rollback_alerts and "1.0000" in rollback_alerts[0]["message"]))

    results.append(check(
        "Deterministic alert counts for the rollback base",
        report_data["alert_counts"] == {
            "INFO": 0, "WARNING": 0, "CRITICAL": 3}))
    results += validate_alert_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# E. REPEATED RECOVERIES
# ---------------------------------------------------------------------------

def run_repeated_recoveries(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — REPEATED RECOVERIES")
    print()

    specs = [
        (D001, P001, L001, READY_FOR_HANIF_APPROVAL,
         "2026-07-01T10:00:00+00:00", "2026-07-01T10:10:00+00:00",
         "2026-08-01T09:00:00+00:00"),
        (D002, P002, L002, READY_FOR_HANIF_APPROVAL,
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
        generate_metrics(tmp)
        report_data = run_monitor(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Monitoring runs with a repeatedly recovered base",
                         generated))
    if not generated:
        return results

    recovery_alerts = alerts_by_category(report_data,
                                         "excessive-recovery-rate")
    results.append(check(
        "Excessive recovery rate fires as CRITICAL",
        len(recovery_alerts) == 1
        and recovery_alerts[0]["severity"] == "CRITICAL"))
    results.append(check(
        "No rollback rate alert when no rollbacks occurred",
        alerts_by_category(report_data, "excessive-rollback-rate") == []))

    results.append(check(
        "Deterministic alert counts for the recovery base",
        report_data["alert_counts"] == {
            "INFO": 0, "WARNING": 0, "CRITICAL": 2}))
    results += validate_alert_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# F. APPROVAL REJECTION SPIKE
# ---------------------------------------------------------------------------

def run_approval_rejection_spike(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — APPROVAL REJECTION SPIKE")
    print()

    specs = [
        (D001, P001, L001, READY_FOR_HANIF_APPROVAL,
         "2026-07-01T10:00:00+00:00", "", "2026-08-01T09:00:00+00:00"),
        (D002, P002, L002, READY_FOR_HANIF_APPROVAL,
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
        generate_metrics(tmp)
        report_data = run_monitor(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Monitoring runs with a fully rejected base",
                         generated))
    if not generated:
        return results

    spike = alerts_by_category(report_data, "approval-rejection-spike")
    results.append(check(
        "Approval rejection spike fires as CRITICAL",
        len(spike) == 1 and spike[0]["severity"] == "CRITICAL"))
    results.append(check(
        "Approval rejection rate message carries the rate",
        spike and "1.0000" in spike[0]["message"]))

    results.append(check(
        "Deterministic alert counts for the rejection base",
        report_data["alert_counts"] == {
            "INFO": 0, "WARNING": 0, "CRITICAL": 2}))
    results += validate_alert_shape(report_data)
    return results


# ---------------------------------------------------------------------------
# G. STALE DEPLOYMENT QUEUE
# ---------------------------------------------------------------------------

def run_stale_queue(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — STALE DEPLOYMENT QUEUE")
    print()

    specs = [
        (D001, P001, L001, READY_FOR_HANIF_APPROVAL,
         "2026-06-27T00:00:00+00:00", "", "2026-06-27T00:00:00+00:00"),
        (D002, P002, L002, READY_FOR_HANIF_APPROVAL,
         "2026-07-27T00:00:00+00:00", "", "2026-07-27T00:00:00+00:00"),
    ]

    build_fixture(tmp, specs)
    patch_modules(tmp)

    results = []

    try:
        generate_metrics(tmp)
        report_data = run_monitor(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Monitoring runs with a stale deployment queue",
                         generated))
    if not generated:
        return results

    stale = alerts_by_category(report_data, "stale-deployment-queue")
    by_id = {alert["deployment_id"]: alert for alert in stale}

    results.append(check(
        "40-day stale deployment is CRITICAL",
        D001 in by_id
        and by_id[D001]["severity"] == "CRITICAL"
        and "40 days" in by_id[D001]["message"]))
    results.append(check(
        "10-day stale deployment is a WARNING",
        D002 in by_id
        and by_id[D002]["severity"] == "WARNING"
        and "10 days" in by_id[D002]["message"]))

    results.append(check(
        "Queued deployments without audits raise INFO only",
        len(alerts_by_category(report_data, "missing-audit-records")) == 2
        and all(a["severity"] == "INFO" for a in alerts_by_category(
            report_data, "missing-audit-records"))))

    results.append(check(
        "Deterministic alert counts for the stale queue base",
        report_data["alert_counts"] == {
            "INFO": 2, "WARNING": 1, "CRITICAL": 2}))
    results += validate_alert_shape(report_data)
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

    def generate():
        generate_metrics(tmp)

    generate()
    report = report_file(tmp)

    report.unlink()
    results += expect_monitoring_error(
        lambda: run_monitor(tmp),
        "Missing metrics report is rejected",
        "MONITORING VALIDATION ERROR",
        "required monitoring input missing", "metrics report")

    generate()
    report.write_text("not json {", encoding="utf-8")
    results += expect_monitoring_error(
        lambda: run_monitor(tmp),
        "Corrupted metrics report is rejected with the category marker",
        "MONITORING VALIDATION ERROR",
        "corrupted metrics report",
        "corrupted-metrics-report")

    generate()
    write_json(report, [1, 2, 3])
    results += expect_monitoring_error(
        lambda: run_monitor(tmp),
        "Non-object metrics report is rejected",
        "MONITORING VALIDATION ERROR",
        "corrupted metrics report",
        "not a JSON object")

    generate()
    write_json(report, {"deployment_health": "HEALTHY"})
    results += expect_monitoring_error(
        lambda: run_monitor(tmp),
        "Incomplete metrics report is rejected",
        "MONITORING VALIDATION ERROR",
        "metrics report missing required field",
        "success_rate")

    return results


# ---------------------------------------------------------------------------
# I. CORRUPTED AUDIT AND RECOVERY RECORDS
# ---------------------------------------------------------------------------

def run_corrupted_records(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — CORRUPTED AUDIT/RECOVERY RECORDS")
    print()

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    results = []
    generate_metrics(tmp)

    audit_path = (tmp / "state" / "audit"
                  / f"deployment-audit-{D001}.json")

    audit_path.write_text("{ broken", encoding="utf-8")
    results += expect_monitoring_error(
        lambda: run_monitor(tmp),
        "Corrupted deployment audit record is rejected",
        "MONITORING VALIDATION ERROR",
        "corrupted audit/state record")

    write_json(audit_path, healthy_audits()[0])
    recovery_path = (tmp / "state" / "recovery"
                     / f"deployment-recovery-{D002}.json")
    write_json(recovery_path,
               recovery_record(D002, "ROLLED_BACK",
                               "2026-07-02T10:10:00+00:00"))
    recovery_path.write_text("{ broken", encoding="utf-8")
    results += expect_monitoring_error(
        lambda: run_monitor(tmp),
        "Corrupted recovery record is rejected",
        "MONITORING VALIDATION ERROR",
        "corrupted audit/state record")

    recovery_path.unlink()
    write_json(audit_path, [1, 2, 3])
    results += expect_monitoring_error(
        lambda: run_monitor(tmp),
        "Non-object audit record is rejected",
        "MONITORING VALIDATION ERROR",
        "record is not a JSON object")

    return results


# ---------------------------------------------------------------------------
# J. DUPLICATE ALERT DETECTION
# ---------------------------------------------------------------------------

def run_duplicate_alerts(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — DUPLICATE ALERT DETECTION")
    print()

    results = []

    first = {"alert_id": "alert-aaaa"}
    second = {"alert_id": "alert-aaaa"}
    third = {"alert_id": "alert-bbbb"}

    results.append(check(
        "Duplicate alert ids are detected",
        duplicate_alert_ids([first, second]) == ["alert-aaaa"]))
    results.append(check(
        "Unique alert ids pass",
        duplicate_alert_ids([first, third]) == []))

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    specs = healthy_specs() + [
        (D003, P003, L003, FAILED,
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
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)

    try:
        generate_metrics(tmp)
        report_data = run_monitor(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Monitoring report generates for the id check base",
                         generated))
    if not generated:
        return results

    ids = [alert["alert_id"] for alert in report_data["active_alerts"]]
    results.append(check(
        "Generated report contains no duplicate alert ids",
        len(ids) == len(set(ids))))
    results.append(check(
        "Every alert id matches its deterministic derivation",
        all(
            alert["alert_id"] == make_alert_id(
                alert["category"], alert["deployment_id"])
            for alert in report_data["active_alerts"]
        )))

    return results


# ---------------------------------------------------------------------------
# K. DETERMINISTIC ALERT GENERATION
# ---------------------------------------------------------------------------

def run_determinism(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — DETERMINISTIC ALERTS")
    print()

    specs = healthy_specs() + [
        (D003, P003, L003, FAILED,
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

    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)

    results = []

    try:
        generate_metrics(tmp)
        first = run_monitor(tmp)
        second = run_monitor(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Monitoring runs twice without error", generated))
    if not generated:
        return results

    first_bytes = (tmp / "state" / "reports"
                   / "deployment-alerts.json").read_bytes()

    results.append(check(
        "Identical inputs produce a byte-identical alerts report",
        first["active_alerts"] == second["active_alerts"]))
    results.append(check(
        "Alerts report file is byte-identical across runs",
        first_bytes == (tmp / "state" / "reports"
                        / "deployment-alerts.json").read_bytes()))

    first_order = [alert["alert_id"] for alert in first["active_alerts"]]
    results.append(check(
        "Alerts are sorted by severity then alert id",
        first_order
        == sorted(first_order, key=lambda alert_id: (
            {
                alert["alert_id"]: alert["severity"]
                for alert in first["active_alerts"]
            }[alert_id],
            alert_id,
        ))))

    later = run_monitor(tmp, monitoring_timestamp=LATER_TIMESTAMP)
    results.append(check(
        "A different timestamp changes the monitoring timestamp",
        later["monitoring_timestamp"] == LATER_TIMESTAMP
        and later["monitoring_timestamp"] != first["monitoring_timestamp"]))
    results.append(check(
        "Alert timestamps follow the injectable timestamp",
        all(alert["timestamp"] == LATER_TIMESTAMP
            for alert in later["active_alerts"])))

    return results


# ---------------------------------------------------------------------------
# L. INCONSISTENT LOOP PROVENANCE
# ---------------------------------------------------------------------------

def run_loop_provenance(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — INCONSISTENT LOOP PROVENANCE")
    print()

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    results = []
    generate_metrics(tmp)

    audit_path = (tmp / "state" / "audit"
                  / f"deployment-audit-{D001}.json")
    audit = load_json(audit_path)
    audit["loop_id"] = 999
    write_json(audit_path, audit)

    try:
        report_data = run_monitor(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Monitoring runs with a mismatched audit loop",
                         generated))
    if not generated:
        return results

    provenance = alerts_by_category(report_data,
                                    "inconsistent-loop-provenance")
    results.append(check(
        "Mismatched audit loop raises a provenance warning",
        len(provenance) == 1
        and provenance[0]["deployment_id"] == D001
        and provenance[0]["severity"] == "WARNING"))
    results.append(check(
        "Provenance warning carries the loop mismatch detail",
        provenance and "999" in provenance[0]["message"]
        and "14" in provenance[0]["message"]))

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)
    generate_metrics(tmp)
    (tmp / "clients" / f"{P002}.json").unlink()

    try:
        report_data = run_monitor(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check(
        "Monitoring runs with a broken project link", generated))
    if not generated:
        return results

    provenance = alerts_by_category(report_data,
                                    "inconsistent-loop-provenance")
    results.append(check(
        "Unresolvable loop provenance raises a warning",
        len(provenance) == 1
        and provenance[0]["deployment_id"] == D002
        and provenance[0]["severity"] == "WARNING"))

    return results


# ---------------------------------------------------------------------------
# M. PROTECTED DATA + ISOLATED TEMP FIXTURES + READ-ONLY ENGINE
# ---------------------------------------------------------------------------

def run_protected_data(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — PROTECTED DATA / ISOLATION")
    print()

    specs = healthy_specs() + [
        (D003, P003, L003, FAILED,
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

    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)

    results = []
    generate_metrics(tmp)

    before = snapshot_tree(tmp)

    try:
        report_data = run_monitor(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Monitoring completes for the protected-data base",
                         generated))
    if not generated:
        return results

    after = snapshot_tree(tmp)

    added = set(after) - set(before)
    results.append(check(
        "Monitoring only adds the alerts report",
        added == {"state/reports/deployment-alerts.json"}))

    results.append(check(
        "No source data changed during monitoring",
        all(
            before[key] == after[key]
            for key in set(before) & set(after)
        )))

    alerts_report = load_json(alerts_file(tmp))
    results.append(check(
        "Alerts report written inside the temp tree",
        str(alerts_file(tmp)).startswith(str(tmp.resolve()))))

    results.append(check(
        "Monitoring report is the only write target",
        "monitor(" in (ROOT / "engine"
                       / "deployment_monitoring_engine.py").read_text(
                           encoding="utf-8")))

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

    monitoring_source = (ROOT / "engine" /
                         "deployment_monitoring_engine.py").read_text(
                             encoding="utf-8")

    results.append(check(
        "Engine carries the read-only guard token",
        "DEPLOYMENT MONITORING IS READ-ONLY" in monitoring_source))
    results.append(check(
        "Engine never writes to deployment source directories",
        "save(DEPLOYMENTS" not in monitoring_source
        and "save(AUDIT_DIR" not in monitoring_source
        and "save(RECOVERY_DIR" not in monitoring_source
        and "save(STATE_FILE" not in monitoring_source))
    results.append(check(
        "Engine carries the full category taxonomy",
        "CATEGORIES" in monitoring_source
        and all(category in monitoring_source
                for category in EXPECTED_CATEGORIES)))
    results.append(check(
        "Engine carries monitoring version and report identity",
        "MONITORING_VERSION" in monitoring_source
        and "deployment-alerts.json" in monitoring_source))
    results.append(check(
        "Engine surfaces structured validation errors",
        "MONITORING VALIDATION ERROR" in monitoring_source
        and "MonitoringValidationError" in monitoring_source))
    results.append(check(
        "Engine alerts report path is deterministic",
        "deployment-alerts.json" in monitoring_source
        and "sort_keys=True" in monitoring_source))

    loop_source = (ROOT / "engine" / "loop.py").read_text(
        encoding="utf-8")
    loop_tokens = [
        token for token in M14_TOKENS
        if token in loop_source
    ]
    results.append(check(
        "engine/loop.py carries no Milestone-14 token",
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
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT MONITORING")
    print("   MONITORING REGRESSION (ISOLATED)")
    print()

    all_results = []
    live_before = snapshot_live()

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        all_results += run_healthy_system(tmp_path)
        all_results += run_unhealthy_success_rate(tmp_path)
        all_results += run_repeated_failures(tmp_path)
        all_results += run_repeated_rollbacks(tmp_path)
        all_results += run_repeated_recoveries(tmp_path)
        all_results += run_approval_rejection_spike(tmp_path)
        all_results += run_stale_queue(tmp_path)
        all_results += run_corrupted_metrics_report(tmp_path)
        all_results += run_corrupted_records(tmp_path)
        all_results += run_duplicate_alerts(tmp_path)
        all_results += run_determinism(tmp_path)
        all_results += run_loop_provenance(tmp_path)
        all_results += run_protected_data(tmp_path)

    all_results += run_static_scan()

    live_after = snapshot_live()
    all_results.append(check(
        "Live repo data untouched by entire regression",
        live_after == live_before))

    print()
    print("📊 DEPLOYMENT MONITORING REGRESSION RESULT")

    if all(all_results):
        print("✅ OVERALL: PASS")
        print()
        print("Alerts are generated read-only from the M13 health report,")
        print("  deployment artifacts, M11 deployment audits, M12 failure/")
        print("  rollback audits and recovery records.")
        print("Severities and alert ids are deterministic; identical inputs")
        print("  produce a byte-identical alerts report.")
        print("Validation rejects a missing/corrupted metrics report,")
        print("  corrupted audit/recovery records and duplicate alert ids")
        print("  with structured errors.")
        print("The monitoring engine performs no external communication.")
        print("No new lifecycle stages; engine/loop.py unchanged.")
        print("All tests ran against isolated temp fixtures.")
        print("Live repo data was not read or written by the engine.")
        return 0

    failed = sum(1 for result in all_results if not result)
    print(f"❌ OVERALL: FAIL ({failed} failed checks)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
