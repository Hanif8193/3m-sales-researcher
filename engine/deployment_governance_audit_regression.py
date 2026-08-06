#!/usr/bin/env python3

"""
Milestone 17 regression: deployment governance audit ledger and compliance
evidence (engine/deployment_governance_audit_engine.py).

Covered:
  A. healthy governance ledger (hash chain rooted at genesis)
  B. append-only ledger (idempotent re-run; append with a new timestamp)
  C. deterministic hashes (byte-identical ledgers, stable audit ids)
  D. duplicate audit detection
  E. broken hash chain
  F. invalid governance report (+ missing fields + unresolved references)
  G. invalid policy report (+ invalid metrics report)
  H. invalid monitoring report
  I. compliance evidence generation
  J. deterministic output
  K. protected-data verification
  L. isolated temp fixtures + read-only engine
  M. static safety scan

The regression drives the real M13 metrics engine, M14 monitoring engine,
M15 policy engine and M16 governance engine (paths patched into isolated
temp fixtures) to generate deployment-health.json, deployment-alerts.json,
deployment-policy.json and deployment-governance.json, then runs the M17
audit engine. The audit engine is read-only over deployment state; its only
writes are the append-only ledger (state/audit/deployment-governance-audit
.json) and the evidence report (state/reports/deployment-compliance-
evidence.json) inside the temp fixtures. The live repository is never read
or written.
"""

import copy
import json
import shutil
import sys
import tempfile
from pathlib import Path

from engine import deployment_metrics_engine as metrics_mod
from engine import deployment_monitoring_engine as monitoring_mod
from engine import deployment_policy_engine as policy_mod
from engine import deployment_governance_engine as governance_mod
from engine import deployment_governance_audit_engine as audit_mod
from engine.deployment_governance_audit_engine import (
    GovernanceAuditValidationError,
    make_audit_id,
    compute_audit_hash,
    duplicate_audit_ids,
    GENESIS_AUDIT_HASH,
    DECISIONS,
    SEVERITIES,
)

ROOT = Path(__file__).resolve().parent.parent

CURRENT_LOOP = 17

D001 = "deployment-project-lead-017-001"
D002 = "deployment-project-lead-017-002"
D003 = "deployment-project-lead-017-003"
D004 = "deployment-project-lead-017-004"

P001 = "project-lead-017-001"
P002 = "project-lead-017-002"
P003 = "project-lead-017-003"
P004 = "project-lead-017-004"

L001 = "lead-017-001"
L002 = "lead-017-002"
L003 = "lead-017-003"
L004 = "lead-017-004"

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
    "engine/deployment_governance_audit_engine.py",
    "engine/deployment_governance_audit_regression.py",
]

M17_TOKENS = [
    "deployment_governance_audit_engine",
    "deployment-governance-audit",
    "GOVERNANCE AUDIT VALIDATION ERROR",
    "DEPLOYMENT GOVERNANCE AUDIT ENGINE IS READ-ONLY",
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

    for mod in (governance_mod, audit_mod):
        mod.ROOT = tmp
        mod.DEPLOYMENTS = tmp / "deployments"
        mod.LEADS = tmp / "leads"
        mod.CLIENTS = tmp / "clients"
        mod.APPROVALS = tmp / "approvals"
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


def ledger_file(tmp):
    return tmp / "state" / "audit" / "deployment-governance-audit.json"


def evidence_file(tmp):
    return tmp / "state" / "reports" / "deployment-compliance-evidence.json"


def generate_upstream(tmp):
    """Drive the real M13 + M14 + M15 + M16 engines."""
    metrics_mod.generate_report(generated_at=FIXED_TIMESTAMP)
    monitoring_mod.monitor(monitoring_timestamp=FIXED_TIMESTAMP)
    policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP)
    governance_mod.go(governance_timestamp=FIXED_TIMESTAMP)


def generate_full(tmp):
    """Generate the upstream reports, then run the M17 audit engine."""
    generate_upstream(tmp)
    return audit_mod.run(audit_timestamp=FIXED_TIMESTAMP)


def expect_audit_error(action, name, *tokens):
    try:
        action()
        return [check(name, False, "expected a governance audit error")]
    except GovernanceAuditValidationError as exc:
        message = str(exc)
        return [check(
            name,
            all(token in message for token in tokens),
            message.splitlines()[0] if message else "",
        )]
    except Exception as exc:
        return [check(name, False, f"unexpected: {exc}")]


