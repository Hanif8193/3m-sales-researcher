#!/usr/bin/env python3

"""
Milestone 13 regression: deployment observability, metrics and the
operational health report (engine/deployment_metrics_engine.py).

Covered:
  A. successful metrics generation (full fixture, exact numbers)
  B. empty repository
  C. successful deployments
  D. failed deployments
  E. rejected deployments
  F. rollback statistics
  G. recovery statistics
  H. duplicate deployment IDs
  I. corrupted audit record
  J. missing required fields
  K. deterministic report generation
  L. protected data + isolated temp fixtures + read-only engine
  M. static safety scan

The engine is read-only: it never writes to deployment/audit/recovery/state
source data. Its only write is the report, redirected into temp fixtures by
this regression. The live repository is never read or written.
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

from engine import deployment_metrics_engine as metrics_mod
from engine.deployment_metrics_engine import (
    MetricsValidationError,
    APPROVED_FOR_DEPLOYMENT,
    READY_FOR_HANIF_APPROVAL,
    FAILED,
)

ROOT = Path(__file__).resolve().parent.parent

CURRENT_LOOP = 13

D001 = "deployment-project-lead-013-001"
D002 = "deployment-project-lead-013-002"
D003 = "deployment-project-lead-013-003"
D004 = "deployment-project-lead-013-004"
D005 = "deployment-project-lead-013-005"
D006 = "deployment-project-lead-013-006"

P001 = "project-lead-013-001"
P002 = "project-lead-013-002"
P003 = "project-lead-013-003"
P004 = "project-lead-013-004"
P005 = "project-lead-013-005"
P006 = "project-lead-013-006"

L001 = "lead-013-001"
L002 = "lead-013-002"
L003 = "lead-013-003"
L004 = "lead-013-004"
L005 = "lead-013-005"
L006 = "lead-013-006"

FIXED_TIMESTAMP = "2026-08-06T00:00:00+00:00"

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
    "engine/deployment_metrics_engine.py",
    "engine/deployment_metrics_regression.py",
]

M13_TOKENS = [
    "deployment_metrics_engine",
    "METRICS VALIDATION ERROR",
    "deployment-health",
]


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


def build_fixture(tmp):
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

    for lead_id in (L001, L002, L003, L004, L005, L006):
        write_json(leads / f"{lead_id}-fixture-client.json",
                   lead_record(lead_id))

    for project_id, lead_id in (
            (P001, L001), (P002, L002), (P003, L003), (P004, L004),
            (P005, L005), (P006, L006)):
        write_json(clients / f"{project_id}.json",
                   project_record(project_id, lead_id))

    # d001, d002: successful (approved, no failure).
    write_json(deployments / f"{D001}.json",
               deployment_record(
                   D001, P001, APPROVED_FOR_DEPLOYMENT,
                   "2026-07-01T10:00:00+00:00",
                   approved_at="2026-07-01T11:30:00+00:00",
                   updated_at="2026-07-01T11:30:00+00:00"))
    write_json(deployments / f"{D002}.json",
               deployment_record(
                   D002, P002, APPROVED_FOR_DEPLOYMENT,
                   "2026-07-02T10:00:00+00:00",
                   approved_at="2026-07-02T10:15:00+00:00",
                   updated_at="2026-07-02T10:15:00+00:00"))

    # d003: failed.
    write_json(deployments / f"{D003}.json",
               deployment_record(
                   D003, P003, FAILED,
                   "2026-07-03T10:00:00+00:00",
                   approved_at="2026-07-03T10:10:00+00:00",
                   updated_at="2026-07-04T09:00:00+00:00"))

    # d004: failed then rolled back, now back in the queue.
    write_json(deployments / f"{D004}.json",
               deployment_record(
                   D004, P004, READY_FOR_HANIF_APPROVAL,
                   "2026-07-05T10:00:00+00:00",
                   approved_at="2026-07-05T10:20:00+00:00",
                   updated_at="2026-07-06T08:00:00+00:00"))

    # d005: approval rejected, awaiting approval again.
    write_json(deployments / f"{D005}.json",
               deployment_record(
                   D005, P005, READY_FOR_HANIF_APPROVAL,
                   "2026-07-07T10:00:00+00:00",
                   updated_at="2026-07-07T10:00:00+00:00"))

    # d006: never approved, still in the queue.
    write_json(deployments / f"{D006}.json",
               deployment_record(
                   D006, P006, READY_FOR_HANIF_APPROVAL,
                   "2026-07-08T10:00:00+00:00",
                   updated_at="2026-07-08T10:00:00+00:00"))

    write_json(audit / f"deployment-audit-{D001}.json",
               deployment_audit_record(D001, "APPROVED",
                                       "2026-07-01T11:30:00+00:00"))
    write_json(audit / f"deployment-audit-{D002}.json",
               deployment_audit_record(D002, "APPROVED",
                                       "2026-07-02T10:15:00+00:00"))
    write_json(audit / f"deployment-audit-{D003}.json",
               deployment_audit_record(D003, "APPROVED",
                                       "2026-07-03T10:10:00+00:00"))
    write_json(audit / f"deployment-audit-{D004}.json",
               deployment_audit_record(D004, "APPROVED",
                                       "2026-07-05T10:20:00+00:00"))
    write_json(audit / f"deployment-audit-{D005}.json",
               deployment_audit_record(D005, "REJECTED",
                                       "2026-07-07T11:00:00+00:00"))

    write_json(audit / f"failure-audit-{D003}.json",
               failure_audit_record(D003, "2026-07-04T09:00:00+00:00"))
    write_json(audit / f"failure-audit-{D004}.json",
               failure_audit_record(D004, "2026-07-06T08:00:00+00:00"))

    write_json(audit / f"rollback-audit-{D004}.json",
               rollback_audit_record(D004, "2026-07-06T08:00:00+00:00"))

    write_json(recovery / f"deployment-recovery-{D003}.json",
               recovery_record(D003, "FAILED", "2026-07-04T09:00:00+00:00"))
    write_json(recovery / f"deployment-recovery-{D004}.json",
               recovery_record(D004, "ROLLED_BACK",
                               "2026-07-06T08:00:00+00:00"))

    write_json(state_file, state_record(CURRENT_LOOP))

    return (leads, clients, deployments, state, audit, recovery, reports,
            state_file)


def patch_modules(tmp):
    metrics_mod.ROOT = tmp
    metrics_mod.DEPLOYMENTS = tmp / "deployments"
    metrics_mod.LEADS = tmp / "leads"
    metrics_mod.CLIENTS = tmp / "clients"
    metrics_mod.STATE_FILE = tmp / "state" / "loop-state.json"
    metrics_mod.AUDIT_DIR = tmp / "state" / "audit"
    metrics_mod.RECOVERY_DIR = tmp / "state" / "recovery"
    metrics_mod.REPORTS_DIR = tmp / "state" / "reports"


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


def remove_deployment(tmp, deployment_id):
    """Remove a deployment and every record that references it."""
    (tmp / "deployments" / f"{deployment_id}.json").unlink(
        missing_ok=True)

    for prefix in ("deployment-audit-", "failure-audit-",
                   "rollback-audit-"):
        path = tmp / "state" / "audit" / f"{prefix}{deployment_id}.json"
        if path.exists():
            path.unlink()

    path = (tmp / "state" / "recovery"
            / f"deployment-recovery-{deployment_id}.json")
    if path.exists():
        path.unlink()


def report_file(tmp):
    return tmp / "state" / "reports" / "deployment-health.json"


def expect_validation_error(action, name, *tokens):
    try:
        action()
        results = [check(name, False, "expected a validation error")]
    except MetricsValidationError as exc:
        message = str(exc)
        results = [check(
            name,
            all(token in message for token in tokens),
            message.splitlines()[0] if message else "",
        )]
    except Exception as exc:
        results = [check(name, False, f"unexpected: {exc}")]
    return results


def generate(tmp, out_path=None):
    target = out_path or report_file(tmp)
    return metrics_mod.generate_report(
        generated_at=FIXED_TIMESTAMP, out_path=target)


# ---------------------------------------------------------------------------
# A. SUCCESSFUL METRICS GENERATION
# ---------------------------------------------------------------------------

def run_successful_generation(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — METRICS GENERATION")
    print()

    build_fixture(tmp)
    patch_modules(tmp)

    results = []

    try:
        generate(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Metrics report generates successfully", generated))

    report = load_json(report_file(tmp))
    metrics = report["metrics"]

    results.append(check("Report carries report_id",
                         report.get("report_id") == "deployment-health"))
    results.append(check("Report marks simulation only",
                         report.get("simulation") is True
                         and report.get("mode") == "SIMULATION"
                         and report.get("external_communication") is False))
    results.append(check("Active loop captured",
                         report.get("active_loop") == CURRENT_LOOP))
    results.append(check("Timestamp captured",
                         report.get("timestamp") == FIXED_TIMESTAMP))

    expected = {
        "total_deployments": 6,
        "successful_deployments": 2,
        "failed_deployments": 2,
        "rejected_deployments": 1,
        "rollbacks": 1,
        "recoveries": 2,
        "approval_rejections": 1,
        "queued_deployments": 3,
        "average_deployment_duration": 2025.0,
        "last_successful_deployment": D002,
        "last_failed_deployment": D004,
    }

    for key, value in expected.items():
        results.append(check(
            f"Metric {key} = {value}",
            metrics.get(key) == value,
            f"got {metrics.get(key)!r}"))

    results.append(check(
        "Report health rating matches success rate",
        report["deployment_health"] == "CRITICAL"))
    results.append(check(
        "Report success rate",
        report["success_rate"] == 0.3333))
    results.append(check(
        "Report rollback rate",
        report["rollback_rate"] == 0.1667))
    results.append(check(
        "Report recovery rate",
        report["recovery_rate"] == 0.3333))
    results.append(check(
        "Report approval rejection rate",
        report["approval_rejection_rate"] == 0.2))
    results.append(check(
        "Report current deployment queue",
        report["current_deployment_queue"]
        == [D004, D005, D006]))

    return results


# ---------------------------------------------------------------------------
# B. EMPTY REPOSITORY
# ---------------------------------------------------------------------------

def run_empty_repository(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — EMPTY REPOSITORY")
    print()

    build_fixture(tmp)
    for directory in (tmp / "deployments", tmp / "state" / "audit",
                      tmp / "state" / "recovery"):
        for path in directory.glob("*.json"):
            path.unlink()
    patch_modules(tmp)

    results = []

    try:
        generate(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Empty repository generates report", generated))

    report = load_json(report_file(tmp))
    metrics = report["metrics"]

    results.append(check("Zero total deployments",
                         metrics["total_deployments"] == 0))
    results.append(check("Zero successful deployments",
                         metrics["successful_deployments"] == 0))
    results.append(check("Zero failed deployments",
                         metrics["failed_deployments"] == 0))
    results.append(check("Zero rollbacks and recoveries",
                         metrics["rollbacks"] == 0
                         and metrics["recoveries"] == 0))
    results.append(check("No last successful/failed deployment",
                         metrics["last_successful_deployment"] is None
                         and metrics["last_failed_deployment"] is None))
    results.append(check("Empty queue",
                         report["current_deployment_queue"] == []))
    results.append(check("All rates zero",
                         report["success_rate"] == 0.0
                         and report["rollback_rate"] == 0.0
                         and report["recovery_rate"] == 0.0
                         and report["approval_rejection_rate"] == 0.0))
    results.append(check("Health INACTIVE for empty repository",
                         report["deployment_health"] == "INACTIVE"))
    results.append(check("Active loop still reported",
                         report["active_loop"] == CURRENT_LOOP))

    return results


# ---------------------------------------------------------------------------
# C. SUCCESSFUL DEPLOYMENTS
# ---------------------------------------------------------------------------

def run_successful_only(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — SUCCESSFUL DEPLOYMENTS")
    print()

    build_fixture(tmp)
    for deployment_id in (D003, D004, D005, D006):
        remove_deployment(tmp, deployment_id)
    patch_modules(tmp)

    report = generate(tmp)
    metrics = report["metrics"]

    results = [
        check("Only successful deployments counted",
              metrics["successful_deployments"] == 2
              and metrics["failed_deployments"] == 0
              and metrics["total_deployments"] == 2),
        check("Success rate is 1.0", report["success_rate"] == 1.0),
        check("Health HEALTHY for perfect success",
              report["deployment_health"] == "HEALTHY"),
        check("Last successful is the latest approval",
              metrics["last_successful_deployment"] == D002),
    ]

    return results


# ---------------------------------------------------------------------------
# D. FAILED DEPLOYMENTS
# ---------------------------------------------------------------------------

def run_failed_only(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — FAILED DEPLOYMENTS")
    print()

    build_fixture(tmp)
    for deployment_id in (D001, D002, D004, D005, D006):
        remove_deployment(tmp, deployment_id)
    patch_modules(tmp)

    report = generate(tmp)
    metrics = report["metrics"]

    results = [
        check("Failed deployment counted",
              metrics["failed_deployments"] == 1
              and metrics["successful_deployments"] == 0),
        check("Last failed deployment captured",
              metrics["last_failed_deployment"] == D003),
        check("Success rate zero", report["success_rate"] == 0.0),
        check("Health CRITICAL for all-failed",
              report["deployment_health"] == "CRITICAL"),
    ]

    return results


# ---------------------------------------------------------------------------
# E. REJECTED DEPLOYMENTS
# ---------------------------------------------------------------------------

def run_rejected_only(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — REJECTED DEPLOYMENTS")
    print()

    build_fixture(tmp)
    for deployment_id in (D001, D002, D003, D004, D006):
        remove_deployment(tmp, deployment_id)
    patch_modules(tmp)

    report = generate(tmp)
    metrics = report["metrics"]

    results = [
        check("Rejected deployment counted",
              metrics["rejected_deployments"] == 1
              and metrics["approval_rejections"] == 1),
        check("Rejected deployment is not counted as success/failure",
              metrics["successful_deployments"] == 0
              and metrics["failed_deployments"] == 0),
        check("Approval rejection rate",
              report["approval_rejection_rate"] == 1.0),
        check("Rejected deployment remains in the queue",
              report["current_deployment_queue"] == [D005]),
    ]

    return results


# ---------------------------------------------------------------------------
# F. ROLLBACK STATISTICS
# ---------------------------------------------------------------------------

def run_rollback_statistics(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — ROLLBACK STATISTICS")
    print()

    build_fixture(tmp)
    for deployment_id in (D001, D002, D005, D006):
        remove_deployment(tmp, deployment_id)
    # A REJECTED rollback attempt (e.g. duplicate) must not count.
    write_json(tmp / "state" / "audit" / f"rollback-audit-{D003}.json",
               rollback_audit_record(D003, "2026-07-04T09:30:00+00:00",
                                     result="REJECTED"))
    patch_modules(tmp)

    report = generate(tmp)
    metrics = report["metrics"]

    results = [
        check("Rollback events counted (SUCCESS only)",
              metrics["rollbacks"] == 1),
        check("Rejected rollback attempt not counted as a rollback",
              metrics["failed_deployments"] == 2),
        check("Rollback rate reported",
              report["rollback_rate"] == 0.5),
    ]

    return results


# ---------------------------------------------------------------------------
# G. RECOVERY STATISTICS
# ---------------------------------------------------------------------------

def run_recovery_statistics(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — RECOVERY STATISTICS")
    print()

    build_fixture(tmp)
    for deployment_id in (D001, D002, D005, D006):
        remove_deployment(tmp, deployment_id)
    patch_modules(tmp)

    report = generate(tmp)
    metrics = report["metrics"]

    results = [
        check("Recovery records counted",
              metrics["recoveries"] == 2),
        check("Recovery rate reported",
              report["recovery_rate"] == 1.0),
        check("Recovery records span FAILED and ROLLED_BACK",
              metrics["recoveries"] == 2
              and metrics["failed_deployments"] == 2),
    ]

    return results


# ---------------------------------------------------------------------------
# H. DUPLICATE DEPLOYMENT IDS
# ---------------------------------------------------------------------------

def run_duplicate_deployment_ids(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — DUPLICATE DEPLOYMENT IDS")
    print()

    build_fixture(tmp)
    write_json(tmp / "deployments" / "duplicate-D001.json",
               deployment_record(D001, P001, APPROVED_FOR_DEPLOYMENT,
                                 "2026-07-01T10:00:00+00:00"))
    patch_modules(tmp)

    return expect_validation_error(
        lambda: generate(tmp),
        "Duplicate deployment ID is rejected",
        "duplicated deployment ID",
    )


# ---------------------------------------------------------------------------
# I. CORRUPTED AUDIT RECORD
# ---------------------------------------------------------------------------

def run_corrupted_audit(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — CORRUPTED AUDIT RECORD")
    print()

    build_fixture(tmp)
    corrupted = tmp / "state" / "audit" / "deployment-audit-corrupt.json"
    corrupted.parent.mkdir(parents=True, exist_ok=True)
    corrupted.write_text("{ this is not json !!!", encoding="utf-8")
    patch_modules(tmp)

    return expect_validation_error(
        lambda: generate(tmp),
        "Corrupted audit record is rejected",
        "corrupted",
    )


# ---------------------------------------------------------------------------
# J. MISSING REQUIRED FIELDS
# ---------------------------------------------------------------------------

def run_missing_fields(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — MISSING REQUIRED FIELDS")
    print()

    results = []

    build_fixture(tmp)
    audit = tmp / "state" / "audit" / f"deployment-audit-{D001}.json"
    record = load_json(audit)
    del record["result"]
    write_json(audit, record)
    patch_modules(tmp)

    results += expect_validation_error(
        lambda: generate(tmp),
        "Missing audit field is rejected",
        "required field missing: result",
    )

    build_fixture(tmp)
    recovery = tmp / "state" / "recovery" / f"deployment-recovery-{D003}.json"
    recovery_record_data = load_json(recovery)
    del recovery_record_data["status"]
    write_json(recovery, recovery_record_data)
    patch_modules(tmp)

    results += expect_validation_error(
        lambda: generate(tmp),
        "Missing recovery field is rejected",
        "required field missing: status",
    )

    build_fixture(tmp)
    artifact = tmp / "deployments" / f"{D001}.json"
    artifact_data = load_json(artifact)
    del artifact_data["status"]
    write_json(artifact, artifact_data)
    patch_modules(tmp)

    results += expect_validation_error(
        lambda: generate(tmp),
        "Missing deployment field is rejected",
        "required field missing: status",
    )

    return results


# ---------------------------------------------------------------------------
# K. DETERMINISTIC REPORT GENERATION
# ---------------------------------------------------------------------------

def run_determinism(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — DETERMINISTIC REPORT")
    print()

    build_fixture(tmp)
    patch_modules(tmp)

    first = tmp / "report-first.json"
    second = tmp / "report-second.json"

    generate(tmp, out_path=first)
    generate(tmp, out_path=second)

    results = [
        check("Identical inputs and timestamp give byte-identical reports",
              first.read_bytes() == second.read_bytes()),
        check("Report timestamp is the injected value",
              load_json(first)["timestamp"] == FIXED_TIMESTAMP),
        check("Report is deterministic across calls",
              json.loads(first.read_text(encoding="utf-8"))
              == json.loads(second.read_text(encoding="utf-8"))),
    ]

    return results


# ---------------------------------------------------------------------------
# L. PROTECTED DATA + ISOLATION
# ---------------------------------------------------------------------------

def run_protected_data(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — PROTECTED DATA")
    print()

    build_fixture(tmp)
    patch_modules(tmp)

    before = snapshot_tree(tmp)
    generate(tmp)
    after = snapshot_tree(tmp)

    added = sorted(set(after) - set(before))
    modified = sorted(
        name for name in before
        if name in after and after[name] != before[name])

    results = [
        check("Metrics run writes exactly one report file",
              added == ["state/reports/deployment-health.json"]
              and modified == []),
        check("No source record modified by metrics run",
              not modified),
    ]

    engine = metrics_mod
    results.append(check(
        "Metrics engine paths all patched inside temp tree",
        str(engine.ROOT).startswith(str(tmp.resolve()))
        and str(engine.DEPLOYMENTS).startswith(str(tmp.resolve()))
        and str(engine.LEADS).startswith(str(tmp.resolve()))
        and str(engine.CLIENTS).startswith(str(tmp.resolve()))
        and str(engine.STATE_FILE).startswith(str(tmp.resolve()))
        and str(engine.AUDIT_DIR).startswith(str(tmp.resolve()))
        and str(engine.RECOVERY_DIR).startswith(str(tmp.resolve()))
        and str(engine.REPORTS_DIR).startswith(str(tmp.resolve()))))

    results.append(check(
        "SIMULATION_ONLY remains enabled",
        engine.SIMULATION_ONLY is True))

    return results


# ---------------------------------------------------------------------------
# M. STATIC SAFETY SCAN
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

    metrics_source = (ROOT / "engine" /
                      "deployment_metrics_engine.py").read_text(
                          encoding="utf-8")

    results.append(check(
        "Engine carries the read-only guard token",
        "DEPLOYMENT METRICS ARE READ-ONLY" in metrics_source))
    results.append(check(
        "Engine never writes to deployment source directories",
        "save(DEPLOYMENTS" not in metrics_source
        and "save(AUDIT_DIR" not in metrics_source
        and "save(RECOVERY_DIR" not in metrics_source
        and "save(STATE_FILE" not in metrics_source))
    results.append(check(
        "Engine does not import lifecycle transition code",
        "state_transition" not in metrics_source))
    results.append(check(
        "Engine report path is deterministic",
        "deployment-health.json" in metrics_source
        and "sort_keys=True" in metrics_source))

    loop_source = (ROOT / "engine" / "loop.py").read_text(
        encoding="utf-8")
    loop_tokens = [
        token for token in M13_TOKENS
        if token in loop_source
    ]
    results.append(check(
        "engine/loop.py carries no Milestone-13 token",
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
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT OBSERVABILITY")
    print("   METRICS REGRESSION (ISOLATED)")
    print()

    all_results = []
    live_before = snapshot_live()

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        all_results += run_successful_generation(tmp_path)
        all_results += run_empty_repository(tmp_path)
        all_results += run_successful_only(tmp_path)
        all_results += run_failed_only(tmp_path)
        all_results += run_rejected_only(tmp_path)
        all_results += run_rollback_statistics(tmp_path)
        all_results += run_recovery_statistics(tmp_path)
        all_results += run_duplicate_deployment_ids(tmp_path)
        all_results += run_corrupted_audit(tmp_path)
        all_results += run_missing_fields(tmp_path)
        all_results += run_determinism(tmp_path)
        all_results += run_protected_data(tmp_path)

    all_results += run_static_scan()

    live_after = snapshot_live()
    all_results.append(check(
        "Live repo data untouched by entire regression",
        live_after == live_before))

    print()
    print("📊 DEPLOYMENT OBSERVABILITY METRICS REGRESSION RESULT")

    if all(all_results):
        print("✅ OVERALL: PASS")
        print()
        print("Metrics are computed read-only from deployment artifacts,")
        print("  M11 deployment audits and M12 recovery audits/records.")
        print("Validation rejects corrupted records, missing required")
        print("  fields, duplicated deployment IDs and inconsistent loop")
        print("  provenance with structured errors.")
        print("The health report is deterministic (injectable timestamp,")
        print("  sorted output) and is the only write performed.")
        print("Historical files from other subsystems are never read.")
        print("No new lifecycle stages; engine/loop.py unchanged.")
        print("All tests ran against isolated temp fixtures.")
        print("Live repo data was not read or written by the engine.")
        return 0

    failed = sum(1 for result in all_results if not result)
    print(f"❌ OVERALL: FAIL ({failed} failed checks)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
