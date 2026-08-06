#!/usr/bin/env python3

"""
Deployment governance audit ledger and compliance evidence: a read-only
engine that records every governance decision, policy evaluation, monitoring
outcome and compliance event into an immutable, append-only audit ledger
with a deterministic hash chain, and generates a compliance evidence report.

The audit engine is strictly ADVISORY and READ-ONLY over deployment state,
approval records, audit records, recovery records and the M13-M16 reports.
Its only writes are:
  - state/audit/deployment-governance-audit.json        (append-only ledger)
  - state/reports/deployment-compliance-evidence.json   (deterministic report)

Inputs consumed read-only:
  - state/reports/deployment-governance.json  (M16 governance report)
  - state/reports/deployment-policy.json      (M15 policy report)
  - state/reports/deployment-alerts.json      (M14 monitoring report)
  - state/reports/deployment-health.json      (M13 metrics report)
  - deployment audits   (state/audit/deployment-audit-*, failure-audit-*,
                         rollback-audit-*)
  - recovery records    (state/recovery/deployment-recovery-*)
  - approval records    (approvals/*.json, keyed by lead)

Ledger semantics:
  - one immutable entry per governance decision (per deployment),
  - entries are append-only: prior entries are never modified or deleted,
  - each entry links to its predecessor via previous_audit_hash, forming a
    deterministic SHA-256 hash chain rooted at a fixed genesis hash,
  - re-running with the same timestamp is idempotent (identical audit ids
    are not appended twice); a new timestamp records a new audit event,
  - audit ids and audit hashes are fully deterministic.

Every ledger entry carries:
  audit_id, governance_id, deployment_id, loop_id, timestamp,
  governance_status, decision, severity, triggering_policy_ids,
  triggering_alert_ids, approval_reference, audit_hash, previous_audit_hash.

Validation rejects generation with structured
GovernanceAuditValidationError objects when:
  - the governance/policy/monitoring/metrics report is invalid,
  - duplicate audit IDs exist in the ledger,
  - the existing audit hash chain is broken or tampered,
  - required fields are missing on reports, decisions or ledger entries,
  - deployment references cannot be resolved,
  - governance references (policy ids) cannot be resolved.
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

AUDIT_VERSION = "1.0"
EVIDENCE_VERSION = "1.0"

# Fail-closed guard token (mirrors the M13-M16 deployment guards).
AUDIT_READ_ONLY = "DEPLOYMENT GOVERNANCE AUDIT ENGINE IS READ-ONLY"

SIMULATION_ONLY = True

# Root of the ledger hash chain: every first entry links to this.
GENESIS_AUDIT_HASH = "0" * 64

DECISIONS = ("ALLOW", "REQUIRE_APPROVAL", "REQUIRE_REVIEW", "RESTRICT",
             "BLOCK")

SEVERITIES = ("INFO", "WARNING", "CRITICAL")


def assert_simulation_only():
    """Governance auditing must remain simulation-only and fail closed."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Deployment governance audit engine must "
            "remain simulation-only."
        )


class GovernanceAuditValidationError(Exception):
    """Raised when audit inputs fail validation.

    Carries the full structured error list so callers and dashboards can
    surface every problem, not just the first one.
    """

    def __init__(self, errors):
        self.errors = errors
        super().__init__(self._format(errors))

    @staticmethod
    def _format(errors):
        lines = [
            "GOVERNANCE AUDIT VALIDATION ERROR: "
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


def governance_report_path():
    return REPORTS_DIR / "deployment-governance.json"


def policy_report_path():
    return REPORTS_DIR / "deployment-policy.json"


def alerts_report_path():
    return REPORTS_DIR / "deployment-alerts.json"


def metrics_report_path():
    return REPORTS_DIR / "deployment-health.json"


def ledger_path():
    return AUDIT_DIR / "deployment-governance-audit.json"


def evidence_path():
    return REPORTS_DIR / "deployment-compliance-evidence.json"


# ---------------------------------------------------------------------------
# SCOPED RECORD LOADING (mirrors the M13-M16 engines)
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
    """Load every deployment artifact (any JSON file with a deployment_id)."""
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

def load_governance_report(errors):
    """Load the M16 deployment governance report (required audit input)."""
    path = governance_report_path()

    if not path.exists():
        errors.append({
            "scope": "governance-report",
            "record": path.name,
            "error": "required governance input missing: governance report",
        })
        return None

    try:
        report = load(path)
    except Exception as exc:
        errors.append({
            "scope": "governance-report",
            "record": path.name,
            "error": (
                "corrupted governance report (category "
                f"corrupted-governance-report): {exc}"
            ),
        })
        return None

    if not isinstance(report, dict):
        errors.append({
            "scope": "governance-report",
            "record": path.name,
            "error": (
                "corrupted governance report (category "
                "corrupted-governance-report): report is not a JSON object"
            ),
        })
        return None

    return report


def load_policy_report(errors):
    """Load the M15 deployment policy report (required audit input)."""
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
                "corrupted policy report (category corrupted-policy-report): "
                f"{exc}"
            ),
        })
        return None

    if not isinstance(report, dict):
        errors.append({
            "scope": "policy-report",
            "record": path.name,
            "error": (
                "corrupted policy report (category corrupted-policy-report): "
                "report is not a JSON object"
            ),
        })
        return None

    return report