def ledger_entry(ledger, deployment_id):
    matches = [
        entry for entry in ledger["ledger"]
        if entry["deployment_id"] == deployment_id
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


def validate_entry_shape(ledger, deployment_ids):
    results = []
    valid = True
    for entry in ledger["ledger"]:
        for field in ("audit_id", "governance_id", "deployment_id",
                      "loop_id", "timestamp", "governance_status", "decision",
                      "severity", "triggering_policy_ids",
                      "triggering_alert_ids", "approval_reference",
                      "audit_hash", "previous_audit_hash"):
            if field not in entry:
                valid = False
        if entry.get("decision") not in DECISIONS:
            valid = False
        if entry.get("severity") not in SEVERITIES:
            valid = False
        if entry.get("timestamp") != FIXED_TIMESTAMP:
            valid = False
        if entry.get("loop_id") != CURRENT_LOOP:
            valid = False
        if len(entry.get("audit_hash", "")) != 64:
            valid = False
    results.append(check(
        "Every ledger entry carries the full immutable shape",
        valid
        and [entry["deployment_id"] for entry in ledger["ledger"]]
        == sorted(deployment_ids)))
    return results


# ---------------------------------------------------------------------------
# A. HEALTHY GOVERNANCE LEDGER
# ---------------------------------------------------------------------------

def run_healthy_ledger(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — HEALTHY GOVERNANCE LEDGER")
    print()

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    results = []

    try:
        result = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Audit ledger generates for a healthy system",
                         generated))
    if not generated:
        return results

    ledger = result["ledger"]
    evidence = result["evidence"]

    results.append(check(
        "Ledger carries report identity and version",
        ledger.get("report_id") == "deployment-governance-audit"
        and ledger.get("audit_version") == "1.0"
        and ledger.get("entries") == 2
        and ledger.get("active_loop") == CURRENT_LOOP))

    e1 = ledger_entry(ledger, D001)
    e2 = ledger_entry(ledger, D002)
    results.append(check(
        "First entry chains to the genesis hash",
        e1 is not None and e1["previous_audit_hash"] == GENESIS_AUDIT_HASH))
    results.append(check(
        "Second entry chains to the first entry",
        e2 is not None and e2["previous_audit_hash"] == e1["audit_hash"]))
    results.append(check(
        "Ledger head is the last entry's hash",
        ledger["head_audit_hash"] == e2["audit_hash"]))
    results.append(check(
        "Entry hash recomputes deterministically from its content",
        e1 is not None and compute_audit_hash(e1) == e1["audit_hash"]))
    results.append(check(
        "Healthy entries record ALLOW decisions",
        e1 is not None and e1["decision"] == "ALLOW"
        and e2["decision"] == "ALLOW"
        and e1["severity"] == "INFO"
        and e1["governance_status"] == "GOVERNED"))
    results.append(check(
        "Healthy entries carry empty references",
        e1 is not None and e1["triggering_policy_ids"] == []
        and e1["triggering_alert_ids"] == []
        and e1["approval_reference"] == []))

    results.append(check(
        "Compliance evidence scores a healthy system at 100",
        evidence["compliance_score"] == 100
        and evidence["compliance_level"] == "HIGH"))
    results.append(check(
        "Healthy evidence lists no constrained deployments",
        evidence["blocked_deployments"] == []
        and evidence["restricted_deployments"] == []
        and evidence["review_required_deployments"] == []))
    results.append(check(
        "Audit completeness is COMPLETE for a healthy system",
        evidence["audit_completeness"]["status"] == "COMPLETE"
        and evidence["audit_completeness"]["missing_audits"] == 0))

    results += validate_entry_shape(ledger, (D001, D002))
    return results


# ---------------------------------------------------------------------------
# B. APPEND-ONLY LEDGER
# ---------------------------------------------------------------------------

