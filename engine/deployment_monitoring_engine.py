#!/usr/bin/env python3

"""
Deployment monitoring and alerting: a read-only layer that evaluates the
M13 deployment health report, deployment metrics, audit history, recovery
history, and rollback history to identify operational risks and generate
deterministic alerts.

The monitoring engine is strictly READ-ONLY over deployment state/audit/
recovery data and the metrics report. Its only write is the deterministic
alerts report (state/reports/deployment-alerts.json). No external actions.

Alert generation is fully deterministic: every alert_id is derived from its
(category, deployment_id) pair, alerts are emitted in a fixed severity/category
order, and the report is written with sorted keys. The monitoring timestamp is
injectable so identical inputs produce byte-identical reports.

Validation rejects generation with structured errors when:
  - the metrics report is invalid (missing, corrupted, or incomplete),
  - duplicate alert IDs would be created,
  - corrupted audit/recovery records are detected,
  - required monitoring inputs (metrics report, active loop state) are missing.

The "corrupted metrics report" risk is surfaced as a structured validation
error (scope "metrics-report", category "corrupted-metrics-report") rather
than an alert in the output report, because requirement 4 mandates that
report generation is rejected when the metrics report is invalid.
"""

import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEPLOYMENTS = ROOT / "deployments"
LEADS = ROOT / "leads"
CLIENTS = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"
AUDIT_DIR = ROOT / "state" / "audit"
RECOVERY_DIR = ROOT / "state" / "recovery"
REPORTS_DIR = ROOT / "state" / "reports"

READY_FOR_HANIF_APPROVAL = "READY_FOR_HANIF_APPROVAL"
APPROVED_FOR_DEPLOYMENT = "APPROVED_FOR_DEPLOYMENT"
FAILED = "FAILED"

DEPLOYMENT_AUDIT_PREFIX = "deployment-audit-"
FAILURE_AUDIT_PREFIX = "failure-audit-"
ROLLBACK_AUDIT_PREFIX = "rollback-audit-"
RECOVERY_PREFIX = "deployment-recovery-"

MONITORING_VERSION = "1.0"


def metrics_report_path():
    return REPORTS_DIR / "deployment-health.json"

# Fail-closed guard token (mirrors the M11-M13 deployment guards).
MONITORING_READ_ONLY = "DEPLOYMENT MONITORING IS READ-ONLY"

SEVERITIES = ("INFO", "WARNING", "CRITICAL")
SEVERITY_RANK = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}

