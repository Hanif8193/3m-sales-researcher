#!/usr/bin/env python3

"""
Deployment observability: metrics collection, operational health reporting,
and dashboard-ready summaries.

The metrics engine is strictly READ-ONLY over deployment state and audit
records. It never mutates deployment/project/state/audit/recovery data and
never performs external actions. Its only write is the deterministic health
report (state/reports/deployment-health.json).

Metrics are computed from deployment artifacts (deployments/*.json carrying
a deployment_id), M11 deployment execution audits
(state/audit/deployment-audit-*.json), M12 recovery audits
(state/audit/failure-audit-*.json and rollback-audit-*.json), and M12
recovery records (state/recovery/deployment-recovery-*.json).

Historical audit files from other subsystems (M7 audit-project-*, decision
traces, send/reply audits, checkpoints) are outside scope and are never read.
"""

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

READY_FOR_HANIF_APPROVAL = "READY_FOR_HANIF_APPROVAL"
APPROVED_FOR_DEPLOYMENT = "APPROVED_FOR_DEPLOYMENT"
FAILED = "FAILED"

# Scoped record prefixes. Only these files are read as deployment state.
DEPLOYMENT_AUDIT_PREFIX = "deployment-audit-"
FAILURE_AUDIT_PREFIX = "failure-audit-"
ROLLBACK_AUDIT_PREFIX = "rollback-audit-"
RECOVERY_PREFIX = "deployment-recovery-"

# Fail-closed guard token (mirrors the M11/M12 deployment guards).
METRICS_READ_ONLY = "DEPLOYMENT METRICS ARE READ-ONLY"

SIMULATION_ONLY = True


