#!/usr/bin/env python3

"""
Deployment policy automation and auto-remediation: a read-only advisory
engine that evaluates the M14 deployment alerts report and the M13
deployment health report and deterministically maps every active alert to a
remediation action.

The policy engine is strictly ADVISORY. It never modifies deployment state,
approval state, audit records or recovery records and never performs
external actions. Its only write is the deterministic policy report
(state/reports/deployment-policy.json).

Inputs consumed read-only:
  - state/reports/deployment-health.json   (M13 metrics report)
  - state/reports/deployment-alerts.json   (M14 monitoring report)
  - deployment metrics (embedded in the M13 report)
  - deployment audits   (state/audit/deployment-audit-*, failure-audit-*,
                         rollback-audit-*)
  - recovery records    (state/recovery/deployment-recovery-*)

Policies are evaluated deterministically, one per active alert:

  repeated-failures            CRITICAL -> BLOCK_DEPLOYMENT
  excessive-rollback-rate      WARNING  -> REQUIRE_REVIEW
                               CRITICAL -> PAUSE_DEPLOYMENTS
  excessive-recovery-rate      WARNING  -> REQUIRE_REVIEW
                               CRITICAL -> PAUSE_DEPLOYMENTS
  approval-rejection-spike     WARNING  -> REQUIRE_APPROVAL
                               CRITICAL -> REQUIRE_APPROVAL
  unhealthy-success-rate       WARNING  -> REQUIRE_REVIEW
                               CRITICAL -> PAUSE_DEPLOYMENTS
  stale-deployment-queue       WARNING  -> NOTIFY
                               CRITICAL -> REQUIRE_APPROVAL
  missing-audit-records        INFO     -> NONE
                               WARNING  -> REQUIRE_REVIEW
  inconsistent-loop-provenance WARNING  -> REQUIRE_REVIEW
  corrupted-metrics-report     CRITICAL -> BLOCK_DEPLOYMENT

The corrupted-metrics-report policy is fail-closed: when the M13 metrics
report is missing, corrupted or incomplete, generation is REJECTED with a
structured PolicyValidationError carrying the category marker and the
BLOCK_DEPLOYMENT advisory (requirement 4 mandates rejection on invalid
inputs). An invalid alerts report is rejected the same way with the
corrupted-alert-report marker.

Validation rejects generation with structured errors when:
  - the alerts report is invalid (missing, corrupted, or incomplete),
  - the metrics report is invalid (missing, corrupted, or incomplete),
  - duplicate policy IDs would be created,
  - required fields are missing on reports or alerts,
  - monitoring inputs are inconsistent (loop/health disagreement, alert
    loop mismatch, unknown deployment references, or rate/failure policies
    not supported by the underlying audit/recovery records).

Policy ids are derived deterministically from (category, deployment_id);
the report is written with sorted keys and an injectable timestamp so
identical inputs produce byte-identical reports.
"""

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEPLOYMENTS = ROOT / "deployments"
LEADS = ROOT / "leads"
CLIENTS = ROOT / "clients"
STATE_FILE = ROOT / "state" / "loop-state.json"
AUDIT_DIR = ROOT / "state" / "audit"
RECOVERY_DIR = ROOT / "state" / "recovery"
REPORTS_DIR = ROOT / "state" / "reports"

# Scoped record prefixes. Only these files are read as deployment state.
DEPLOYMENT_AUDIT_PREFIX = "deployment-audit-"
FAILURE_AUDIT_PREFIX = "failure-audit-"
ROLLBACK_AUDIT_PREFIX = "rollback-audit-"
RECOVERY_PREFIX = "deployment-recovery-"

POLICY_VERSION = "1.0"

# Fail-closed guard token (mirrors the M13/M14 deployment guards).
POLICY_READ_ONLY = "DEPLOYMENT POLICY ENGINE IS READ-ONLY"

SIMULATION_ONLY = True

ACTIONS = (
    "NONE",
    "NOTIFY",
    "REQUIRE_APPROVAL",
    "PAUSE_DEPLOYMENTS",
    "REQUIRE_REVIEW",
    "BLOCK_DEPLOYMENT",
)

SEVERITIES = ("INFO", "WARNING", "CRITICAL")
SEVERITY_RANK = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}