def run_append_only(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — APPEND-ONLY LEDGER")
    print()

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    results = []

    try:
        first = generate_full(tmp)
        first_bytes = ledger_file(tmp).read_bytes()
        second = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Audit engine runs repeatedly without error",
                         generated))
    if not generated:
        return results

    results.append(check(
        "Re-running with the same timestamp is idempotent",
        second["ledger"]["entries"] == 2
        and ledger_file(tmp).read_bytes() == first_bytes))

    later = audit_mod.run(audit_timestamp=LATER_TIMESTAMP)
    ledger = later["ledger"]

    results.append(check(
        "A new timestamp appends new ledger entries",
        ledger["entries"] == 4))
    results.append(check(
        "Prior entries are preserved unchanged",
        ledger["ledger"][:2]
        == [entry for entry in first["ledger"]["ledger"]]))
    results.append(check(
        "Appended entries link to the existing head",
        ledger["ledger"][2]["previous_audit_hash"]
        == ledger["ledger"][1]["audit_hash"]
        and ledger["ledger"][3]["previous_audit_hash"]
        == ledger["ledger"][2]["audit_hash"]))
    results.append(check(
        "Ledger head follows the final appended entry",
        ledger["head_audit_hash"] == ledger["ledger"][3]["audit_hash"]))
    results.append(check(
        "Appended entries carry the new timestamp",
        all(
            entry["timestamp"] == LATER_TIMESTAMP
            for entry in ledger["ledger"][2:]
        )))
    results.append(check(
        "Append event is recorded in the evidence",
        later["evidence"]["ledger_summary"]["appended"] == 2
        and later["evidence"]["ledger_summary"]["entries"] == 4))

    return results


# ---------------------------------------------------------------------------
# C. DETERMINISTIC HASHES
# ---------------------------------------------------------------------------

def run_deterministic_hashes(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — DETERMINISTIC HASHES")
    print()

    specs, audits, failures, rollbacks = repeated_failure_base()

    results = []

    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)

    try:
        first = generate_full(tmp)
        first_ledger_bytes = ledger_file(tmp).read_bytes()
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Audit engine runs for the hash-check base",
                         generated))
    if not generated:
        return results

    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)

    try:
        second = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Audit engine runs again on a fresh fixture",
                         generated))
    if not generated:
        return results

    results.append(check(
        "Identical inputs produce a byte-identical ledger",
        ledger_file(tmp).read_bytes() == first_ledger_bytes))

    first_e1 = first["ledger"]["ledger"][0]
    second_e1 = second["ledger"]["ledger"][0]
    results.append(check(
        "Audit ids are deterministic across runs",
        first_e1["audit_id"] == second_e1["audit_id"]
        and first_e1["audit_id"]
        == make_audit_id(first_e1["governance_id"], FIXED_TIMESTAMP)))
    results.append(check(
        "Audit hashes are deterministic across runs",
        first_e1["audit_hash"] == second_e1["audit_hash"]
        and compute_audit_hash(first_e1) == first_e1["audit_hash"]))

    d003_entry = ledger_entry(first["ledger"], D003)
    results.append(check(
        "Blocked decision links its triggering policy ids",
        d003_entry is not None
        and policy_mod.make_policy_id("repeated-failures", D003)
        in d003_entry["triggering_policy_ids"]))
    results.append(check(
        "Blocked decision links its triggering alert ids",
        d003_entry is not None
        and monitoring_mod.make_alert_id("repeated-failures", D003)
        in d003_entry["triggering_alert_ids"]))

    return results


# ---------------------------------------------------------------------------
# D. DUPLICATE AUDIT DETECTION
# ---------------------------------------------------------------------------

def run_duplicate_audit_ids(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — DUPLICATE AUDIT DETECTION")
    print()

    results = []

    first = {"audit_id": "audit-aaaa"}
    second = {"audit_id": "audit-aaaa"}
    third = {"audit_id": "audit-bbbb"}

    results.append(check(
        "Duplicate audit ids are detected",
        duplicate_audit_ids([first, second]) == ["audit-aaaa"]))
    results.append(check(
        "Unique audit ids pass",
        duplicate_audit_ids([first, third]) == []))

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    try:
        generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Audit ledger generates for the duplicate check",
                         generated))
    if not generated:
        return results

    ledger_data = load_json(ledger_file(tmp))
    ledger_data["ledger"].append(copy.deepcopy(ledger_data["ledger"][0]))
    ledger_data["entries"] = len(ledger_data["ledger"])
    write_json(ledger_file(tmp), ledger_data)

    results += expect_audit_error(
        lambda: audit_mod.run(audit_timestamp=FIXED_TIMESTAMP),
        "Duplicate audit ids in the ledger are rejected",
        "GOVERNANCE AUDIT VALIDATION ERROR",
        "duplicate audit IDs exist in the ledger")

    return results


# ---------------------------------------------------------------------------
# E. BROKEN HASH CHAIN
# ---------------------------------------------------------------------------