CATEGORIES = {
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

# Deterministic thresholds.
SUCCESS_RATE_WARNING = 0.75
SUCCESS_RATE_CRITICAL = 0.5
ROLLBACK_RATE_WARNING = 0.5
ROLLBACK_RATE_CRITICAL = 0.8
RECOVERY_RATE_WARNING = 0.5
RECOVERY_RATE_CRITICAL = 0.8
REJECTION_RATE_WARNING = 0.5
REJECTION_RATE_CRITICAL = 0.8
STALE_QUEUE_WARNING_DAYS = 7
STALE_QUEUE_CRITICAL_DAYS = 30

SIMULATION_ONLY = True


def assert_simulation_only():
    """Deployment monitoring must remain simulation-only and fail closed."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Deployment monitoring engine must remain "
            "simulation-only."
        )


class MonitoringValidationError(Exception):
    """Raised when monitoring inputs fail validation.

    Carries the full structured error list so callers and dashboards can
    surface every problem, not just the first one.
    """

    def __init__(self, errors):
        self.errors = errors
        super().__init__(self._format(errors))

    @staticmethod
    def _format(errors):
        lines = [
            "MONITORING VALIDATION ERROR: "
            f"{len(errors)} problem(s) found:",
        ]
        for error in sorted(errors, key=lambda e: (
                e.get("scope", ""), e.get("record", ""))):
            lines.append(
                f"  - [{error.get('scope', '?')}] "
                f"{error.get('record', '?')}: {error.get('error')}"
            )
        return "\n".join(lines)


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True, ensure_ascii=False)
        f.write("\n")


def now():
    return datetime.now(timezone.utc).isoformat()


def parse_iso(value):
    """Parse an ISO-8601 timestamp, returning None when unavailable."""
    if not value:
        return None

    try:
        return datetime.fromisoformat(str(value))
    except (ValueError, TypeError):
        return None


def alerts_path():
    return REPORTS_DIR / "deployment-alerts.json"


# ---------------------------------------------------------------------------
# SCOPED RECORD LOADING (mirrors the M13 metrics engine)
# ---------------------------------------------------------------------------

def load_scoped_records(directory, prefixes, scope, errors):
    """Load records whose filename starts with one of the prefixes.

    A file that fails to parse is a corrupted record and is rejected.
    A valid JSON file that is not a dict is rejected. Files outside the
    scoped prefixes are ignored entirely.
    """
    if not directory.exists():
        return []

    records = []

    for path in sorted(directory.glob("*.json")):
        if not any(path.name.startswith(prefix) for prefix in prefixes):
            continue

        try:
            data = load(path)
        except Exception as exc:
            errors.append({
                "scope": scope,
                "record": path.name,
                "error": f"corrupted audit/state record: {exc}",
            })
            continue

        if not isinstance(data, dict):
            errors.append({
                "scope": scope,
                "record": path.name,
                "error": "record is not a JSON object",
            })
            continue

        records.append(data)

    return records


def load_deployment_artifacts(errors):
    """Load every deployment artifact (any JSON file with a deployment_id).

    Files in deployments/ that are valid JSON but not deployment records
    (no deployment_id) are ignored. Corrupted files are rejected.
    """
    if not DEPLOYMENTS.exists():
        return []

    artifacts = []

    for path in sorted(DEPLOYMENTS.glob("*.json")):
        try:
            data = load(path)
        except Exception as exc:
            errors.append({
                "scope": "deployments",
                "record": path.name,
                "error": f"corrupted deployment record: {exc}",
            })
            continue

        if not isinstance(data, dict) or not data.get("deployment_id"):
            continue

        artifacts.append(data)

    return artifacts


def find_lead(lead_id):
    """Locate a lead record by its lead_id field."""
    if not LEADS.exists():
        return None

    for path in sorted(LEADS.glob("*.json")):
        try:
            lead = load(path)
        except Exception:
            continue

        if lead.get("lead_id") == lead_id:
            return lead

    return None


def resolve_deployment_loop(deployment):
    """Resolve a deployment's loop via project -> lead -> loop_id.

    Returns None when the chain is missing, mirroring the fail-closed loop
    scoping used by the deployment engines.
    """
    project_id = deployment.get("project_id", "").strip()

    if not project_id:
        return None

    project_path = CLIENTS / f"{project_id}.json"

    if not project_path.exists():
        return None

    try:
        project = load(project_path)
    except Exception:
        return None

    lead_id = project.get("lead_id", "").strip()

    if not lead_id:
        return None

    lead = find_lead(lead_id)

    if lead is None:
        return None

    return lead.get("loop_id")


# ---------------------------------------------------------------------------
# ALERTS
# ---------------------------------------------------------------------------

def make_alert_id(category, deployment_id=None):
    """Deterministic alert id derived from category and deployment.

    Identical inputs always produce the identical alert id; two alerts with
    the same (category, deployment_id) collide and are rejected as
    duplicates.
    """
    seed = category
    if deployment_id:
        seed += f"|{deployment_id}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:10]
    return f"alert-{digest}"


def new_alert(category, severity, message, recommended_action,
              deployment_id, loop_id, monitoring_timestamp):
    return {
        "alert_id": make_alert_id(category, deployment_id),
        "timestamp": monitoring_timestamp,
        "severity": severity,
        "category": category,
        "deployment_id": deployment_id,
        "loop_id": loop_id,
        "message": message,
        "recommended_action": recommended_action,
    }


def duplicate_alert_ids(alerts):
    """Return the alert ids that would be duplicated."""
    seen = {}
    duplicates = []

    for alert in alerts:
        alert_id = alert["alert_id"]
        if alert_id in seen:
            duplicates.append(alert_id)
        else:
            seen[alert_id] = True

    return sorted(duplicates)


# ---------------------------------------------------------------------------
# RULES
# ---------------------------------------------------------------------------

def rule_repeated_failures(artifacts, fail_audits, rollback_audits,
                           loop_id, ts):
    alerts = []

    failure_ids = {
        record["deployment_id"]
        for record in fail_audits
        if record.get("operation_type") == "FAILURE_RECORDED"
        and record.get("result") == "SUCCESS"
    }
    rollback_ids = {
        record["deployment_id"]
        for record in rollback_audits
        if record.get("operation_type") == "ROLLBACK"
        and record.get("result") == "SUCCESS"
    }

    for deployment in artifacts:
        deployment_id = deployment["deployment_id"]
        if (deployment_id in failure_ids
                and deployment_id in rollback_ids
                and deployment.get("status") == FAILED):
            alerts.append(new_alert(
                "repeated-failures",
                "CRITICAL",
                "Deployment has failed repeatedly: a failure was recorded, "
                "the deployment was rolled back, and it is failed again.",
                "Inspect the deployment before re-approving; fix the "
                "root cause of the recurring execution failure.",
                deployment_id, loop_id, ts))

    return alerts


RATE_THRESHOLDS = {
    "excessive-rollback-rate": (ROLLBACK_RATE_WARNING,
                                ROLLBACK_RATE_CRITICAL),
    "excessive-recovery-rate": (RECOVERY_RATE_WARNING,
                                RECOVERY_RATE_CRITICAL),
    "approval-rejection-spike": (REJECTION_RATE_WARNING,
                                 REJECTION_RATE_CRITICAL),
}


def rule_excessive_rate(report, key, category, loop_id, ts):
    rate = report.get(key, 0.0)

    if rate is None:
        return []

    warning_threshold, critical_threshold = RATE_THRESHOLDS[category]

    if rate > critical_threshold:
        severity = "CRITICAL"
    elif rate >= warning_threshold:
        severity = "WARNING"
    else:
        return []

    return [new_alert(
        category,
        severity,
        f"{category.replace('-', ' ')} is excessive at "
        f"{rate:.4f}.",
        "Review the affected deployments and address the underlying "
        "execution or recovery issues before proceeding.",
        None, loop_id, ts)]


def rule_unhealthy_success_rate(report, loop_id, ts):
    rate = report.get("success_rate")

    if rate is None:
        return []

    if rate < SUCCESS_RATE_CRITICAL:
        severity = "CRITICAL"
    elif rate < SUCCESS_RATE_WARNING:
        severity = "WARNING"
    else:
        return []

    return [new_alert(
        "unhealthy-success-rate",
        severity,
        f"Deployment success rate is unhealthy at {rate:.4f}.",
        "Investigate failed deployments and improve the execution "
        "reliability before approving further deployments.",
        None, loop_id, ts)]


def rule_stale_deployment_queue(artifacts, monitoring_ts, loop_id, ts):
    alerts = []

    if monitoring_ts is None:
        return alerts

    warning_delta = timedelta(days=STALE_QUEUE_WARNING_DAYS)
    critical_delta = timedelta(days=STALE_QUEUE_CRITICAL_DAYS)

    for deployment in artifacts:
        if deployment.get("status") != READY_FOR_HANIF_APPROVAL:
            continue

        deployment_id = deployment["deployment_id"]
        queued_at = (parse_iso(deployment.get("updated_at"))
                     or parse_iso(deployment.get("prepared_at")))

        if queued_at is None:
            continue

        age = monitoring_ts - queued_at

        if age < timedelta(0):
            continue

        if age >= critical_delta:
            severity = "CRITICAL"
        elif age >= warning_delta:
            severity = "WARNING"
        else:
            continue

        alerts.append(new_alert(
            "stale-deployment-queue",
            severity,
            f"Deployment has been queued awaiting approval for "
            f"{age.days} days.",
            "Review the queued deployment at the Hanif approval gate and "
            "approve, reject, or withdraw it.",
            deployment_id, loop_id, ts))

    return alerts


def rule_missing_audit_records(artifacts, dep_audit_ids, loop_id, ts):
    alerts = []

    for deployment in artifacts:
        deployment_id = deployment["deployment_id"]

        if deployment_id in dep_audit_ids:
            continue

        status = deployment.get("status")

        if status in (APPROVED_FOR_DEPLOYMENT, FAILED):
            alerts.append(new_alert(
                "missing-audit-records",
                "WARNING",
                "Executed deployment has no deployment audit record.",
                "Restore or explain the missing execution audit trail for "
                "this deployment.",
                deployment_id, loop_id, ts))
        elif status == READY_FOR_HANIF_APPROVAL:
            alerts.append(new_alert(
                "missing-audit-records",
                "INFO",
                "Deployment is queued awaiting approval; no execution "
                "audit exists yet.",
                "No action required while the deployment awaits the Hanif "
                "approval gate.",
                deployment_id, loop_id, ts))

    return alerts


def rule_inconsistent_loop_provenance(artifacts, dep_audits, fail_audits,
                                      rollback_audits, recoveries,
                                      loop_id, ts):
    alerts = []

    resolved_by_id = {
        deployment.get("deployment_id"): resolve_deployment_loop(deployment)
        for deployment in artifacts
        if deployment.get("deployment_id")
    }

    for deployment in artifacts:
        deployment_id = deployment["deployment_id"]

        if resolved_by_id.get(deployment_id) is None:
            alerts.append(new_alert(
                "inconsistent-loop-provenance",
                "WARNING",
                "Deployment loop provenance cannot be resolved: the "
                "project/lead chain does not identify a loop.",
                "Repair the deployment's project or lead linkage so its "
                "loop provenance can be established.",
                deployment_id, loop_id, ts))

    for records in (dep_audits, fail_audits, rollback_audits, recoveries):
        for record in records:
            deployment_id = record.get("deployment_id")
            resolved_loop = resolved_by_id.get(deployment_id)
            record_loop = record.get("loop_id")

            if resolved_loop is not None and record_loop != resolved_loop:
                alerts.append(new_alert(
                    "inconsistent-loop-provenance",
                    "WARNING",
                    f"Audit/recovery record loop {record_loop!r} does not "
                    f"match the deployment's loop {resolved_loop!r}.",
                    "Reconcile the record's loop provenance with its "
                    "deployment before trusting operational metrics.",
                    deployment_id, loop_id, ts))

    return alerts


def build_alerts(report, artifacts, dep_audits, fail_audits,
                 rollback_audits, recoveries, active_loop,
                 monitoring_timestamp, monitoring_ts):
    """Evaluate every rule and return the deterministic alert list.

    monitoring_timestamp is the injectable ISO string used on every alert;
    monitoring_ts is its parsed datetime used for staleness computation.
    """
    alerts = []

    alerts.extend(rule_repeated_failures(
        artifacts, fail_audits, rollback_audits, active_loop,
        monitoring_timestamp))

    alerts.extend(rule_excessive_rate(
        report, "rollback_rate", "excessive-rollback-rate",
        active_loop, monitoring_timestamp))
    alerts.extend(rule_excessive_rate(
        report, "recovery_rate", "excessive-recovery-rate",
        active_loop, monitoring_timestamp))

    alerts.extend(rule_excessive_rate(
        report, "approval_rejection_rate", "approval-rejection-spike",
        active_loop, monitoring_timestamp))

    alerts.extend(rule_unhealthy_success_rate(
        report, active_loop, monitoring_timestamp))

    alerts.extend(rule_stale_deployment_queue(
        artifacts, monitoring_ts, active_loop, monitoring_timestamp))

    dep_audit_ids = {
        record["deployment_id"] for record in dep_audits
    }
    alerts.extend(rule_missing_audit_records(
        artifacts, dep_audit_ids, active_loop, monitoring_timestamp))

    alerts.extend(rule_inconsistent_loop_provenance(
        artifacts, dep_audits, fail_audits, rollback_audits, recoveries,
        active_loop, monitoring_timestamp))

    alerts.sort(key=lambda alert: (
        SEVERITY_RANK[alert["severity"]],
        alert["alert_id"],
    ))

    return alerts


# ---------------------------------------------------------------------------
# MONITORING
# ---------------------------------------------------------------------------

def load_metrics_report(errors):
    """Load the M13 deployment health report (required monitoring input)."""
    path = metrics_report_path()

    if not path.exists():
        errors.append({
            "scope": "metrics-report",
            "record": path.name,
            "error": "required monitoring input missing: metrics report",
        })
        return None

    try:
        report = load(path)
    except Exception as exc:
        errors.append({
            "scope": "metrics-report",
            "record": path.name,
            "error": (
                "corrupted metrics report (category "
                f"corrupted-metrics-report): {exc}"
            ),
        })
        return None

    if not isinstance(report, dict):
        errors.append({
            "scope": "metrics-report",
            "record": path.name,
            "error": (
                "corrupted metrics report (category "
                "corrupted-metrics-report): report is not a JSON object"
            ),
        })
        return None

    return report


def validate_metrics_report(report, errors):
    required = (
        "deployment_health", "success_rate", "rollback_rate",
        "recovery_rate", "approval_rejection_rate",
        "current_deployment_queue", "active_loop", "timestamp", "metrics",
    )

    for field in required:
        if field not in report:
            errors.append({
                "scope": "metrics-report",
                "record": metrics_report_path().name,
                "error": f"metrics report missing required field: {field}",
            })

    if report.get("metrics") is not None and not isinstance(
            report.get("metrics"), dict):
        errors.append({
            "scope": "metrics-report",
            "record": metrics_report_path().name,
            "error": "metrics report metrics field is not an object",
        })


def load_active_loop(errors):
    """Load the active loop from the state file (required input)."""
    if not STATE_FILE.exists():
        errors.append({
            "scope": "state",
            "record": "loop-state.json",
            "error": "state file is missing (no active loop)",
        })
        return None

    try:
        state = load(STATE_FILE)
    except Exception as exc:
        errors.append({
            "scope": "state",
            "record": "loop-state.json",
            "error": f"corrupted state file: {exc}",
        })
        return None

    if not isinstance(state, dict) or state.get("loop_id") is None:
        errors.append({
            "scope": "state",
            "record": "loop-state.json",
            "error": "state file is missing its loop_id",
        })
        return None

    return state["loop_id"]


def monitor(monitoring_timestamp=None, out_path=None):
    """Generate the deterministic deployment alerts report.

    Reads the M13 metrics report plus deployment state/audit/recovery
    records read-only, evaluates the deterministic alert rules, and writes
    state/reports/deployment-alerts.json (or out_path). Raises
    MonitoringValidationError when validation fails.
    """
    assert_simulation_only()

    if monitoring_timestamp is None:
        monitoring_timestamp = now()

    errors = []
    report = load_metrics_report(errors)
    active_loop = load_active_loop(errors)

    artifacts = load_deployment_artifacts(errors)
    dep_audits = load_scoped_records(
        AUDIT_DIR, (DEPLOYMENT_AUDIT_PREFIX,), "audit/deployment-audit",
        errors)
    fail_audits = load_scoped_records(
        AUDIT_DIR, (FAILURE_AUDIT_PREFIX,), "audit/failure-audit", errors)
    rollback_audits = load_scoped_records(
        AUDIT_DIR, (ROLLBACK_AUDIT_PREFIX,), "audit/rollback-audit", errors)
    recoveries = load_scoped_records(
        RECOVERY_DIR, (RECOVERY_PREFIX,), "recovery/deployment-recovery",
        errors)

    if errors:
        raise MonitoringValidationError(errors)

    validate_metrics_report(report, errors)

    if errors:
        raise MonitoringValidationError(errors)

    monitoring_ts = parse_iso(monitoring_timestamp)

    alerts = build_alerts(
        report, artifacts, dep_audits, fail_audits, rollback_audits,
        recoveries, active_loop, monitoring_timestamp, monitoring_ts)

    duplicates = duplicate_alert_ids(alerts)
    if duplicates:
        raise MonitoringValidationError([{
            "scope": "alerts",
            "record": alerts_path().name,
            "error": f"duplicate alert IDs would be created: {duplicates}",
        }])

    alert_counts = {
        severity: sum(
            1 for alert in alerts if alert["severity"] == severity
        )
        for severity in SEVERITIES
    }

    report_data = {
        "report_id": "deployment-alerts",
        "monitoring_version": MONITORING_VERSION,
        "monitoring_timestamp": monitoring_timestamp,
        "active_loop": active_loop,
        "current_health": report.get("deployment_health"),
        "mode": "SIMULATION",
        "simulation": True,
        "external_communication": False,
        "alert_counts": alert_counts,
        "active_alerts": alerts,
    }

    target = Path(out_path) if out_path else alerts_path()
    save(target, report_data)

    return report_data


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    out_path = None
    monitoring_timestamp = None

    args = sys.argv[1:]
    index = 0
    while index < len(args):
        if args[index] == "--out" and index + 1 < len(args):
            out_path = args[index + 1]
            index += 2
        elif args[index] == "--timestamp" and index + 1 < len(args):
            monitoring_timestamp = args[index + 1]
            index += 2
        else:
            print(
                "Usage: python3 -m engine.deployment_monitoring_engine "
                "[--out PATH] [--timestamp ISO-TIMESTAMP]"
            )
            sys.exit(1)

    try:
        report_data = monitor(monitoring_timestamp=monitoring_timestamp,
                              out_path=out_path)
    except MonitoringValidationError as exc:
        print(exc)
        sys.exit(1)

    target = Path(out_path) if out_path else alerts_path()
    print()
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT MONITORING")
    print()
    print(f"Monitoring version: {report_data['monitoring_version']}")
    print(f"Current health: {report_data['current_health']}")
    print(f"Active alerts: {sum(report_data['alert_counts'].values())}")
    print(f"  CRITICAL: {report_data['alert_counts']['CRITICAL']}")
    print(f"  WARNING:  {report_data['alert_counts']['WARNING']}")
    print(f"  INFO:     {report_data['alert_counts']['INFO']}")
    print(f"Active loop: {report_data['active_loop']}")
    print()
    print(f"Report written: {target}")
    print("Read-only monitoring: no deployment/audit data was modified.")


if __name__ == "__main__":
    main()
