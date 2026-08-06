#!/usr/bin/env python3

"""
Deployment governance, compliance and decision engine: a read-only
advisory layer that evaluates the M15 policy report, the M14 monitoring
report, the M13 metrics report, deployment metrics, deployment audits,
recovery records and approval records, and determines whether each
deployment is GOVERNED, RESTRICTED or BLOCKED according to deterministic
compliance rules.

The governance engine is strictly ADVISORY. It never modifies deployment
state, approval state, audit records, recovery records or the upstream
reports, and never performs external actions. Its only write is the
deterministic governance report (state/reports/deployment-governance.json).

Inputs consumed read-only:
  - state/reports/deployment-policy.json     (M15 policy report)
  - state/reports/deployment-alerts.json     (M14 monitoring report)
  - state/reports/deployment-health.json     (M13 metrics report)
  - deployment metrics   (embedded in the M13 report)
  - deployment audits    (state/audit/deployment-audit-*, failure-audit-*,
                          rollback-audit-*)
  - recovery records     (state/recovery/deployment-recovery-*)
  - approval records     (approvals/*.json, keyed by lead)

Governance rules evaluated per deployment:
  - policy compliance      (M15 actions: BLOCK_DEPLOYMENT, PAUSE_DEPLOYMENTS,
                            REQUIRE_APPROVAL, REQUIRE_REVIEW, NOTIFY, NONE)
  - approval compliance    (queued deployments need approval; executed
                            deployments need approval evidence)
  - audit completeness     (executed deployments need a deployment audit)
  - rollback compliance    (excessive rollback rate pauses deployments)
  - recovery compliance    (excessive recovery rate pauses deployments)
  - monitoring health      (CRITICAL health pauses deployments)
  - deployment readiness   (stale queue, failed deployments)
  - loop provenance        (alerts vs. resolvable project/lead chain)
  - report integrity       (reports validated before evaluation)

Deterministic decision priority (highest first):

  BLOCK             deployment failed or blocked by policy
  RESTRICT          deployment system paused / stale queue critical
  REQUIRE_APPROVAL  deployment queued awaiting Hanif approval
  REQUIRE_REVIEW    audit, approval or provenance compliance gap
  ALLOW             deployment is governed and compliant

Decisions are derived deterministically; governance ids are hashed from
deployment ids; the report is written with sorted keys and an injectable
timestamp so identical inputs produce byte-identical reports.

Validation rejects generation with structured GovernanceValidationError
objects when:
  - the policy report is invalid (missing, corrupted, or incomplete),
  - the monitoring report is invalid (missing, corrupted, or incomplete),
  - the metrics report is invalid (missing, corrupted, or incomplete),
  - duplicate governance IDs would be created,
  - required fields are missing on reports, alerts, policies or records,
  - loop provenance is inconsistent,
  - referenced deployment/approval records cannot be resolved.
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
APPROVALS = ROOT / "approvals"
STATE_FILE = ROOT / "state" / "loop-state.json"
AUDIT_DIR = ROOT / "state" / "audit"
RECOVERY_DIR = ROOT / "state" / "recovery"
REPORTS_DIR = ROOT / "state" / "reports"

# Scoped record prefixes. Only these files are read as deployment state.
DEPLOYMENT_AUDIT_PREFIX = "deployment-audit-"
FAILURE_AUDIT_PREFIX = "failure-audit-"
ROLLBACK_AUDIT_PREFIX = "rollback-audit-"
RECOVERY_PREFIX = "deployment-recovery-"

GOVERNANCE_VERSION = "1.0"

# Fail-closed guard token (mirrors the M13-M15 deployment guards).
GOVERNANCE_READ_ONLY = "DEPLOYMENT GOVERNANCE ENGINE IS READ-ONLY"

SIMULATION_ONLY = True

DECISIONS = ("ALLOW", "REQUIRE_APPROVAL", "REQUIRE_REVIEW", "RESTRICT",
             "BLOCK")

SEVERITIES = ("INFO", "WARNING", "CRITICAL")
SEVERITY_RANK = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}

# The M15 policy action vocabulary consumed by the governance rules.
POLICY_ACTIONS = (
    "NONE",
    "NOTIFY",
    "REQUIRE_APPROVAL",
    "PAUSE_DEPLOYMENTS",
    "REQUIRE_REVIEW",
    "BLOCK_DEPLOYMENT",
)

POLICY_CATEGORIES = {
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

ALERT_CATEGORIES = POLICY_CATEGORIES

DECISION_SEVERITY = {
    "ALLOW": "INFO",
    "REQUIRE_APPROVAL": "WARNING",
    "REQUIRE_REVIEW": "WARNING",
    "RESTRICT": "CRITICAL",
    "BLOCK": "CRITICAL",
}

DECISION_REQUIRED_ACTIONS = {
    "ALLOW": ("PROCEED",),
    "REQUIRE_APPROVAL": ("OBTAIN_APPROVAL",),
    "REQUIRE_REVIEW": ("CONDUCT_REVIEW",),
    "RESTRICT": ("PAUSE_DEPLOYMENT",),
    "BLOCK": ("HOLD_DEPLOYMENT",),
}

GOVERNANCE_STATUS_PRIORITY = (
    "BLOCKED",
    "RESTRICTED",
    "REQUIRES_APPROVAL",
    "REQUIRES_REVIEW",
    "GOVERNED",
)


def assert_simulation_only():
    """Deployment governance must remain simulation-only and fail closed."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Deployment governance engine must remain "
            "simulation-only."
        )