def assert_simulation_only():
    """Deployment metrics must remain simulation-only and fail closed."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Deployment metrics engine must remain "
            "simulation-only."
        )


class MetricsValidationError(Exception):
    """Raised when deployment state/audit sources fail validation.

    Carries the full structured error list so callers and dashboards can
    surface every problem, not just the first one.
    """

    def __init__(self, errors):
        self.errors = errors
        super().__init__(self._format(errors))

    @staticmethod
    def _format(errors):
        lines = [
            "METRICS VALIDATION ERROR: "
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


def report_path():
    return REPORTS_DIR / "deployment-health.json"


# ---------------------------------------------------------------------------
# SCOPED RECORD LOADING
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

        data["_file"] = path.name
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
# VALIDATION
# ---------------------------------------------------------------------------

def _validate_required(record, fields, scope, name, errors):
    for field in fields:
        if record.get(field) in (None, ""):
            errors.append({
                "scope": scope,
                "record": name,
                "error": f"required field missing: {field}",
            })


def validate_sources(artifacts, dep_audits, fail_audits, rollback_audits,
                     recoveries):
    """Validate deployment state/audit sources before computing metrics.

    Rejects: corrupted records, missing required fields, duplicated
    deployment IDs, and inconsistent loop provenance.
    """
    errors = []

    if not STATE_FILE.exists():
        return [{
            "scope": "state",
            "record": "loop-state.json",
            "error": "state file is missing (no active loop)",
        }]

    try:
        state = load(STATE_FILE)
    except Exception as exc:
        return [{
            "scope": "state",
            "record": "loop-state.json",
            "error": f"corrupted state file: {exc}",
        }]

    if not isinstance(state, dict) or state.get("loop_id") is None:
        return [{
            "scope": "state",
            "record": "loop-state.json",
            "error": "state file is missing its loop_id",
        }]

    active_loop = state["loop_id"]

    for deployment in artifacts:
        name = deployment.get("deployment_id", "<unknown>")
        _validate_required(
            deployment, ("deployment_id", "project_id", "status"),
            "deployments", name, errors)

    seen_artifact_ids = {}
    for deployment in artifacts:
        deployment_id = deployment.get("deployment_id")
        if not deployment_id:
            continue

        if deployment_id in seen_artifact_ids:
            errors.append({
                "scope": "deployments",
                "record": deployment_id,
                "error": (
                    "duplicated deployment ID: already defined by artifact "
                    f"{seen_artifact_ids[deployment_id]}"
                ),
            })
        else:
            seen_artifact_ids[deployment_id] = deployment.get("_file", "")

    # Loop provenance: every deployment must resolve project -> lead -> loop.
    for deployment in artifacts:
        deployment_id = deployment.get("deployment_id")
        if not deployment_id:
            continue

        resolved_loop = resolve_deployment_loop(deployment)
        if resolved_loop is None:
            errors.append({
                "scope": "deployments",
                "record": deployment_id,
                "error": "loop provenance is inconsistent: project/lead "
                         "chain does not resolve to a loop",
            })

    # Loop provenance: every audit/recovery record must match the loop its
    # deployment resolves to.
    resolved_by_id = {
        deployment.get("deployment_id"): resolve_deployment_loop(deployment)
        for deployment in artifacts
        if deployment.get("deployment_id")
    }

    for records, scope in (
            (dep_audits, "audit/deployment-audit"),
            (fail_audits, "audit/failure-audit"),
            (rollback_audits, "audit/rollback-audit"),
            (recoveries, "recovery/deployment-recovery")):
        for record in records:
            deployment_id = record.get("deployment_id")
            record_name = deployment_id or "<unknown>"

            if deployment_id not in resolved_by_id:
                errors.append({
                    "scope": scope,
                    "record": record_name,
                    "error": "references unknown deployment (no matching "
                             "deployment artifact)",
                })
                continue

            resolved_loop = resolved_by_id[deployment_id]
            record_loop = record.get("loop_id")

            if record_loop != resolved_loop:
                errors.append({
                    "scope": scope,
                    "record": record_name,
                    "error": (
                        "loop provenance is inconsistent: record loop "
                        f"{record_loop!r} but deployment resolves to loop "
                        f"{resolved_loop!r}"
                    ),
                })

    return errors


def validate_required_fields(dep_audits, fail_audits, rollback_audits,
                             recoveries, errors):
    """Enforce required fields on every scoped record."""
    for record in dep_audits:
        name = record.get("deployment_id", "<unknown>")
        _validate_required(
            record,
            ("deployment_id", "result", "loop_id", "created_at"),
            "audit/deployment-audit", name, errors)
        if (record.get("result") is not None
                and record.get("result") not in ("APPROVED", "REJECTED")):
            errors.append({
                "scope": "audit/deployment-audit",
                "record": name,
                "error": f"invalid result: {record.get('result')!r}",
            })

    for record in fail_audits + rollback_audits:
        name = record.get("deployment_id", "<unknown>")
        _validate_required(
            record,
            ("deployment_id", "operation_type", "result", "loop_id",
             "created_at"),
            "audit/recovery-audit", name, errors)
        if (record.get("operation_type") is not None
                and record.get("operation_type") not in (
                    "FAILURE_RECORDED", "ROLLBACK")):
            errors.append({
                "scope": "audit/recovery-audit",
                "record": name,
                "error": (
                    f"invalid operation_type: {record.get('operation_type')!r}"
                ),
            })
        if (record.get("result") is not None
                and record.get("result") not in ("SUCCESS", "REJECTED")):
            errors.append({
                "scope": "audit/recovery-audit",
                "record": name,
                "error": f"invalid result: {record.get('result')!r}",
            })

    for record in recoveries:
        name = record.get("deployment_id", "<unknown>")
        _validate_required(
            record, ("deployment_id", "status", "loop_id"),
            "recovery/deployment-recovery", name, errors)
        if (record.get("status") is not None
                and record.get("status") not in ("FAILED", "ROLLED_BACK")):
            errors.append({
                "scope": "recovery/deployment-recovery",
                "record": name,
                "error": f"invalid status: {record.get('status')!r}",
            })

    return errors


# ---------------------------------------------------------------------------
# METRICS COMPUTATION
# ---------------------------------------------------------------------------

def _deployment_status_by_id(artifacts):
    return {
        deployment.get("deployment_id"): deployment.get("status")
        for deployment in artifacts
        if deployment.get("deployment_id")
    }


def compute_metrics(artifacts, dep_audits, fail_audits, rollback_audits,
                    recoveries):
    """Compute the deployment metrics summary from state/audit records."""
    status_by_id = _deployment_status_by_id(artifacts)

    approved_audit_ids = {
        record["deployment_id"]
        for record in dep_audits
        if record.get("result") == "APPROVED"
    }
    rejected_audit_ids = {
        record["deployment_id"]
        for record in dep_audits
        if record.get("result") == "REJECTED"
    }
    failure_ids = {
        record["deployment_id"]
        for record in fail_audits
        if record.get("operation_type") == "FAILURE_RECORDED"
        and record.get("result") == "SUCCESS"
    }

    total_deployments = len(artifacts)
    queued_ids = sorted(
        deployment_id
        for deployment_id, status in status_by_id.items()
        if status == READY_FOR_HANIF_APPROVAL
    )

    successful_ids = []
    failed_ids = []

    for deployment_id, status in status_by_id.items():
        if deployment_id in failure_ids or status == FAILED:
            failed_ids.append(deployment_id)
        elif status == APPROVED_FOR_DEPLOYMENT \
                or deployment_id in approved_audit_ids:
            successful_ids.append(deployment_id)

    successful_ids.sort()
    failed_ids.sort()

    rollbacks = sum(
        1 for record in rollback_audits
        if record.get("operation_type") == "ROLLBACK"
        and record.get("result") == "SUCCESS"
    )
    approval_rejections = sum(
        1 for record in dep_audits
        if record.get("result") == "REJECTED"
    )
    recoveries_count = len(recoveries)

    durations = []
    for deployment in artifacts:
        prepared_at = parse_iso(deployment.get("prepared_at"))
        approved_at = parse_iso(deployment.get("approved_at"))
        if prepared_at is not None and approved_at is not None:
            durations.append(
                (approved_at - prepared_at).total_seconds()
            )

    average_deployment_duration = None
    if durations:
        average_deployment_duration = round(
            sum(durations) / len(durations), 2
        )

    def _best_approved_at(deployment_id):
        timestamps = []
        for deployment in artifacts:
            if deployment.get("deployment_id") == deployment_id:
                approved_at = parse_iso(deployment.get("approved_at"))
                if approved_at is not None:
                    timestamps.append(approved_at)
        for record in dep_audits:
            if (record.get("deployment_id") == deployment_id
                    and record.get("result") == "APPROVED"):
                created_at = parse_iso(record.get("created_at"))
                if created_at is not None:
                    timestamps.append(created_at)
        return max(timestamps) if timestamps else None

    last_successful_deployment = None
    if successful_ids:
        last_successful_deployment = max(
            successful_ids,
            key=lambda deployment_id: (
                _best_approved_at(deployment_id)
                or datetime.min.replace(tzinfo=timezone.utc)
            ),
        )

    def _best_failed_at(deployment_id):
        timestamps = []
        for record in fail_audits:
            if (record.get("deployment_id") == deployment_id
                    and record.get("result") == "SUCCESS"):
                created_at = parse_iso(record.get("created_at"))
                if created_at is not None:
                    timestamps.append(created_at)
        for deployment in artifacts:
            if deployment.get("deployment_id") == deployment_id:
                updated_at = parse_iso(deployment.get("updated_at"))
                if updated_at is not None:
                    timestamps.append(updated_at)
        return max(timestamps) if timestamps else None

    last_failed_deployment = None
    if failed_ids:
        last_failed_deployment = max(
            failed_ids,
            key=lambda deployment_id: (
                _best_failed_at(deployment_id)
                or datetime.min.replace(tzinfo=timezone.utc)
            ),
        )

    return {
        "total_deployments": total_deployments,
        "successful_deployments": len(successful_ids),
        "failed_deployments": len(failed_ids),
        "rejected_deployments": len(rejected_audit_ids),
        "rollbacks": rollbacks,
        "recoveries": recoveries_count,
        "approval_rejections": approval_rejections,
        "queued_deployments": len(queued_ids),
        "average_deployment_duration": average_deployment_duration,
        "last_successful_deployment": last_successful_deployment,
        "last_failed_deployment": last_failed_deployment,
    }


def assess_health(metrics):
    """Deterministic operational health rating from the success rate."""
    total = metrics["total_deployments"]

    if total == 0:
        return "INACTIVE"

    success_rate = metrics["successful_deployments"] / total

    if success_rate >= 0.75:
        return "HEALTHY"
    if success_rate >= 0.5:
        return "DEGRADED"
    return "CRITICAL"


def build_report(metrics, active_loop, generated_at,
                 audit_total, queued_deployments):
    """Build the deterministic operational health report."""
    total = metrics["total_deployments"]

    approval_rejection_rate = round(
        metrics["approval_rejections"] / audit_total, 4
    ) if audit_total else 0.0

    return {
        "report_id": "deployment-health",
        "generated_by": "deployment_metrics_engine",
        "mode": "SIMULATION",
        "simulation": True,
        "external_communication": False,
        "deployment_health": assess_health(metrics),
        "success_rate": round(
            metrics["successful_deployments"] / total, 4) if total else 0.0,
        "rollback_rate": round(
            metrics["rollbacks"] / total, 4) if total else 0.0,
        "recovery_rate": round(
            metrics["recoveries"] / total, 4) if total else 0.0,
        "approval_rejection_rate": approval_rejection_rate,
        "current_deployment_queue": queued_deployments,
        "active_loop": active_loop,
        "timestamp": generated_at,
        "metrics": metrics,
    }


def generate_report(generated_at=None, out_path=None):
    """Generate the deployment health report.

    Reads deployment state/audit records read-only, validates them, and
    writes the deterministic report to state/reports/deployment-health.json
    (or out_path). Raises MetricsValidationError when validation fails.
    """
    assert_simulation_only()

    if generated_at is None:
        generated_at = now()

    errors = []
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

    validate_required_fields(
        dep_audits, fail_audits, rollback_audits, recoveries, errors)
    errors.extend(
        validate_sources(artifacts, dep_audits, fail_audits,
                         rollback_audits, recoveries))

    if errors:
        raise MetricsValidationError(errors)

    state = load(STATE_FILE)
    active_loop = state["loop_id"]

    metrics = compute_metrics(
        artifacts, dep_audits, fail_audits, rollback_audits, recoveries)

    # Approval rejection rate uses the deployment audit total as its
    # denominator; deterministic because it is derived from scoped records.
    audit_total = len(dep_audits)
    queued_deployments = sorted(
        deployment_id
        for deployment_id, status in _deployment_status_by_id(
            artifacts).items()
        if status == READY_FOR_HANIF_APPROVAL
    )

    report = build_report(metrics, active_loop, generated_at,
                          audit_total, queued_deployments)

    target = Path(out_path) if out_path else report_path()
    save(target, report)

    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    out_path = None
    generated_at = None

    args = sys.argv[1:]
    index = 0
    while index < len(args):
        if args[index] == "--out" and index + 1 < len(args):
            out_path = args[index + 1]
            index += 2
        elif args[index] == "--generated-at" and index + 1 < len(args):
            generated_at = args[index + 1]
            index += 2
        else:
            print(
                "Usage: python3 -m engine.deployment_metrics_engine "
                "[--out PATH] [--generated-at ISO-TIMESTAMP]"
            )
            sys.exit(1)

    try:
        report = generate_report(generated_at=generated_at, out_path=out_path)
    except MetricsValidationError as exc:
        print(exc)
        sys.exit(1)

    target = Path(out_path) if out_path else report_path()
    print()
    print("🏢 3M SOFTWARE HOUSE — DEPLOYMENT OBSERVABILITY")
    print()
    print(f"Deployment health: {report['deployment_health']}")
    print(
        f"Success rate: {report['success_rate']} "
        f"(successful {report['metrics']['successful_deployments']} / "
        f"total {report['metrics']['total_deployments']})"
    )
    print(f"Rollback rate: {report['rollback_rate']}")
    print(f"Recovery rate: {report['recovery_rate']}")
    print(f"Approval rejection rate: {report['approval_rejection_rate']}")
    print(f"Deployment queue: {len(report['current_deployment_queue'])}")
    print(f"Active loop: {report['active_loop']}")
    print()
    print(f"Report written: {target}")
    print("Read-only metrics: no deployment/audit data was modified.")


if __name__ == "__main__":
    main()