# The nine supported policies, one per monitoring alert category.
POLICIES = {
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

# Deterministic severity -> remediation action table.
ACTION_BY_SEVERITY = {
    "repeated-failures": {"CRITICAL": "BLOCK_DEPLOYMENT"},
    "excessive-rollback-rate": {
        "WARNING": "REQUIRE_REVIEW",
        "CRITICAL": "PAUSE_DEPLOYMENTS",
    },
    "excessive-recovery-rate": {
        "WARNING": "REQUIRE_REVIEW",
        "CRITICAL": "PAUSE_DEPLOYMENTS",
    },
    "approval-rejection-spike": {
        "WARNING": "REQUIRE_APPROVAL",
        "CRITICAL": "REQUIRE_APPROVAL",
    },
    "unhealthy-success-rate": {
        "WARNING": "REQUIRE_REVIEW",
        "CRITICAL": "PAUSE_DEPLOYMENTS",
    },
    "stale-deployment-queue": {
        "WARNING": "NOTIFY",
        "CRITICAL": "REQUIRE_APPROVAL",
    },
    "missing-audit-records": {
        "INFO": "NONE",
        "WARNING": "REQUIRE_REVIEW",
    },
    "inconsistent-loop-provenance": {"WARNING": "REQUIRE_REVIEW"},
    "corrupted-metrics-report": {"CRITICAL": "BLOCK_DEPLOYMENT"},
}

# Deterministic advisory resolution text per policy.
RECOMMENDED_RESOLUTIONS = {
    "repeated-failures": (
        "Fix the root cause of the recurring execution failure and verify "
        "the fix before re-approving."
    ),
    "excessive-rollback-rate": (
        "Stabilize execution and review rollback history before further "
        "deployment approvals."
    ),
    "excessive-recovery-rate": (
        "Address the root causes driving recoveries before proceeding."
    ),
    "approval-rejection-spike": (
        "Re-confirm deployment readiness at the Hanif approval gate before "
        "further approvals."
    ),
    "unhealthy-success-rate": (
        "Investigate failed deployments and improve execution reliability "
        "before approving further deployments."
    ),
    "stale-deployment-queue": (
        "Triage the queued deployment at the Hanif approval gate: approve, "
        "reject, or withdraw it."
    ),
    "missing-audit-records": (
        "Restore or explain the missing execution audit trail."
    ),
    "inconsistent-loop-provenance": (
        "Reconcile record loop provenance with its deployment before "
        "trusting operational metrics."
    ),
    "corrupted-metrics-report": (
        "Regenerate the metrics report before any deployment activity."
    ),
}


def assert_simulation_only():
    """Deployment policy evaluation must remain simulation-only and fail
    closed."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Deployment policy engine must remain "
            "simulation-only."
        )


class PolicyValidationError(Exception):
    """Raised when policy inputs fail validation.

    Carries the full structured error list so callers and dashboards can
    surface every problem, not just the first one.
    """

    def __init__(self, errors):
        self.errors = errors
        super().__init__(self._format(errors))

    @staticmethod
    def _format(errors):
        lines = [
            "POLICY VALIDATION ERROR: "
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


def metrics_report_path():
    return REPORTS_DIR / "deployment-health.json"


def alerts_report_path():
    return REPORTS_DIR / "deployment-alerts.json"


def policy_report_path():
    return REPORTS_DIR / "deployment-policy.json"


# ---------------------------------------------------------------------------
# SCOPED RECORD LOADING (mirrors the M13/M14 engines)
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


# ---------------------------------------------------------------------------
# REPORT LOADING + VALIDATION
# ---------------------------------------------------------------------------

def load_metrics_report(errors):
    """Load the M13 deployment health report (required policy input)."""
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
                "corrupted metrics report (category corrupted-metrics-report, "
                f"policy action BLOCK_DEPLOYMENT): {exc}"
            ),
        })
        return None

    if not isinstance(report, dict):
        errors.append({
            "scope": "metrics-report",
            "record": path.name,
            "error": (
                "corrupted metrics report (category corrupted-metrics-report, "
                "policy action BLOCK_DEPLOYMENT): report is not a JSON object"
            ),
        })
        return None

    return report


def load_alerts_report(errors):
    """Load the M14 deployment alerts report (required policy input)."""
    path = alerts_report_path()

    if not path.exists():
        errors.append({
            "scope": "alerts-report",
            "record": path.name,
            "error": "required monitoring input missing: alerts report",
        })
        return None

    try:
        report = load(path)
    except Exception as exc:
        errors.append({
            "scope": "alerts-report",
            "record": path.name,
            "error": (
                "corrupted alerts report (category corrupted-alert-report, "
                f"policy action BLOCK_DEPLOYMENT): {exc}"
            ),
        })
        return None

    if not isinstance(report, dict):
        errors.append({
            "scope": "alerts-report",
            "record": path.name,
            "error": (
                "corrupted alerts report (category corrupted-alert-report, "
                "policy action BLOCK_DEPLOYMENT): report is not a JSON object"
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


def validate_alerts_report(report, errors):
    required = (
        "report_id", "monitoring_version", "monitoring_timestamp",
        "active_loop", "current_health", "alert_counts", "active_alerts",
    )

    for field in required:
        if field not in report:
            errors.append({
                "scope": "alerts-report",
                "record": alerts_report_path().name,
                "error": f"alerts report missing required field: {field}",
            })

    if report.get("active_alerts") is not None and not isinstance(
            report.get("active_alerts"), list):
        errors.append({
            "scope": "alerts-report",
            "record": alerts_report_path().name,
            "error": "alerts report active_alerts field is not a list",
        })

    if report.get("alert_counts") is not None and not isinstance(
            report.get("alert_counts"), dict):
        errors.append({
            "scope": "alerts-report",
            "record": alerts_report_path().name,
            "error": "alerts report alert_counts field is not an object",
        })


def validate_alert_records(alerts, active_loop, errors):
    """Validate the shape, taxonomy and loop of every active alert."""
    required = (
        "alert_id", "timestamp", "severity", "category", "deployment_id",
        "loop_id", "message", "recommended_action",
    )

    for alert in alerts:
        if not isinstance(alert, dict):
            errors.append({
                "scope": "alerts-report",
                "record": alerts_report_path().name,
                "error": "active alert is not a JSON object",
            })
            continue

        alert_id = alert.get("alert_id", "<unknown>")

        for field in required:
            if field not in alert:
                errors.append({
                    "scope": "alerts-report",
                    "record": alert_id,
                    "error": f"alert missing required field: {field}",
                })

        severity = alert.get("severity")
        if severity not in SEVERITIES:
            errors.append({
                "scope": "alerts-report",
                "record": alert_id,
                "error": f"unknown alert severity: {severity!r}",
            })

        category = alert.get("category")
        if category not in POLICIES:
            errors.append({
                "scope": "alerts-report",
                "record": alert_id,
                "error": f"unknown alert category: {category!r}",
            })

        alert_loop = alert.get("loop_id")
        if active_loop is not None and alert_loop != active_loop:
            errors.append({
                "scope": "policies",
                "record": alert_id,
                "error": (
                    "monitoring inputs inconsistent: alert loop_id "
                    f"{alert_loop!r} does not match the active loop "
                    f"{active_loop!r}"
                ),
            })


def validate_consistency(metrics_report, alerts_report, artifacts,
                         dep_audits, fail_audits, rollback_audits,
                         recoveries, errors):
    """Cross-check the two reports and the underlying audit/recovery data."""
    metrics_loop = metrics_report.get("active_loop")
    alerts_loop = alerts_report.get("active_loop")

    if metrics_loop is not None and alerts_loop is not None \
            and metrics_loop != alerts_loop:
        errors.append({
            "scope": "policies",
            "record": alerts_report_path().name,
            "error": (
                "monitoring inputs inconsistent: alerts and metrics reports "
                f"disagree on the active loop "
                f"({alerts_loop!r} vs {metrics_loop!r})"
            ),
        })

    metrics_health = metrics_report.get("deployment_health")
    alerts_health = alerts_report.get("current_health")

    if metrics_health is not None and alerts_health is not None \
            and metrics_health != alerts_health:
        errors.append({
            "scope": "policies",
            "record": alerts_report_path().name,
            "error": (
                "monitoring inputs inconsistent: alerts and metrics reports "
                f"disagree on the current health "
                f"({alerts_health!r} vs {metrics_health!r})"
            ),
        })

    artifact_ids = {
        deployment.get("deployment_id")
        for deployment in artifacts
        if deployment.get("deployment_id")
    }

    alerts = alerts_report.get("active_alerts", [])
    for alert in alerts:
        deployment_id = alert.get("deployment_id")

        if not deployment_id:
            continue

        if deployment_id not in artifact_ids:
            errors.append({
                "scope": "policies",
                "record": alert.get("alert_id", "<unknown>"),
                "error": (
                    "monitoring inputs inconsistent: policy references "
                    f"unknown deployment {deployment_id!r}"
                ),
            })

    failure_ids = {
        record.get("deployment_id")
        for record in fail_audits
        if record.get("operation_type") == "FAILURE_RECORDED"
        and record.get("result") == "SUCCESS"
    }
    rollback_ids = {
        record.get("deployment_id")
        for record in rollback_audits
        if record.get("operation_type") == "ROLLBACK"
        and record.get("result") == "SUCCESS"
    }

    for alert in alerts:
        category = alert.get("category")
        deployment_id = alert.get("deployment_id")

        if category == "repeated-failures" and deployment_id:
            if (deployment_id not in failure_ids
                    or deployment_id not in rollback_ids):
                errors.append({
                    "scope": "policies",
                    "record": alert.get("alert_id", "<unknown>"),
                    "error": (
                        "monitoring inputs inconsistent: repeated-failures "
                        "policy for "
                        f"{deployment_id} is not supported by the "
                        "failure/rollback audits"
                    ),
                })
        elif category in ("excessive-rollback-rate",) and not rollback_ids:
            errors.append({
                "scope": "policies",
                "record": alert.get("alert_id", "<unknown>"),
                "error": (
                    "monitoring inputs inconsistent: rollback-rate policy is "
                    "not supported by any rollback audits"
                ),
            })
        elif category in ("excessive-recovery-rate",) and not recoveries:
            errors.append({
                "scope": "policies",
                "record": alert.get("alert_id", "<unknown>"),
                "error": (
                    "monitoring inputs inconsistent: recovery-rate policy is "
                    "not supported by any recovery records"
                ),
            })


# ---------------------------------------------------------------------------
# POLICIES
# ---------------------------------------------------------------------------

def make_policy_id(category, deployment_id=None):
    """Deterministic policy id derived from category and deployment.

    Identical inputs always produce the identical policy id; two policies
    with the same (category, deployment_id) collide and are rejected as
    duplicates.
    """
    seed = category
    if deployment_id:
        seed += f"|{deployment_id}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:10]
    return f"policy-{digest}"


def duplicate_policy_ids(entries):
    """Return the policy ids that would be duplicated."""
    seen = {}
    duplicates = []

    for entry in entries:
        policy_id = entry["policy_id"]
        if policy_id in seen:
            duplicates.append(policy_id)
        else:
            seen[policy_id] = True

    return sorted(duplicates)


def evaluate_policy(alert, active_loop, policy_timestamp):
    """Map one active alert to its deterministic remediation action."""
    category = alert["category"]
    severity = alert["severity"]
    deployment_id = alert.get("deployment_id")
    action = ACTION_BY_SEVERITY[category][severity]

    return {
        "policy_id": make_policy_id(category, deployment_id),
        "timestamp": policy_timestamp,
        "triggering_alert": alert["alert_id"],
        "category": category,
        "severity": severity,
        "deployment_id": deployment_id,
        "loop_id": alert.get("loop_id", active_loop),
        "action": action,
        "reason": (
            f"Triggered by {severity} alert {alert['alert_id']} "
            f"({category}): {alert['message']}"
        ),
        "recommended_resolution": RECOMMENDED_RESOLUTIONS[category],
    }


def build_policies(alerts, active_loop, policy_timestamp):
    """Evaluate every active alert and sort deterministically."""
    entries = [
        evaluate_policy(alert, active_loop, policy_timestamp)
        for alert in alerts
    ]
    entries.sort(key=lambda entry: (
        SEVERITY_RANK[entry["severity"]],
        entry["policy_id"],
    ))
    return entries


def build_policy_report(alerts_report, metrics_report, entries,
                        policy_timestamp):
    """Build the deterministic deployment policy report."""
    active_loop = metrics_report.get("active_loop")
    actions = sorted({entry["action"] for entry in entries})
    blocked = sorted({
        entry["deployment_id"]
        for entry in entries
        if entry["action"] == "BLOCK_DEPLOYMENT"
        and entry.get("deployment_id")
    })
    paused = any(
        entry["action"] == "PAUSE_DEPLOYMENTS" for entry in entries
    )

    return {
        "report_id": "deployment-policy",
        "policy_version": POLICY_VERSION,
        "monitoring_version": alerts_report.get("monitoring_version"),
        "policy_timestamp": policy_timestamp,
        "active_loop": active_loop,
        "current_health": metrics_report.get("deployment_health"),
        "mode": "SIMULATION",
        "simulation": True,
        "external_communication": False,
        "paused": paused,
        "blocked_deployments": blocked,
        "recommended_actions": actions,
        "active_policies": entries,
    }


# ---------------------------------------------------------------------------
# EVALUATION
# ---------------------------------------------------------------------------

def evaluate(policy_timestamp=None, out_path=None):
    """Generate the deterministic deployment policy report.

    Reads the M13 metrics report, the M14 alerts report, deployment
    artifacts, deployment audits and recovery records read-only, maps every
    active alert to a remediation action, and writes
    state/reports/deployment-policy.json (or out_path). Raises
    PolicyValidationError when validation fails. No deployment state is
    modified: the engine is advisory only.
    """
    assert_simulation_only()

    if policy_timestamp is None:
        policy_timestamp = now()

    errors = []
    metrics_report = load_metrics_report(errors)
    alerts_report = load_alerts_report(errors)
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
        raise PolicyValidationError(errors)

    active_loop = metrics_report.get("active_loop")

    validate_metrics_report(metrics_report, errors)
    validate_alerts_report(alerts_report, errors)

    alerts = alerts_report.get("active_alerts", [])
    validate_alert_records(alerts, active_loop, errors)
    validate_consistency(
        metrics_report, alerts_report, artifacts, dep_audits, fail_audits,
        rollback_audits, recoveries, errors)

    if errors:
        raise PolicyValidationError(errors)

    entries = build_policies(alerts, active_loop, policy_timestamp)

    duplicates = duplicate_policy_ids(entries)
    if duplicates:
        raise PolicyValidationError([{
            "scope": "policies",
            "record": policy_report_path().name,
            "error": f"duplicate policy IDs would be created: {duplicates}",
        }])

    report_data = build_policy_report(
        alerts_report, metrics_report, entries, policy_timestamp)

    target = Path(out_path) if out_path else policy_report_path()
    save(target, report_data)

    return report_data


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    out_path = None
    policy_timestamp = None

    args = sys.argv[1:]
    index = 0
    while index < len(args):
        if args[index] == "--out" and index + 1 < len(args):
            out_path = args[index + 1]
            index += 2
        elif args[index] == "--timestamp" and index + 1 < len(args):
            policy_timestamp = args[index + 1]
            index += 2
        else:
            print(
                "Usage: python3 -m engine.deployment_policy_engine "
                "[--out PATH] [--timestamp ISO-TIMESTAMP]"
            )
            sys.exit(1)

    try:
        report_data = evaluate(policy_timestamp=policy_timestamp,
                               out_path=out_path)
    except PolicyValidationError as exc:
        print(exc)
        sys.exit(1)

    target = Path(out_path) if out_path else policy_report_path()
    print()
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT POLICY AUTOMATION")
    print()
    print(f"Policy version: {report_data['policy_version']}")
    print(f"Monitoring version: {report_data['monitoring_version']}")
    print(f"Current health: {report_data['current_health']}")
    print(f"Active policies: {len(report_data['active_policies'])}")
    print(f"Recommended actions: {report_data['recommended_actions']}")
    print(f"Blocked deployments: {report_data['blocked_deployments']}")
    print(f"Deployments paused: {report_data['paused']}")
    print(f"Active loop: {report_data['active_loop']}")
    print()
    print(f"Report written: {target}")
    print("Advisory only: no deployment/approval/audit data was modified.")


if __name__ == "__main__":
    main()