class GovernanceValidationError(Exception):
    """Raised when governance inputs fail validation.

    Carries the full structured error list so callers and dashboards can
    surface every problem, not just the first one.
    """

    def __init__(self, errors):
        self.errors = errors
        super().__init__(self._format(errors))

    @staticmethod
    def _format(errors):
        lines = [
            "GOVERNANCE VALIDATION ERROR: "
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


def policy_report_path():
    return REPORTS_DIR / "deployment-policy.json"


def alerts_report_path():
    return REPORTS_DIR / "deployment-alerts.json"


def metrics_report_path():
    return REPORTS_DIR / "deployment-health.json"


def governance_report_path():
    return REPORTS_DIR / "deployment-governance.json"


# ---------------------------------------------------------------------------
# SCOPED RECORD LOADING (mirrors the M13-M15 engines)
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


def load_approval_records(errors):
    """Load approval records from approvals/*.json (schema excluded)."""
    if not APPROVALS.exists():
        return []

    records = []

    for path in sorted(APPROVALS.glob("*.json")):
        if path.name == "approval-schema.json":
            continue

        try:
            data = load(path)
        except Exception as exc:
            errors.append({
                "scope": "approvals",
                "record": path.name,
                "error": f"corrupted approval record: {exc}",
            })
            continue

        if not isinstance(data, dict):
            errors.append({
                "scope": "approvals",
                "record": path.name,
                "error": "record is not a JSON object",
            })
            continue

        records.append(data)

    return records


# ---------------------------------------------------------------------------
# REPORT LOADING + VALIDATION
# ---------------------------------------------------------------------------

def load_policy_report(errors):
    """Load the M15 deployment policy report (required governance input)."""
    path = policy_report_path()

    if not path.exists():
        errors.append({
            "scope": "policy-report",
            "record": path.name,
            "error": "required governance input missing: policy report",
        })
        return None

    try:
        report = load(path)
    except Exception as exc:
        errors.append({
            "scope": "policy-report",
            "record": path.name,
            "error": (
                "corrupted policy report (category corrupted-policy-report, "
                f"policy action BLOCK_DEPLOYMENT): {exc}"
            ),
        })
        return None

    if not isinstance(report, dict):
        errors.append({
            "scope": "policy-report",
            "record": path.name,
            "error": (
                "corrupted policy report (category corrupted-policy-report, "
                "policy action BLOCK_DEPLOYMENT): report is not a JSON object"
            ),
        })
        return None

    return report


def load_alerts_report(errors):
    """Load the M14 deployment alerts report (required governance input)."""
    path = alerts_report_path()

    if not path.exists():
        errors.append({
            "scope": "monitoring-report",
            "record": path.name,
            "error": "required governance input missing: monitoring report",
        })
        return None

    try:
        report = load(path)
    except Exception as exc:
        errors.append({
            "scope": "monitoring-report",
            "record": path.name,
            "error": (
                "corrupted monitoring report (category "
                f"corrupted-monitoring-report): {exc}"
            ),
        })
        return None

    if not isinstance(report, dict):
        errors.append({
            "scope": "monitoring-report",
            "record": path.name,
            "error": (
                "corrupted monitoring report (category "
                "corrupted-monitoring-report): report is not a JSON object"
            ),
        })
        return None

    return report


def load_metrics_report(errors):
    """Load the M13 deployment health report (required governance input)."""
    path = metrics_report_path()

    if not path.exists():
        errors.append({
            "scope": "metrics-report",
            "record": path.name,
            "error": "required governance input missing: metrics report",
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


def _validate_required(report, fields, scope, name, errors):
    for field in fields:
        if field not in report:
            errors.append({
                "scope": scope,
                "record": name,
                "error": f"{scope} missing required field: {field}",
            })


def validate_policy_report(report, errors):
    _validate_required(
        report,
        ("report_id", "policy_version", "monitoring_version",
         "policy_timestamp", "active_loop", "current_health", "paused",
         "blocked_deployments", "recommended_actions", "active_policies"),
        "policy report", policy_report_path().name, errors)

    if report.get("active_policies") is not None and not isinstance(
            report.get("active_policies"), list):
        errors.append({
            "scope": "policy report",
            "record": policy_report_path().name,
            "error": "policy report active_policies field is not a list",
        })

    if report.get("blocked_deployments") is not None and not isinstance(
            report.get("blocked_deployments"), list):
        errors.append({
            "scope": "policy report",
            "record": policy_report_path().name,
            "error": "policy report blocked_deployments field is not a list",
        })


def validate_alerts_report(report, errors):
    _validate_required(
        report,
        ("report_id", "monitoring_version", "monitoring_timestamp",
         "active_loop", "current_health", "alert_counts", "active_alerts"),
        "monitoring report", alerts_report_path().name, errors)

    if report.get("active_alerts") is not None and not isinstance(
            report.get("active_alerts"), list):
        errors.append({
            "scope": "monitoring report",
            "record": alerts_report_path().name,
            "error": "monitoring report active_alerts field is not a list",
        })

    if report.get("alert_counts") is not None and not isinstance(
            report.get("alert_counts"), dict):
        errors.append({
            "scope": "monitoring report",
            "record": alerts_report_path().name,
            "error": "monitoring report alert_counts field is not an object",
        })


def validate_metrics_report(report, errors):
    _validate_required(
        report,
        ("deployment_health", "success_rate", "rollback_rate",
         "recovery_rate", "approval_rejection_rate",
         "current_deployment_queue", "active_loop", "timestamp", "metrics"),
        "metrics report", metrics_report_path().name, errors)

    if report.get("metrics") is not None and not isinstance(
            report.get("metrics"), dict):
        errors.append({
            "scope": "metrics report",
            "record": metrics_report_path().name,
            "error": "metrics report metrics field is not an object",
        })


def validate_alerts(alerts, active_loop, errors):
    """Validate the shape and taxonomy of every active alert."""
    for alert in alerts:
        if not isinstance(alert, dict):
            errors.append({
                "scope": "monitoring report",
                "record": alerts_report_path().name,
                "error": "active alert is not a JSON object",
            })
            continue

        alert_id = alert.get("alert_id", "<unknown>")

        for field in ("alert_id", "timestamp", "severity", "category",
                      "deployment_id", "loop_id", "message",
                      "recommended_action"):
            if field not in alert:
                errors.append({
                    "scope": "monitoring report",
                    "record": alert_id,
                    "error": f"alert missing required field: {field}",
                })

        if alert.get("severity") not in SEVERITIES:
            errors.append({
                "scope": "monitoring report",
                "record": alert_id,
                "error": f"unknown alert severity: {alert.get('severity')!r}",
            })

        if alert.get("category") not in ALERT_CATEGORIES:
            errors.append({
                "scope": "monitoring report",
                "record": alert_id,
                "error": f"unknown alert category: {alert.get('category')!r}",
            })

        if active_loop is not None and alert.get("loop_id") != active_loop:
            errors.append({
                "scope": "policies",
                "record": alert_id,
                "error": (
                    "governance inputs inconsistent: alert loop_id "
                    f"{alert.get('loop_id')!r} does not match the active "
                    f"loop {active_loop!r}"
                ),
            })


def validate_policies(policies, active_loop, errors):
    """Validate the shape and taxonomy of every active policy entry."""
    for policy in policies:
        if not isinstance(policy, dict):
            errors.append({
                "scope": "policy report",
                "record": policy_report_path().name,
                "error": "active policy is not a JSON object",
            })
            continue

        policy_id = policy.get("policy_id", "<unknown>")

        for field in ("policy_id", "timestamp", "triggering_alert",
                      "category", "severity", "deployment_id", "loop_id",
                      "action", "reason", "recommended_resolution"):
            if field not in policy:
                errors.append({
                    "scope": "policy report",
                    "record": policy_id,
                    "error": f"policy entry missing required field: {field}",
                })

        if policy.get("action") not in POLICY_ACTIONS:
            errors.append({
                "scope": "policy report",
                "record": policy_id,
                "error": f"unknown policy action: {policy.get('action')!r}",
            })

        if policy.get("severity") not in SEVERITIES:
            errors.append({
                "scope": "policy report",
                "record": policy_id,
                "error": f"unknown policy severity: {policy.get('severity')!r}",
            })

        if active_loop is not None and policy.get("loop_id") != active_loop:
            errors.append({
                "scope": "policies",
                "record": policy_id,
                "error": (
                    "governance inputs inconsistent: policy loop_id "
                    f"{policy.get('loop_id')!r} does not match the active "
                    f"loop {active_loop!r}"
                ),
            })


def validate_approval_records(records, active_loop, errors):
    """Validate approval records and resolve their lead references."""
    lead_ids = set()

    for path in sorted(LEADS.glob("*.json")) if LEADS.exists() else []:
        try:
            lead = load(path)
        except Exception:
            continue
        lead_ids.add(lead.get("lead_id"))

    for record in records:
        approval_id = record.get("approval_id", "<unknown>")

        for field in ("approval_id", "lead_id", "loop_id", "status"):
            if record.get(field) in (None, ""):
                errors.append({
                    "scope": "approvals",
                    "record": approval_id,
                    "error": f"approval record missing required field: {field}",
                })

        if (record.get("status") is not None
                and record.get("status") not in (
                    "APPROVED", "REJECTED", "PENDING_APPROVAL")):
            errors.append({
                "scope": "approvals",
                "record": approval_id,
                "error": f"invalid approval status: {record.get('status')!r}",
            })

        if (active_loop is not None and record.get("loop_id") is not None
                and record.get("loop_id") != active_loop):
            errors.append({
                "scope": "approvals",
                "record": approval_id,
                "error": (
                    "loop provenance is inconsistent: approval record loop "
                    f"{record.get('loop_id')!r} does not match the active "
                    f"loop {active_loop!r}"
                ),
            })

        lead_id = record.get("lead_id")
        if lead_id and lead_id not in lead_ids:
            errors.append({
                "scope": "approvals",
                "record": approval_id,
                "error": (
                    "referenced approval record cannot be resolved: "
                    f"unknown lead {lead_id!r}"
                ),
            })


def validate_records(artifacts, dep_audits, fail_audits, rollback_audits,
                     recoveries, active_loop, errors):
    """Validate scoped records and resolve every deployment reference."""
    artifact_ids = {
        deployment.get("deployment_id")
        for deployment in artifacts
        if deployment.get("deployment_id")
    }

    for records, scope, fields in (
            (dep_audits, "audit/deployment-audit",
             ("deployment_id", "result", "loop_id", "created_at")),
            (fail_audits, "audit/failure-audit",
             ("deployment_id", "operation_type", "result", "loop_id",
              "created_at")),
            (rollback_audits, "audit/rollback-audit",
             ("deployment_id", "operation_type", "result", "loop_id",
              "created_at")),
            (recoveries, "recovery/deployment-recovery",
             ("deployment_id", "status", "loop_id"))):
        for record in records:
            deployment_id = record.get("deployment_id", "<unknown>")
            name = deployment_id

            for field in fields:
                if record.get(field) in (None, ""):
                    errors.append({
                        "scope": scope,
                        "record": name,
                        "error": f"required field missing: {field}",
                    })

            if deployment_id not in artifact_ids:
                errors.append({
                    "scope": scope,
                    "record": name,
                    "error": (
                        "referenced deployment record cannot be resolved: "
                        f"unknown deployment {deployment_id!r}"
                    ),
                })


def validate_loop_provenance(artifacts, active_loop, errors):
    """Every deployment must resolve project -> lead -> loop."""
    for deployment in artifacts:
        deployment_id = deployment.get("deployment_id", "<unknown>")
        resolved_loop = resolve_deployment_loop(deployment)

        if resolved_loop is None:
            errors.append({
                "scope": "deployments",
                "record": deployment_id,
                "error": (
                    "loop provenance is inconsistent: project/lead chain "
                    "does not resolve to a loop"
                ),
            })
        elif active_loop is not None and resolved_loop != active_loop:
            errors.append({
                "scope": "deployments",
                "record": deployment_id,
                "error": (
                    "loop provenance is inconsistent: deployment resolves "
                    f"to loop {resolved_loop!r} but the active loop is "
                    f"{active_loop!r}"
                ),
            })


def validate_report_consistency(metrics_report, alerts_report,
                                policy_report, errors):
    """Cross-check loop and health agreement across the three reports."""
    metrics_loop = metrics_report.get("active_loop")
    alerts_loop = alerts_report.get("active_loop")
    policy_loop = policy_report.get("active_loop")

    loops = {
        loop for loop in (metrics_loop, alerts_loop, policy_loop)
        if loop is not None
    }
    if len(loops) > 1:
        errors.append({
            "scope": "policies",
            "record": policy_report_path().name,
            "error": (
                "governance inputs inconsistent: reports disagree on the "
                f"active loop {sorted(map(str, loops))}"
            ),
        })

    healths = {
        health for health in (
            metrics_report.get("deployment_health"),
            alerts_report.get("current_health"),
            policy_report.get("current_health"),
        )
        if health is not None
    }
    if len(healths) > 1:
        errors.append({
            "scope": "policies",
            "record": policy_report_path().name,
            "error": (
                "governance inputs inconsistent: reports disagree on the "
                f"current health {sorted(healths)}"
            ),
        })


# ---------------------------------------------------------------------------
# GOVERNANCE DECISIONS
# ---------------------------------------------------------------------------

def make_governance_id(deployment_id):
    """Deterministic governance id derived from a deployment id."""
    digest = hashlib.sha256(str(deployment_id).encode("utf-8")).hexdigest()[:10]
    return f"governance-{digest}"


def duplicate_governance_ids(decisions):
    """Return the governance ids that would be duplicated."""
    seen = {}
    duplicates = []

    for decision in decisions:
        governance_id = decision["governance_id"]
        if governance_id in seen:
            duplicates.append(governance_id)
        else:
            seen[governance_id] = True

    return sorted(duplicates)


def _policy_ids_for(deployment_id, policies):
    """Policy ids relevant to a deployment.

    Includes deployment-scoped policies plus system-wide constraining
    policies (every action except NONE).
    """
    constraining = {
        "PAUSE_DEPLOYMENTS", "REQUIRE_APPROVAL", "REQUIRE_REVIEW",
        "BLOCK_DEPLOYMENT", "NOTIFY",
    }

    ids = set()

    for policy in policies:
        if policy.get("deployment_id") == deployment_id:
            ids.add(policy["policy_id"])
        elif policy.get("deployment_id") is None \
                and policy.get("action") in constraining:
            ids.add(policy["policy_id"])

    return sorted(ids)


def decide(deployment, policies_by_deployment, alerts_by_deployment,
           system_paused, health, blocked_deployments, has_audit,
           approval_status, governance_timestamp, active_loop):
    """Compute the deterministic governance decision for one deployment."""
    deployment_id = deployment["deployment_id"]
    status = deployment.get("status")

    deployment_policies = policies_by_deployment.get(deployment_id, [])
    system_policies = policies_by_deployment.get(None, [])
    all_policies = deployment_policies + system_policies
    alerts = alerts_by_deployment.get(deployment_id, [])
    policy_ids = _policy_ids_for(deployment_id, all_policies)

    conditions = {
        "failed": status == "FAILED",
        "policy_block": (
            deployment_id in blocked_deployments
            or any(p.get("action") == "BLOCK_DEPLOYMENT"
                   for p in deployment_policies)
        ),
        "system_paused": system_paused,
        "critical_health": health == "CRITICAL",
        "stale_critical": any(
            a.get("category") == "stale-deployment-queue"
            and a.get("severity") == "CRITICAL"
            for a in alerts
        ),
        "queued": status == "READY_FOR_HANIF_APPROVAL",
        "require_approval": any(
            p.get("action") == "REQUIRE_APPROVAL"
            for p in deployment_policies
        ),
        "missing_audit": (
            status in ("APPROVED_FOR_DEPLOYMENT", "FAILED")
            and not has_audit.get(deployment_id)
        ),
        "provenance_warning": any(
            a.get("category") == "inconsistent-loop-provenance"
            for a in alerts
        ),
        "require_review": any(
            p.get("action") == "REQUIRE_REVIEW"
            for p in deployment_policies
        ),
        "approval_noncompliant": (
            status != "READY_FOR_HANIF_APPROVAL"
            and approval_status.get(deployment_id) == "NON_COMPLIANT"
        ),
        "approval_gap": (
            status == "APPROVED_FOR_DEPLOYMENT"
            and approval_status.get(deployment_id) == "NO_EVIDENCE"
        ),
    }

    if conditions["failed"] or conditions["policy_block"]:
        decision = "BLOCK"
    elif (conditions["system_paused"] or conditions["critical_health"]
          or conditions["stale_critical"]):
        decision = "RESTRICT"
    elif conditions["queued"] or conditions["require_approval"]:
        decision = "REQUIRE_APPROVAL"
    elif (conditions["missing_audit"] or conditions["provenance_warning"]
          or conditions["require_review"]
          or conditions["approval_noncompliant"]
          or conditions["approval_gap"]):
        decision = "REQUIRE_REVIEW"
    else:
        decision = "ALLOW"

    parts = []
    if conditions["failed"]:
        parts.append("deployment status FAILED")
    if conditions["policy_block"]:
        parts.append("policy requires BLOCK_DEPLOYMENT")
    if conditions["system_paused"] or conditions["critical_health"]:
        parts.append("monitoring health is CRITICAL or system paused")
    if conditions["stale_critical"]:
        parts.append("stale deployment queue is critical")
    if conditions["queued"]:
        parts.append("deployment queued awaiting Hanif approval")
    if conditions["require_approval"]:
        parts.append("policy requires approval")
    if conditions["missing_audit"]:
        parts.append("execution audit missing")
    if conditions["provenance_warning"]:
        parts.append("loop provenance warning")
    if conditions["require_review"]:
        parts.append("policy requires review")
    if conditions["approval_noncompliant"]:
        parts.append("approval record is not APPROVED")
    if conditions["approval_gap"]:
        parts.append("approval evidence missing")
    if decision == "ALLOW":
        parts.append("deployment is compliant and governed")

    reason = f"{deployment_id} {decision}: " + "; ".join(parts) + "."

    return {
        "governance_id": make_governance_id(deployment_id),
        "timestamp": governance_timestamp,
        "deployment_id": deployment_id,
        "loop_id": active_loop,
        "policy_ids": policy_ids,
        "decision": decision,
        "severity": DECISION_SEVERITY[decision],
        "reason": reason,
        "required_actions": list(DECISION_REQUIRED_ACTIONS[decision]),
    }


# ---------------------------------------------------------------------------
# GOVERNANCE EVALUATION
# ---------------------------------------------------------------------------

def _approval_status_by_deployment(artifacts, approval_records):
    """Approval evidence for every deployment.

    COMPLIANT    -> approval record (if any) is APPROVED and/or the
                    deployment carries an APPROVED deployment audit.
    NO_EVIDENCE  -> executed deployment has neither an APPROVED deployment
                    audit nor an APPROVED approval record for its lead.
    NON_COMPLIANT-> an approval record exists for the lead but is not
                    APPROVED (pending/rejected).
    PENDING      -> deployment is still queued awaiting approval.
    """
    status_by_deployment = {}

    # APPROVED deployment audits are folded in by go() after the audit
    # records are loaded; start with an empty evidence set here.
    approved_audit_ids = set()

    records_by_lead = {}
    for record in approval_records:
        lead_id = record.get("lead_id")
        if lead_id:
            records_by_lead.setdefault(lead_id, []).append(record)

    for deployment in artifacts:
        deployment_id = deployment["deployment_id"]
        status = deployment.get("status")

        if status == "READY_FOR_HANIF_APPROVAL":
            status_by_deployment[deployment_id] = "PENDING"
            continue

        project_id = deployment.get("project_id", "").strip()
        lead_id = ""
        project_path = CLIENTS / f"{project_id}.json"
        if project_id and project_path.exists():
            try:
                lead_id = load(project_path).get("lead_id", "")
            except Exception:
                lead_id = ""

        lead_records = records_by_lead.get(lead_id) or []
        any_approved = any(
            record.get("status") == "APPROVED"
            for record in lead_records
        )

        if lead_records and not any_approved:
            status_by_deployment[deployment_id] = "NON_COMPLIANT"
            continue

        has_approved_audit = deployment_id in approved_audit_ids

        if has_approved_audit or any_approved:
            status_by_deployment[deployment_id] = "COMPLIANT"
        else:
            status_by_deployment[deployment_id] = "NO_EVIDENCE"

    return status_by_deployment


def go(governance_timestamp=None, out_path=None):
    """Generate the deterministic deployment governance report.

    Reads the M15 policy report, the M14 monitoring report, the M13 metrics
    report, deployment artifacts, deployment audits, recovery records and
    approval records read-only, computes the governance decision for every
    deployment, and writes state/reports/deployment-governance.json (or
    out_path). Raises GovernanceValidationError when validation fails. No
    deployment state is modified: the engine is advisory only.
    """
    assert_simulation_only()

    if governance_timestamp is None:
        governance_timestamp = now()

    errors = []
    policy_report = load_policy_report(errors)
    alerts_report = load_alerts_report(errors)
    metrics_report = load_metrics_report(errors)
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
    approval_records = load_approval_records(errors)

    if errors:
        raise GovernanceValidationError(errors)

    active_loop = metrics_report.get("active_loop")

    validate_metrics_report(metrics_report, errors)
    validate_alerts_report(alerts_report, errors)
    validate_policy_report(policy_report, errors)

    alerts = alerts_report.get("active_alerts", [])
    policies = policy_report.get("active_policies", [])
    validate_alerts(alerts, active_loop, errors)
    validate_policies(policies, active_loop, errors)
    validate_approval_records(approval_records, active_loop, errors)
    validate_records(artifacts, dep_audits, fail_audits, rollback_audits,
                     recoveries, active_loop, errors)
    validate_loop_provenance(artifacts, active_loop, errors)
    validate_report_consistency(metrics_report, alerts_report,
                                policy_report, errors)

    if errors:
        raise GovernanceValidationError(errors)

    # Context for decisions.
    alerts_by_deployment = {}
    for alert in alerts:
        deployment_id = alert.get("deployment_id")
        if deployment_id:
            alerts_by_deployment.setdefault(deployment_id, []).append(alert)

    policies_by_deployment = {}
    for policy in policies:
        deployment_id = policy.get("deployment_id")
        policies_by_deployment.setdefault(deployment_id, []).append(policy)

    has_audit = {
        deployment["deployment_id"]: False
        for deployment in artifacts
    }
    for record in dep_audits:
        deployment_id = record.get("deployment_id")
        if deployment_id in has_audit:
            has_audit[deployment_id] = True

    approved_audit_ids = {
        record.get("deployment_id")
        for record in dep_audits
        if record.get("result") == "APPROVED"
    }

    approval_status = _approval_status_by_deployment(
        artifacts, approval_records)

    # Fold the approved-audit evidence into the approval status map.
    for deployment_id in approved_audit_ids:
        if deployment_id in approval_status \
                and approval_status[deployment_id] in (
                    "NO_EVIDENCE", "COMPLIANT"):
            approval_status[deployment_id] = "COMPLIANT"

    blocked_deployments = {
        deployment_id for deployment_id
        in (policy_report.get("blocked_deployments") or [])
    }

    decisions = [
        decide(
            deployment,
            policies_by_deployment,
            alerts_by_deployment,
            bool(policy_report.get("paused")),
            policy_report.get("current_health"),
            blocked_deployments,
            has_audit,
            approval_status,
            governance_timestamp,
            active_loop,
        )
        for deployment in sorted(
            artifacts,
            key=lambda d: (d.get("deployment_id") or ""),
        )
    ]

    duplicates = duplicate_governance_ids(decisions)
    if duplicates:
        raise GovernanceValidationError([{
            "scope": "policies",
            "record": governance_report_path().name,
            "error": f"duplicate governance IDs would be created: {duplicates}",
        }])

    decisions.sort(key=lambda d: (
        SEVERITY_RANK[d["severity"]],
        d["deployment_id"],
    ))

    blocked = sorted(
        d["deployment_id"] for d in decisions if d["decision"] == "BLOCK"
    )
    restricted = sorted(
        d["deployment_id"] for d in decisions
        if d["decision"] == "RESTRICT"
    )
    pending_reviews = sorted(
        d["deployment_id"] for d in decisions
        if d["decision"] in ("REQUIRE_APPROVAL", "REQUIRE_REVIEW")
    )

    if not decisions:
        governance_status = "INACTIVE"
    else:
        governance_status = "GOVERNED"
        for candidate in GOVERNANCE_STATUS_PRIORITY:
            if candidate == "BLOCKED" and blocked:
                governance_status = "BLOCKED"
                break
            if candidate == "RESTRICTED" and restricted:
                governance_status = "RESTRICTED"
                break
            if candidate == "REQUIRES_APPROVAL" and any(
                    d["decision"] == "REQUIRE_APPROVAL"
                    for d in decisions):
                governance_status = "REQUIRES_APPROVAL"
                break
            if candidate == "REQUIRES_REVIEW" and any(
                    d["decision"] == "REQUIRE_REVIEW"
                    for d in decisions):
                governance_status = "REQUIRES_REVIEW"
                break

    metrics = metrics_report.get("metrics") or {}

    report_data = {
        "report_id": "deployment-governance",
        "governance_version": GOVERNANCE_VERSION,
        "policy_version": policy_report.get("policy_version"),
        "monitoring_version": policy_report.get("monitoring_version"),
        "governance_timestamp": governance_timestamp,
        "active_loop": active_loop,
        "mode": "SIMULATION",
        "simulation": True,
        "external_communication": False,
        "governance_status": governance_status,
        "deployment_decisions": decisions,
        "blocked_deployments": blocked,
        "restricted_deployments": restricted,
        "pending_reviews": pending_reviews,
        "policy_summary": {
            "policy_version": policy_report.get("policy_version"),
            "current_health": policy_report.get("current_health"),
            "paused": bool(policy_report.get("paused")),
            "active_policies": len(policies),
            "recommended_actions": sorted(
                policy_report.get("recommended_actions") or []
            ),
            "blocked_deployments": sorted(
                policy_report.get("blocked_deployments") or []
            ),
        },
        "monitoring_summary": {
            "monitoring_version": alerts_report.get("monitoring_version"),
            "monitoring_timestamp": alerts_report.get("monitoring_timestamp"),
            "alert_counts": dict(alerts_report.get("alert_counts") or {}),
            "active_alerts": len(alerts),
            "total_deployments": metrics.get("total_deployments"),
        },
    }

    target = Path(out_path) if out_path else governance_report_path()
    save(target, report_data)

    return report_data


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    out_path = None
    governance_timestamp = None

    args = sys.argv[1:]
    index = 0
    while index < len(args):
        if args[index] == "--out" and index + 1 < len(args):
            out_path = args[index + 1]
            index += 2
        elif args[index] == "--timestamp" and index + 1 < len(args):
            governance_timestamp = args[index + 1]
            index += 2
        else:
            print(
                "Usage: python3 -m engine.deployment_governance_engine "
                "[--out PATH] [--timestamp ISO-TIMESTAMP]"
            )
            sys.exit(1)

    try:
        report_data = go(governance_timestamp=governance_timestamp,
                         out_path=out_path)
    except GovernanceValidationError as exc:
        print(exc)
        sys.exit(1)

    target = Path(out_path) if out_path else governance_report_path()
    print()
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT GOVERNANCE")
    print()
    print(f"Governance version: {report_data['governance_version']}")
    print(f"Governance status: {report_data['governance_status']}")
    print(f"Deployment decisions: {len(report_data['deployment_decisions'])}")
    print(f"Blocked deployments: {report_data['blocked_deployments']}")
    print(f"Restricted deployments: {report_data['restricted_deployments']}")
    print(f"Pending reviews: {report_data['pending_reviews']}")
    print(f"Active loop: {report_data['active_loop']}")
    print()
    print(f"Report written: {target}")
    print("Advisory only: no deployment/approval/audit data was modified.")


if __name__ == "__main__":
    main()
