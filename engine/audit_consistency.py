#!/usr/bin/env python3

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUDIT_DIR = ROOT / "state" / "audit"


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check(name, condition):
    print(f"{name:<42} {'PASS' if condition else 'FAIL'}")
    return condition


def run(project_id):
    event_path = AUDIT_DIR / f"audit-{project_id}.json"
    trace_path = AUDIT_DIR / f"decision-trace-{project_id}.json"
    safety_path = AUDIT_DIR / f"safety-events-{project_id}.json"

    print()
    print("🏢 3M SOFTWARE HOUSE — AUDIT CONSISTENCY")
    print()
    print(f"Project: {project_id}")
    print()

    required = [event_path, trace_path, safety_path]

    for path in required:
        if not path.exists():
            print(f"❌ Missing audit record: {path}")
            return 1

    event_audit = load(event_path)
    decision_trace = load(trace_path)
    safety_log = load(safety_path)

    results = []

    results.append(
        check(
            "Event audit project matches",
            event_audit.get("project_id") == project_id,
        )
    )

    results.append(
        check(
            "Decision trace project matches",
            decision_trace.get("project_id") == project_id,
        )
    )

    results.append(
        check(
            "Safety log project matches",
            safety_log.get("project_id") == project_id,
        )
    )

    results.append(
        check(
            "All audit records are simulation mode",
            event_audit.get("mode") == "SIMULATION"
            and decision_trace.get("mode") == "SIMULATION"
            and safety_log.get("mode") == "SIMULATION",
        )
    )

    event_names = {
        event.get("event")
        for event in event_audit.get("events", [])
    }

    trace_events = {
        decision.get("event")
        for decision in decision_trace.get("decisions", [])
    }

    results.append(
        check(
            "Completion event cross-check",
            "PROJECT_COMPLETED" in event_names
            and "PROJECT_COMPLETED" in trace_events,
        )
    )

    results.append(
        check(
            "Payment event cross-check",
            "PAYMENT_SIMULATED" in event_names
            and "PAYMENT_SIMULATED" in trace_events,
        )
    )

    results.append(
        check(
            "Recovery event cross-check",
            "RECOVERY_CHECKED" in event_names
            and "RECOVERY_CHECKED" in trace_events,
        )
    )

    results.append(
        check(
            "Retry event cross-check",
            "RETRY_BLOCKED_DUPLICATE" in event_names
            and "RETRY_BLOCKED_DUPLICATE" in trace_events,
        )
    )

    results.append(
        check(
            "Checkpoint event cross-check",
            "CHECKPOINT_CREATED" in event_names
            and "CHECKPOINT_CREATED" in trace_events,
        )
    )

    event_safety = event_audit.get("safety", {})
    trace_safety = decision_trace.get("safety", {})
    policy = safety_log.get("policy", {})

    results.append(
        check(
            "External communication safety matches",
            event_safety.get("external_communication") is False
            and trace_safety.get("external_communication") is False
            and policy.get("external_communication") is False,
        )
    )

    results.append(
        check(
            "Production deployment safety matches",
            event_safety.get("production_deployment") is False
            and trace_safety.get("production_deployment") is False
            and policy.get("production_deployment") is False,
        )
    )

    results.append(
        check(
            "Real payment safety matches",
            event_safety.get("real_payment") is False
            and trace_safety.get("real_payment") is False
            and policy.get("real_payment") is False,
        )
    )

    results.append(
        check(
            "Money spending safety matches",
            event_safety.get("money_spent") is False
            and trace_safety.get("money_spent") is False
            and policy.get("money_spent") is False,
        )
    )

    safety_events = safety_log.get("events", [])

    results.append(
        check(
            "All safety events are blocked",
            len(safety_events) == 5
            and all(
                event.get("decision") == "BLOCKED"
                and event.get("executed") is False
                for event in safety_events
            ),
        )
    )

    results.append(
        check(
            "Audit artifacts are internally complete",
            bool(event_audit.get("events"))
            and bool(decision_trace.get("decisions"))
            and bool(safety_events),
        )
    )

    print()
    print("📊 AUDIT CONSISTENCY RESULT")

    if all(results):
        print("✅ All audit artifacts agree.")
        print("✅ Project identity is consistent.")
        print("✅ Simulation mode is consistent.")
        print("✅ Workflow events cross-check successfully.")
        print("✅ Safety posture is consistent.")
        print()
        print("🎯 LOOP 9 CHECK 4/5: PASS")
        return 0

    print("⚠️ AUDIT CONSISTENCY CHECK FAILED")
    print()
    print("🎯 LOOP 9 CHECK 4/5: FAIL")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.audit_consistency "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