def run_broken_chain(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — BROKEN HASH CHAIN")
    print()

    results = []

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)
    generate_full(tmp)

    ledger_data = load_json(ledger_file(tmp))
    ledger_data["ledger"][0]["decision"] = "RESTRICT"
    write_json(ledger_file(tmp), ledger_data)
    results += expect_audit_error(
        lambda: audit_mod.run(audit_timestamp=FIXED_TIMESTAMP),
        "Tampered entry content is rejected",
        "GOVERNANCE AUDIT VALIDATION ERROR",
        "broken audit hash chain",
        "audit_hash does not match its content")

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)
    generate_full(tmp)

    ledger_data = load_json(ledger_file(tmp))
    ledger_data["ledger"][1]["previous_audit_hash"] = GENESIS_AUDIT_HASH
    write_json(ledger_file(tmp), ledger_data)
    results += expect_audit_error(
        lambda: audit_mod.run(audit_timestamp=FIXED_TIMESTAMP),
        "Broken chain linkage is rejected",
        "GOVERNANCE AUDIT VALIDATION ERROR",
        "broken audit hash chain",
        "previous_audit_hash does not match")

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)
    generate_full(tmp)

    ledger_data = load_json(ledger_file(tmp))
    ledger_data["ledger"][0]["audit_hash"] = "f" * 64
    write_json(ledger_file(tmp), ledger_data)
    results += expect_audit_error(
        lambda: audit_mod.run(audit_timestamp=FIXED_TIMESTAMP),
        "Tampered stored hash is rejected",
        "GOVERNANCE AUDIT VALIDATION ERROR",
        "broken audit hash chain")

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)
    generate_full(tmp)

    ledger_data = load_json(ledger_file(tmp))
    del ledger_data["ledger"][0]["audit_hash"]
    write_json(ledger_file(tmp), ledger_data)
    results += expect_audit_error(
        lambda: audit_mod.run(audit_timestamp=FIXED_TIMESTAMP),
        "Ledger entry missing a required field is rejected",
        "GOVERNANCE AUDIT VALIDATION ERROR",
        "ledger entry missing required field",
        "audit_hash")

    return results


# ---------------------------------------------------------------------------
# F. INVALID GOVERNANCE REPORT (+ MISSING FIELDS + UNRESOLVED REFERENCES)
# ---------------------------------------------------------------------------

def run_invalid_governance_report(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — INVALID GOVERNANCE REPORT")
    print()

    specs, audits, failures, rollbacks = repeated_failure_base()

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    results = []

    generate_upstream(tmp)

    governance_path = tmp / "state" / "reports" / "deployment-governance.json"

    governance_path.unlink()
    results += expect_audit_error(
        lambda: audit_mod.run(audit_timestamp=FIXED_TIMESTAMP),
        "Missing governance report is rejected",
        "GOVERNANCE AUDIT VALIDATION ERROR",
        "required governance input missing", "governance report")

    governance_mod.go(governance_timestamp=FIXED_TIMESTAMP)
    governance_path.write_text("not json {", encoding="utf-8")
    results += expect_audit_error(
        lambda: audit_mod.run(audit_timestamp=FIXED_TIMESTAMP),
        "Corrupted governance report is rejected with the category marker",
        "GOVERNANCE AUDIT VALIDATION ERROR",
        "corrupted governance report",
        "corrupted-governance-report")

    governance_mod.go(governance_timestamp=FIXED_TIMESTAMP)
    write_json(governance_path, [1, 2, 3])
    results += expect_audit_error(
        lambda: audit_mod.run(audit_timestamp=FIXED_TIMESTAMP),
        "Non-object governance report is rejected",
        "GOVERNANCE AUDIT VALIDATION ERROR",
        "corrupted governance report",
        "not a JSON object")

    governance_mod.go(governance_timestamp=FIXED_TIMESTAMP)
    write_json(governance_path, {"deployment_decisions": []})
    results += expect_audit_error(
        lambda: audit_mod.run(audit_timestamp=FIXED_TIMESTAMP),
        "Incomplete governance report is rejected",
        "GOVERNANCE AUDIT VALIDATION ERROR",
        "governance report missing required field",
        "governance_status")

    # A governance decision missing a required field.
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)
    generate_upstream(tmp)
    governance = load_json(governance_path)
    del governance["deployment_decisions"][0]["decision"]
    write_json(governance_path, governance)
    results += expect_audit_error(
        lambda: audit_mod.run(audit_timestamp=FIXED_TIMESTAMP),
        "Governance decision missing a required field is rejected",
        "GOVERNANCE AUDIT VALIDATION ERROR",
        "governance decision missing required field",
        "decision")

    # A decision referencing a deployment that cannot be resolved.
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)
    generate_upstream(tmp)
    (tmp / "deployments" / f"{D003}.json").unlink()
    results += expect_audit_error(
        lambda: audit_mod.run(audit_timestamp=FIXED_TIMESTAMP),
        "Unresolved deployment reference is rejected",
        "GOVERNANCE AUDIT VALIDATION ERROR",
        "unresolved deployment reference")

    # A decision referencing a policy id absent from the policy report.
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)
    generate_upstream(tmp)
    policy_path = tmp / "state" / "reports" / "deployment-policy.json"
    policy = load_json(policy_path)
    policy["active_policies"] = [
        entry for entry in policy["active_policies"]
        if entry.get("category") != "repeated-failures"
    ]
    write_json(policy_path, policy)
    results += expect_audit_error(
        lambda: audit_mod.run(audit_timestamp=FIXED_TIMESTAMP),
        "Unresolved governance reference is rejected",
        "GOVERNANCE AUDIT VALIDATION ERROR",
        "unresolved governance reference")

    return results