def load_alerts_report(errors):
    """Load the M14 deployment alerts report (required audit input)."""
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
    """Load the M13 deployment health report (required audit input)."""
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
                "corrupted metrics report (category corrupted-metrics-report): "
                f"{exc}"
            ),
        })
        return None

    if not isinstance(report, dict):
        errors.append({
            "scope": "metrics-report",
            "record": path.name,
            "error": (
                "corrupted metrics report (category corrupted-metrics-report): "
                "report is not a JSON object"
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


def validate_governance_report(report, errors):
    _validate_required(
        report,
        ("report_id", "governance_version", "policy_version",
         "monitoring_version", "governance_timestamp", "active_loop",
         "governance_status", "deployment_decisions", "blocked_deployments",
         "restricted_deployments", "pending_reviews", "policy_summary",
         "monitoring_summary"),
        "governance report", governance_report_path().name, errors)

    if report.get("deployment_decisions") is not None and not isinstance(
            report.get("deployment_decisions"), list):
        errors.append({
            "scope": "governance report",
            "record": governance_report_path().name,
            "error": "governance report deployment_decisions is not a list",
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


def validate_metrics_report(report, errors):
    _validate_required(
        report,
        ("deployment_health", "success_rate", "rollback_rate",
         "recovery_rate", "approval_rejection_rate",
         "current_deployment_queue", "active_loop", "timestamp", "metrics"),
        "metrics report", metrics_report_path().name, errors)


def validate_governance_decisions(decisions, active_loop, errors):
    """Validate the shape and taxonomy of every governance decision."""
    for decision in decisions:
        if not isinstance(decision, dict):
            errors.append({
                "scope": "governance report",
                "record": governance_report_path().name,
                "error": "governance decision is not a JSON object",
            })
            continue

        governance_id = decision.get("governance_id", "<unknown>")

        for field in ("governance_id", "timestamp", "deployment_id",
                      "loop_id", "policy_ids", "decision", "severity",
                      "reason", "required_actions"):
            if field not in decision:
                errors.append({
                    "scope": "governance report",
                    "record": governance_id,
                    "error": f"governance decision missing required field: "
                             f"{field}",
                })

        if decision.get("decision") not in DECISIONS:
            errors.append({
                "scope": "governance report",
                "record": governance_id,
                "error": f"unknown governance decision: "
                         f"{decision.get('decision')!r}",
            })

        if decision.get("severity") not in SEVERITIES:
            errors.append({
                "scope": "governance report",
                "record": governance_id,
                "error": f"unknown governance severity: "
                         f"{decision.get('severity')!r}",
            })

        if active_loop is not None and decision.get("loop_id") != active_loop:
            errors.append({
                "scope": "policies",
                "record": governance_id,
                "error": (
                    "governance inputs inconsistent: decision loop_id "
                    f"{decision.get('loop_id')!r} does not match the active "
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
                     recoveries, errors):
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

            for field in fields:
                if record.get(field) in (None, ""):
                    errors.append({
                        "scope": scope,
                        "record": deployment_id,
                        "error": f"required field missing: {field}",
                    })

            if deployment_id not in artifact_ids:
                errors.append({
                    "scope": scope,
                    "record": deployment_id,
                    "error": (
                        "referenced deployment record cannot be resolved: "
                        f"unknown deployment {deployment_id!r}"
                    ),
                })


def validate_deployment_references(decisions, artifacts, errors):
    """Every decision must reference a resolvable deployment artifact."""
    artifact_ids = {
        deployment.get("deployment_id")
        for deployment in artifacts
        if deployment.get("deployment_id")
    }

    for decision in decisions:
        deployment_id = decision.get("deployment_id")
        if not deployment_id:
            continue

        if deployment_id not in artifact_ids:
            errors.append({
                "scope": "policies",
                "record": decision.get("governance_id", "<unknown>"),
                "error": (
                    "unresolved deployment reference: "
                    f"unknown deployment {deployment_id!r}"
                ),
            })


def validate_governance_references(decisions, policy_report, errors):
    """Every policy id referenced by a decision must exist in the report."""
    known_policy_ids = {
        policy.get("policy_id")
        for policy in (policy_report.get("active_policies") or [])
        if isinstance(policy, dict)
    }

    for decision in decisions:
        for policy_id in (decision.get("policy_ids") or []):
            if policy_id not in known_policy_ids:
                errors.append({
                    "scope": "policies",
                    "record": decision.get("governance_id", "<unknown>"),
                    "error": (
                        "unresolved governance reference: policy id "
                        f"{policy_id!r} not found in the policy report"
                    ),
                })


# ---------------------------------------------------------------------------
# LEDGER
# ---------------------------------------------------------------------------

def make_audit_id(governance_id, timestamp):
    """Deterministic audit id derived from a governance id and timestamp."""
    seed = f"{governance_id}|{timestamp}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:10]
    return f"audit-{digest}"


def compute_audit_hash(entry):
    """Deterministic SHA-256 hash over every entry field except audit_hash.

    The payload includes previous_audit_hash, so the hash binds the entry
    to its position in the chain.
    """
    payload = {
        key: value for key, value in entry.items()
        if key != "audit_hash"
    }
    canonical = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def duplicate_audit_ids(entries):
    """Return the audit ids that would be duplicated."""
    seen = {}
    duplicates = []

    for entry in entries:
        audit_id = entry.get("audit_id")
        if audit_id in seen:
            duplicates.append(audit_id)
        else:
            seen[audit_id] = True

    return sorted(duplicates)


def validate_chain(entries, errors):
    """Verify the audit hash chain linkage and every stored hash."""
    previous = GENESIS_AUDIT_HASH

    for entry in entries:
        audit_id = entry.get("audit_id", "<unknown>")

        if entry.get("previous_audit_hash") != previous:
            errors.append({
                "scope": "audit/ledger",
                "record": audit_id,
                "error": (
                    "broken audit hash chain: previous_audit_hash does not "
                    "match the preceding entry"
                ),
            })
            return

        recomputed = compute_audit_hash(entry)
        if recomputed != entry.get("audit_hash"):
            errors.append({
                "scope": "audit/ledger",
                "record": audit_id,
                "error": (
                    "broken audit hash chain: audit_hash does not match its "
                    "content"
                ),
            })

        previous = entry.get("audit_hash")


def load_existing_ledger(errors):
    """Load the append-only ledger (empty when absent), validating it."""
    path = ledger_path()

    if not path.exists():
        return []

    try:
        data = load(path)
    except Exception as exc:
        errors.append({
            "scope": "audit/ledger",
            "record": path.name,
            "error": f"corrupted audit ledger: {exc}",
        })
        return []

    if not isinstance(data, dict):
        errors.append({
            "scope": "audit/ledger",
            "record": path.name,
            "error": "audit ledger is not a JSON object",
        })
        return []

    entries = data.get("ledger")

    if not isinstance(entries, list):
        errors.append({
            "scope": "audit/ledger",
            "record": path.name,
            "error": "audit ledger field is not a list",
        })
        return []

    for entry in entries:
        if not isinstance(entry, dict):
            errors.append({
                "scope": "audit/ledger",
                "record": path.name,
                "error": "ledger entry is not a JSON object",
            })
            continue

        audit_id = entry.get("audit_id", "<unknown>")

        for field in ("audit_id", "governance_id", "deployment_id",
                      "loop_id", "timestamp", "governance_status", "decision",
                      "severity", "triggering_policy_ids",
                      "triggering_alert_ids", "approval_reference",
                      "audit_hash", "previous_audit_hash"):
            if field not in entry:
                errors.append({
                    "scope": "audit/ledger",
                    "record": audit_id,
                    "error": f"ledger entry missing required field: {field}",
                })

    duplicates = duplicate_audit_ids(entries)
    if duplicates:
        errors.append({
            "scope": "audit/ledger",
            "record": path.name,
            "error": f"duplicate audit IDs exist in the ledger: {duplicates}",
        })

    validate_chain(entries, errors)

    return entries


def build_ledger_data(entries, active_loop, timestamp):
    """Build the ledger document rooted at its head entry."""
    return {
        "report_id": "deployment-governance-audit",
        "audit_version": AUDIT_VERSION,
        "audit_timestamp": timestamp,
        "active_loop": active_loop,
        "entries": len(entries),
        "head_audit_hash": (
            entries[-1]["audit_hash"] if entries else GENESIS_AUDIT_HASH
        ),
        "ledger": entries,
    }


# ---------------------------------------------------------------------------
# COMPLIANCE EVIDENCE
# ---------------------------------------------------------------------------

def build_evidence(governance_report, policy_report, alerts_report,
                   metrics_report, approval_records, artifacts, dep_audits,
                   decisions, existing_entries, new_entries, active_loop,
                   timestamp):
    """Build the deterministic compliance evidence report."""
    blocked = sorted(
        d["deployment_id"] for d in decisions if d["decision"] == "BLOCK"
    )
    restricted = sorted(
        d["deployment_id"] for d in decisions
        if d["decision"] == "RESTRICT"
    )
    review_required = sorted(
        d["deployment_id"] for d in decisions
        if d["decision"] in ("REQUIRE_APPROVAL", "REQUIRE_REVIEW")
    )

    requires_approval = sum(
        1 for d in decisions if d["decision"] == "REQUIRE_APPROVAL"
    )
    requires_review = sum(
        1 for d in decisions if d["decision"] == "REQUIRE_REVIEW"
    )
    compliance_score = max(
        0,
        100
        - 30 * len(blocked)
        - 15 * len(restricted)
        - 10 * requires_approval
        - 5 * requires_review,
    )
    if compliance_score >= 80:
        compliance_level = "HIGH"
    elif compliance_score >= 50:
        compliance_level = "MEDIUM"
    else:
        compliance_level = "LOW"

    executed = [
        deployment.get("deployment_id")
        for deployment in artifacts
        if deployment.get("status") in ("APPROVED_FOR_DEPLOYMENT", "FAILED")
    ]
    audited_ids = {
        record.get("deployment_id") for record in dep_audits
    }
    missing_audits = sorted(
        deployment_id for deployment_id in executed
        if deployment_id not in audited_ids
    )

    approval_total = len(approval_records)
    approval_approved = sum(
        1 for record in approval_records
        if record.get("status") == "APPROVED"
    )
    approval_pending = sum(
        1 for record in approval_records
        if record.get("status") == "PENDING_APPROVAL"
    )
    approval_rejected = sum(
        1 for record in approval_records
        if record.get("status") == "REJECTED"
    )

    metrics = metrics_report.get("metrics") or {}
    all_entries = existing_entries + new_entries
    head_hash = (
        all_entries[-1]["audit_hash"] if all_entries else GENESIS_AUDIT_HASH
    )

    return {
        "report_id": "deployment-compliance-evidence",
        "evidence_version": EVIDENCE_VERSION,
        "audit_version": AUDIT_VERSION,
        "audit_timestamp": timestamp,
        "active_loop": active_loop,
        "mode": "SIMULATION",
        "simulation": True,
        "external_communication": False,
        "governance_summary": {
            "governance_version": governance_report.get("governance_version"),
            "governance_status": governance_report.get("governance_status"),
            "deployment_decisions": len(decisions),
            "blocked_deployments": len(blocked),
            "restricted_deployments": len(restricted),
            "pending_reviews": len(review_required),
        },
        "policy_summary": {
            "policy_version": policy_report.get("policy_version"),
            "current_health": policy_report.get("current_health"),
            "paused": bool(policy_report.get("paused")),
            "active_policies": len(policy_report.get("active_policies") or []),
            "recommended_actions": sorted(
                policy_report.get("recommended_actions") or []
            ),
        },
        "monitoring_summary": {
            "monitoring_version": alerts_report.get("monitoring_version"),
            "monitoring_timestamp": alerts_report.get("monitoring_timestamp"),
            "alert_counts": dict(alerts_report.get("alert_counts") or {}),
            "active_alerts": len(alerts_report.get("active_alerts") or []),
            "total_deployments": metrics.get("total_deployments"),
        },
        "approval_summary": {
            "total_approval_records": approval_total,
            "approved": approval_approved,
            "pending": approval_pending,
            "rejected": approval_rejected,
        },
        "audit_completeness": {
            "executed_deployments": len(executed),
            "audited_deployments": len(executed) - len(missing_audits),
            "missing_audits": len(missing_audits),
            "status": "COMPLETE" if not missing_audits else "INCOMPLETE",
        },
        "compliance_score": compliance_score,
        "compliance_level": compliance_level,
        "blocked_deployments": blocked,
        "restricted_deployments": restricted,
        "review_required_deployments": review_required,
        "ledger_summary": {
            "entries": len(all_entries),
            "appended": len(new_entries),
            "head_audit_hash": head_hash,
        },
    }


# ---------------------------------------------------------------------------
# AUDIT RUN
# ---------------------------------------------------------------------------

def _approval_ids_by_deployment(artifacts, approval_records):
    """Approval record ids referenced by each deployment's lead."""
    records_by_lead = {}
    for record in approval_records:
        lead_id = record.get("lead_id")
        if lead_id:
            records_by_lead.setdefault(lead_id, []).append(record)

    by_deployment = {}
    for deployment in artifacts:
        deployment_id = deployment.get("deployment_id")
        project_id = deployment.get("project_id", "").strip()
        lead_id = ""
        project_path = CLIENTS / f"{project_id}.json"
        if project_id and project_path.exists():
            try:
                lead_id = load(project_path).get("lead_id", "")
            except Exception:
                lead_id = ""

        by_deployment[deployment_id] = sorted(
            record.get("approval_id")
            for record in (records_by_lead.get(lead_id) or [])
            if record.get("approval_id")
        )

    return by_deployment


def _alert_ids_by_deployment(alerts):
    """Alert ids keyed by the deployment they reference."""
    by_deployment = {}
    for alert in alerts:
        deployment_id = alert.get("deployment_id")
        if deployment_id:
            by_deployment.setdefault(deployment_id, []).append(
                alert.get("alert_id")
            )
    return by_deployment


def build_entry(decision, active_loop, governance_status, alert_ids,
                approval_ids, previous_hash, timestamp):
    """Build one immutable ledger entry for a governance decision."""
    entry = {
        "audit_id": make_audit_id(decision["governance_id"], timestamp),
        "governance_id": decision["governance_id"],
        "deployment_id": decision["deployment_id"],
        "loop_id": decision.get("loop_id", active_loop),
        "timestamp": timestamp,
        "governance_status": governance_status,
        "decision": decision["decision"],
        "severity": decision["severity"],
        "triggering_policy_ids": sorted(decision.get("policy_ids") or []),
        "triggering_alert_ids": sorted(alert_ids),
        "approval_reference": sorted(approval_ids),
        "previous_audit_hash": previous_hash,
    }
    entry["audit_hash"] = compute_audit_hash(entry)
    return entry


def run(audit_timestamp=None, out_ledger=None, out_evidence=None):
    """Append governance audit entries and generate compliance evidence.

    Reads the M16 governance report, M15 policy report, M14 monitoring
    report, M13 metrics report, deployment audits, recovery records and
    approval records read-only. Appends one immutable, hash-chained audit
    entry per governance decision to state/audit/deployment-governance-audit
    .json (or out_ledger) and writes the deterministic compliance evidence
    report to state/reports/deployment-compliance-evidence.json (or
    out_evidence). Raises GovernanceAuditValidationError when validation
    fails. No deployment state is modified: the engine is advisory only.
    """
    assert_simulation_only()

    if audit_timestamp is None:
        audit_timestamp = now()

    errors = []
    governance_report = load_governance_report(errors)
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
        raise GovernanceAuditValidationError(errors)

    active_loop = governance_report.get("active_loop")
    decisions = governance_report.get("deployment_decisions", [])
    alerts = alerts_report.get("active_alerts", [])

    validate_governance_report(governance_report, errors)
    validate_policy_report(policy_report, errors)
    validate_alerts_report(alerts_report, errors)
    validate_metrics_report(metrics_report, errors)
    validate_governance_decisions(decisions, active_loop, errors)
    validate_approval_records(approval_records, active_loop, errors)
    validate_records(artifacts, dep_audits, fail_audits, rollback_audits,
                     recoveries, errors)
    validate_deployment_references(decisions, artifacts, errors)
    validate_governance_references(decisions, policy_report, errors)

    existing_entries = load_existing_ledger(errors)

    if errors:
        raise GovernanceAuditValidationError(errors)

    existing_ids = {entry.get("audit_id") for entry in existing_entries}
    alert_ids_by_deployment = _alert_ids_by_deployment(alerts)
    approval_ids_by_deployment = _approval_ids_by_deployment(
        artifacts, approval_records)

    governance_status = governance_report.get("governance_status")
    previous = (
        existing_entries[-1]["audit_hash"] if existing_entries
        else GENESIS_AUDIT_HASH
    )

    new_entries = []
    for decision in decisions:
        audit_id = make_audit_id(decision["governance_id"], audit_timestamp)
        if audit_id in existing_ids:
            continue

        entry = build_entry(
            decision,
            active_loop,
            governance_status,
            alert_ids_by_deployment.get(decision["deployment_id"], []),
            approval_ids_by_deployment.get(decision["deployment_id"], []),
            previous,
            audit_timestamp,
        )
        new_entries.append(entry)
        previous = entry["audit_hash"]
        existing_ids.add(audit_id)

    all_entries = existing_entries + new_entries

    if new_entries:
        ledger_data = build_ledger_data(all_entries, active_loop,
                                        audit_timestamp)
        target_ledger = Path(out_ledger) if out_ledger else ledger_path()
        save(target_ledger, ledger_data)
    else:
        ledger_data = build_ledger_data(all_entries, active_loop,
                                        audit_timestamp)

    evidence_data = build_evidence(
        governance_report, policy_report, alerts_report, metrics_report,
        approval_records, artifacts, dep_audits, decisions,
        existing_entries, new_entries, active_loop, audit_timestamp)

    target_evidence = Path(out_evidence) if out_evidence else evidence_path()
    save(target_evidence, evidence_data)

    return {"ledger": ledger_data, "evidence": evidence_data}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    out_ledger = None
    out_evidence = None
    audit_timestamp = None

    args = sys.argv[1:]
    index = 0
    while index < len(args):
        if args[index] == "--timestamp" and index + 1 < len(args):
            audit_timestamp = args[index + 1]
            index += 2
        elif args[index] == "--out-ledger" and index + 1 < len(args):
            out_ledger = args[index + 1]
            index += 2
        elif args[index] == "--out-evidence" and index + 1 < len(args):
            out_evidence = args[index + 1]
            index += 2
        else:
            print(
                "Usage: python3 -m engine.deployment_governance_audit_engine "
                "[--timestamp ISO-TIMESTAMP] [--out-ledger PATH] "
                "[--out-evidence PATH]"
            )
            sys.exit(1)

    try:
        result = run(audit_timestamp=audit_timestamp,
                     out_ledger=out_ledger, out_evidence=out_evidence)
    except GovernanceAuditValidationError as exc:
        print(exc)
        sys.exit(1)

    ledger_data = result["ledger"]
    evidence_data = result["evidence"]
    target_ledger = Path(out_ledger) if out_ledger else ledger_path()
    target_evidence = Path(out_evidence) if out_evidence else evidence_path()

    print()
    print("🏢 3M SOFTWARE HOUSE — GOVERNANCE AUDIT LEDGER")
    print()
    print(f"Audit version: {ledger_data['audit_version']}")
    print(f"Ledger entries: {ledger_data['entries']}")
    print(f"Head audit hash: {ledger_data['head_audit_hash']}")
    print(f"Evidence version: {evidence_data['evidence_version']}")
    print(f"Compliance score: {evidence_data['compliance_score']} "
          f"({evidence_data['compliance_level']})")
    print(f"Active loop: {evidence_data['active_loop']}")
    print()
    print(f"Ledger written: {target_ledger}")
    print(f"Evidence written: {target_evidence}")
    print("Advisory only: no deployment/approval/audit data was modified.")


if __name__ == "__main__":
    main()