# ---------------------------------------------------------------------------
# G. INVALID POLICY REPORT (+ INVALID METRICS REPORT)
# ---------------------------------------------------------------------------

def run_invalid_policy_report(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — INVALID POLICY REPORT")
    print()

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    results = []
    generate_upstream(tmp)

    policy_path = tmp / "state" / "reports" / "deployment-policy.json"
    policy_path.write_text("{ broken", encoding="utf-8")
    results += expect_audit_error(
        lambda: audit_mod.run(audit_timestamp=FIXED_TIMESTAMP),
        "Corrupted policy report is rejected with the category marker",
        "GOVERNANCE AUDIT VALIDATION ERROR",
        "corrupted policy report",
        "corrupted-policy-report")

    policy_mod.evaluate(policy_timestamp=FIXED_TIMESTAMP)
    metrics_path = tmp / "state" / "reports" / "deployment-health.json"
    metrics_path.write_text("{ broken", encoding="utf-8")
    results += expect_audit_error(
        lambda: audit_mod.run(audit_timestamp=FIXED_TIMESTAMP),
        "Corrupted metrics report is rejected",
        "GOVERNANCE AUDIT VALIDATION ERROR",
        "corrupted metrics report",
        "corrupted-metrics-report")

    return results


# ---------------------------------------------------------------------------
# H. INVALID MONITORING REPORT
# ---------------------------------------------------------------------------

def run_invalid_monitoring_report(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — INVALID MONITORING REPORT")
    print()

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    results = []
    generate_upstream(tmp)

    alerts_path = tmp / "state" / "reports" / "deployment-alerts.json"
    alerts_path.write_text("{ broken", encoding="utf-8")
    results += expect_audit_error(
        lambda: audit_mod.run(audit_timestamp=FIXED_TIMESTAMP),
        "Corrupted monitoring report is rejected with the category marker",
        "GOVERNANCE AUDIT VALIDATION ERROR",
        "corrupted monitoring report",
        "corrupted-monitoring-report")

    return results


# ---------------------------------------------------------------------------
# I. COMPLIANCE EVIDENCE GENERATION
# ---------------------------------------------------------------------------

def run_compliance_evidence(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — COMPLIANCE EVIDENCE")
    print()

    results = []

    # Repeated-failures base: one BLOCK, two ALLOW.
    specs, audits, failures, rollbacks = repeated_failure_base()
    build_fixture(tmp, specs, dep_audits=audits, fail_audits=failures,
                  rollback_audits=rollbacks)
    patch_modules(tmp)

    try:
        result = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Evidence generates for a blocked base", generated))
    if not generated:
        return results

    evidence = result["evidence"]
    results.append(check(
        "Evidence report carries report identity",
        evidence.get("report_id") == "deployment-compliance-evidence"
        and evidence.get("evidence_version") == "1.0"
        and evidence.get("audit_version") == "1.0"))
    results.append(check(
        "Blocked base scores 70 MEDIUM",
        evidence["compliance_score"] == 70
        and evidence["compliance_level"] == "MEDIUM"))
    results.append(check(
        "Blocked base lists blocked and review-required deployments",
        evidence["blocked_deployments"] == [D003]
        and evidence["restricted_deployments"] == []
        and evidence["review_required_deployments"] == []))
    results.append(check(
        "Governance summary mirrors the governance report",
        evidence["governance_summary"]["governance_status"] == "BLOCKED"
        and evidence["governance_summary"]["deployment_decisions"] == 3))

    # Rollback base: two RESTRICT.
    specs = [
        (D001, P001, L001, "READY_FOR_HANIF_APPROVAL",
         "2026-07-01T10:00:00+00:00", "2026-07-01T10:10:00+00:00",
         "2026-08-01T09:00:00+00:00"),
        (D002, P002, L002, "READY_FOR_HANIF_APPROVAL",
         "2026-07-02T10:00:00+00:00", "2026-07-02T10:10:00+00:00",
         "2026-08-02T09:00:00+00:00"),
    ]
    rollback_audits_list = [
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
    build_fixture(tmp, specs, dep_audits=rollback_audits_list,
                  fail_audits=failures, rollback_audits=rollbacks,
                  recoveries=recoveries)
    patch_modules(tmp)

    try:
        result = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Evidence generates for a restricted base",
                         generated))
    if not generated:
        return results

    evidence = result["evidence"]
    results.append(check(
        "Restricted base scores 70 MEDIUM with restricted deployments",
        evidence["compliance_score"] == 70
        and evidence["compliance_level"] == "MEDIUM"
        and evidence["restricted_deployments"] == [D001, D002]
        and evidence["policy_summary"]["paused"] is True))

    # Unhealthy base: three BLOCK, one RESTRICT -> score 0 LOW.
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
    unhealthy_audits = [
        deployment_audit_record(D001, "APPROVED",
                                "2026-07-01T10:10:00+00:00"),
        deployment_audit_record(D002, "APPROVED",
                                "2026-07-02T10:10:00+00:00"),
        deployment_audit_record(D003, "APPROVED",
                                "2026-07-03T10:10:00+00:00"),
        deployment_audit_record(D004, "APPROVED",
                                "2026-07-05T10:10:00+00:00"),
    ]
    unhealthy_failures = [
        failure_audit_record(D002, "2026-07-03T09:00:00+00:00"),
        failure_audit_record(D003, "2026-07-04T09:00:00+00:00"),
        failure_audit_record(D004, "2026-07-06T09:00:00+00:00"),
    ]
    unhealthy_recoveries = [
        recovery_record(D002, "FAILED", "2026-07-03T09:00:00+00:00"),
        recovery_record(D003, "FAILED", "2026-07-04T09:00:00+00:00"),
        recovery_record(D004, "FAILED", "2026-07-06T09:00:00+00:00"),
    ]
    build_fixture(tmp, specs, dep_audits=unhealthy_audits,
                  fail_audits=unhealthy_failures,
                  recoveries=unhealthy_recoveries)
    patch_modules(tmp)

    try:
        result = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Evidence generates for an unhealthy base",
                         generated))
    if not generated:
        return results

    evidence = result["evidence"]
    results.append(check(
        "Unhealthy base scores 0 LOW with separated lists",
        evidence["compliance_score"] == 0
        and evidence["compliance_level"] == "LOW"
        and evidence["blocked_deployments"] == [D002, D003, D004]
        and evidence["restricted_deployments"] == [D001]))

    # Approval base: two ALLOW with APPROVED approvals + two queued.
    specs = healthy_specs() + [
        (D003, P003, L003, "READY_FOR_HANIF_APPROVAL",
         "2026-07-28T10:00:00+00:00", "", "2026-08-01T09:00:00+00:00"),
        (D004, P004, L004, "READY_FOR_HANIF_APPROVAL",
         "2026-07-29T10:00:00+00:00", "", "2026-08-02T09:00:00+00:00"),
    ]
    approvals = [
        approval_record("approval-017-001", L001, "APPROVED", CURRENT_LOOP),
        approval_record("approval-017-002", L002, "APPROVED", CURRENT_LOOP),
        approval_record("approval-017-003", L003, "PENDING_APPROVAL",
                        CURRENT_LOOP),
    ]
    build_fixture(tmp, specs, dep_audits=healthy_audits(),
                  approval_records=approvals)
    patch_modules(tmp)

    try:
        result = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Evidence generates for an approval base",
                         generated))
    if not generated:
        return results

    evidence = result["evidence"]
    results.append(check(
        "Approval base scores 80 HIGH with pending reviews",
        evidence["compliance_score"] == 80
        and evidence["compliance_level"] == "HIGH"
        and evidence["review_required_deployments"] == [D003, D004]))
    results.append(check(
        "Approval summary counts the approval records",
        evidence["approval_summary"]["total_approval_records"] == 3
        and evidence["approval_summary"]["approved"] == 2
        and evidence["approval_summary"]["pending"] == 1))

    # Audit completeness: an executed deployment without an audit.
    specs = [
        (D001, P001, L001, "APPROVED_FOR_DEPLOYMENT",
         "2026-07-01T10:00:00+00:00", "2026-07-01T10:10:00+00:00",
         "2026-07-01T10:10:00+00:00"),
        (D002, P002, L002, "APPROVED_FOR_DEPLOYMENT",
         "2026-07-02T10:00:00+00:00", "2026-07-02T10:10:00+00:00",
         "2026-07-02T10:10:00+00:00"),
    ]
    partial_audits = [
        deployment_audit_record(D001, "APPROVED",
                                "2026-07-01T10:10:00+00:00"),
    ]
    build_fixture(tmp, specs, dep_audits=partial_audits)
    patch_modules(tmp)

    try:
        result = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Evidence generates for a partial-audit base",
                         generated))
    if not generated:
        return results

    evidence = result["evidence"]
    results.append(check(
        "Missing execution audit marks completeness INCOMPLETE",
        evidence["audit_completeness"]["executed_deployments"] == 2
        and evidence["audit_completeness"]["missing_audits"] == 1
        and evidence["audit_completeness"]["status"] == "INCOMPLETE"))

    return results


# ---------------------------------------------------------------------------
# J. DETERMINISTIC OUTPUT
# ---------------------------------------------------------------------------

def run_deterministic_output(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — DETERMINISTIC OUTPUT")
    print()

    results = []

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    try:
        first = generate_full(tmp)
        first_evidence_bytes = evidence_file(tmp).read_bytes()
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check(
        "Audit engine runs for the deterministic-output base", generated))
    if not generated:
        return results

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    try:
        second = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check(
        "Audit engine runs again on a fresh fixture", generated))
    if not generated:
        return results

    results.append(check(
        "Evidence report is byte-identical across identical runs",
        evidence_file(tmp).read_bytes() == first_evidence_bytes))
    results.append(check(
        "Evidence decisions and summaries are identical",
        first["evidence"]["compliance_score"]
        == second["evidence"]["compliance_score"]
        and first["evidence"]["governance_summary"]
        == second["evidence"]["governance_summary"]
        and first["evidence"]["audit_completeness"]
        == second["evidence"]["audit_completeness"]))

    later = audit_mod.run(audit_timestamp=LATER_TIMESTAMP)
    results.append(check(
        "A different timestamp changes the evidence timestamp",
        later["evidence"]["audit_timestamp"] == LATER_TIMESTAMP
        and later["evidence"]["audit_timestamp"]
        != first["evidence"]["audit_timestamp"]))

    return results


# ---------------------------------------------------------------------------
# K. PROTECTED DATA VERIFICATION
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
    generate_upstream(tmp)

    before = snapshot_tree(tmp)

    try:
        result = audit_mod.run(audit_timestamp=FIXED_TIMESTAMP)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check(
        "Audit engine completes for the isolation base", generated))
    if not generated:
        return results

    after = snapshot_tree(tmp)

    added = set(after) - set(before)
    results.append(check(
        "Audit run only adds the ledger and evidence reports",
        added == {
            "state/audit/deployment-governance-audit.json",
            "state/reports/deployment-compliance-evidence.json",
        }))

    results.append(check(
        "No source data changed during the audit run",
        all(
            before[key] == after[key]
            for key in set(before) & set(after)
        )))

    return results


# ---------------------------------------------------------------------------
# L. ISOLATED TEMP FIXTURES + READ-ONLY ENGINE
# ---------------------------------------------------------------------------

def run_isolation(tmp):
    print()
    print("🏢 3M SOFTWARE HOUSE — ISOLATED TEMP FIXTURES")
    print()

    build_fixture(tmp, healthy_specs(), dep_audits=healthy_audits())
    patch_modules(tmp)

    results = []

    try:
        result = generate_full(tmp)
        generated = True
    except Exception as exc:
        print(f"   ERROR: {exc}")
        generated = False

    results.append(check("Audit engine generates for the isolation base",
                         generated))
    if not generated:
        return results

    engine = audit_mod
    results.append(check(
        "Ledger and evidence are written inside the temp tree",
        str(ledger_file(tmp)).startswith(str(tmp.resolve()))
        and str(evidence_file(tmp)).startswith(str(tmp.resolve()))))
    results.append(check(
        "Audit engine paths all patched inside the temp tree",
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

    audit_source = (ROOT / "engine" /
                    "deployment_governance_audit_engine.py").read_text(
                        encoding="utf-8")

    results.append(check(
        "Engine carries the read-only guard token",
        "DEPLOYMENT GOVERNANCE AUDIT ENGINE IS READ-ONLY" in audit_source))
    results.append(check(
        "Engine only writes the ledger and evidence paths",
        "save(DEPLOYMENTS" not in audit_source
        and "save(RECOVERY_DIR" not in audit_source
        and "save(STATE_FILE" not in audit_source
        and "save(APPROVALS" not in audit_source
        and "save(LEADS" not in audit_source
        and "save(CLIENTS" not in audit_source))
    results.append(check(
        "Engine carries the full decision vocabulary",
        "DECISIONS" in audit_source
        and all(decision in audit_source
                for decision in EXPECTED_DECISIONS)))
    results.append(check(
        "Engine carries the genesis chain root",
        "GENESIS_AUDIT_HASH" in audit_source))
    results.append(check(
        "Engine carries both report identities",
        "deployment-governance-audit.json" in audit_source
        and "deployment-compliance-evidence.json" in audit_source
        and "AUDIT_VERSION" in audit_source
        and "EVIDENCE_VERSION" in audit_source))
    results.append(check(
        "Engine surfaces structured validation errors",
        "GOVERNANCE AUDIT VALIDATION ERROR" in audit_source
        and "GovernanceAuditValidationError" in audit_source))
    results.append(check(
        "Engine output is deterministic",
        "sort_keys=True" in audit_source
        and "separators=(\",\", \":\")" in audit_source))

    loop_source = (ROOT / "engine" / "loop.py").read_text(
        encoding="utf-8")
    loop_tokens = [
        token for token in M17_TOKENS
        if token in loop_source
    ]
    results.append(check(
        "engine/loop.py carries no Milestone-17 token",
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
    print("🏢 3M SOFTWARE HOUSE — GOVERNANCE AUDIT LEDGER")
    print("   AUDIT REGRESSION (ISOLATED)")
    print()

    all_results = []
    live_before = snapshot_live()

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        all_results += run_healthy_ledger(tmp_path)
        all_results += run_append_only(tmp_path)
        all_results += run_deterministic_hashes(tmp_path)
        all_results += run_duplicate_audit_ids(tmp_path)
        all_results += run_broken_chain(tmp_path)
        all_results += run_invalid_governance_report(tmp_path)
        all_results += run_invalid_policy_report(tmp_path)
        all_results += run_invalid_monitoring_report(tmp_path)
        all_results += run_compliance_evidence(tmp_path)
        all_results += run_deterministic_output(tmp_path)
        all_results += run_protected_data(tmp_path)
        all_results += run_isolation(tmp_path)

    all_results += run_static_scan()

    live_after = snapshot_live()
    all_results.append(check(
        "Live repo data untouched by entire regression",
        live_after == live_before))

    print()
    print("📊 GOVERNANCE AUDIT LEDGER REGRESSION RESULT")

    if all(all_results):
        print("✅ OVERALL: PASS")
        print()
        print("Audit entries are appended immutably to the ledger, each")
        print("  chained to its predecessor by a deterministic SHA-256 hash")
        print("  rooted at a fixed genesis hash.")
        print("Re-running with the same timestamp is idempotent; a new")
        print("  timestamp records a new audit event without touching prior")
        print("  entries.")
        print("The compliance evidence report is deterministic and derives")
        print("  governance, policy, monitoring, approval and audit")
        print("  summaries plus a deterministic compliance score.")
        print("Validation rejects invalid reports, duplicate audit ids,")
        print("  broken hash chains, missing required fields and unresolved")
        print("  deployment/governance references with structured errors.")
        print("No new lifecycle stages; engine/loop.py unchanged.")
        print("All tests ran against isolated temp fixtures.")
        print("Live repo data was not read or written by the engine.")
        return 0

    failed = sum(1 for result in all_results if not result)
    print(f"❌ OVERALL: FAIL ({failed} failed checks)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
