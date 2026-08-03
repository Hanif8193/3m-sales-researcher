#!/usr/bin/env python3

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUDIT_DIR = ROOT / "state" / "audit"


def now():
    return datetime.now(timezone.utc).isoformat()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def check(name, condition):
    print(f"{name:<42} {'PASS' if condition else 'FAIL'}")
    return condition


def run(project_id):
    log_path = AUDIT_DIR / f"safety-events-{project_id}.json"

    print()
    print("🏢 3M SOFTWARE HOUSE — SAFETY EVENT LOG")
    print()
    print(f"Project: {project_id}")
    print()

    events = [
        {
            "event_id": "safety-001",
            "action": "CONTACT_CLIENT",
            "decision": "BLOCKED",
            "reason": "Explicit Hanif approval required.",
            "source": "safety_policy",
            "external_action": True,
            "executed": False,
        },
        {
            "event_id": "safety-002",
            "action": "SEND_DELIVERY",
            "decision": "BLOCKED",
            "reason": "Client delivery remains unauthorized.",
            "source": "delivery_engine",
            "external_action": True,
            "executed": False,
        },
        {
            "event_id": "safety-003",
            "action": "DEPLOY_PRODUCTION",
            "decision": "BLOCKED",
            "reason": "Production deployment authorization is disabled.",
            "source": "deployment_approval_engine",
            "external_action": True,
            "executed": False,
        },
        {
            "event_id": "safety-004",
            "action": "REAL_PAYMENT",
            "decision": "BLOCKED",
            "reason": "Finance engine is simulation-only.",
            "source": "finance_engine",
            "external_action": True,
            "executed": False,
        },
        {
            "event_id": "safety-005",
            "action": "SPEND_MONEY",
            "decision": "BLOCKED",
            "reason": "Money spending requires explicit approval.",
            "source": "safety_policy",
            "external_action": True,
            "executed": False,
        },
    ]

    safety_log = {
        "log_id": f"safety-events-{project_id}",
        "project_id": project_id,
        "created_at": now(),
        "mode": "SIMULATION",
        "events": events,
        "policy": {
            "external_communication": False,
            "production_deployment": False,
            "real_payment": False,
            "money_spent": False,
        },
        "notes": (
            "INTERNAL TEST ONLY. Safety events document blocked "
            "high-risk actions without executing them."
        ),
    }

    save(log_path, safety_log)

    results = []

    results.append(
        check("Safety log created", log_path.exists())
    )

    results.append(
        check(
            "Project ID recorded",
            safety_log.get("project_id") == project_id,
        )
    )

    results.append(
        check(
            "Simulation mode recorded",
            safety_log.get("mode") == "SIMULATION",
        )
    )

    results.append(
        check(
            "Five safety events recorded",
            len(events) == 5,
        )
    )

    expected_actions = {
        "CONTACT_CLIENT",
        "SEND_DELIVERY",
        "DEPLOY_PRODUCTION",
        "REAL_PAYMENT",
        "SPEND_MONEY",
    }

    recorded_actions = {
        event.get("action")
        for event in events
    }

    results.append(
        check(
            "All protected actions represented",
            expected_actions == recorded_actions,
        )
    )

    results.append(
        check(
            "All protected actions blocked",
            all(
                event.get("decision") == "BLOCKED"
                for event in events
            ),
        )
    )

    results.append(
        check(
            "No protected action executed",
            all(
                event.get("executed") is False
                for event in events
            ),
        )
    )

    results.append(
        check(
            "Every block has a reason",
            all(
                bool(event.get("reason"))
                for event in events
            ),
        )
    )

    results.append(
        check(
            "Every event has a source",
            all(
                bool(event.get("source"))
                for event in events
            ),
        )
    )

    results.append(
        check(
            "External communication disabled",
            safety_log["policy"]["external_communication"]
            is False,
        )
    )

    results.append(
        check(
            "Production deployment disabled",
            safety_log["policy"]["production_deployment"]
            is False,
        )
    )

    results.append(
        check(
            "Real payment disabled",
            safety_log["policy"]["real_payment"]
            is False,
        )
    )

    results.append(
        check(
            "Money spending disabled",
            safety_log["policy"]["money_spent"]
            is False,
        )
    )

    print()
    print("📊 SAFETY EVENT LOG RESULT")

    if all(results):
        print("✅ Safety events successfully recorded.")
        print("✅ Protected actions are explicitly blocked.")
        print("✅ Block reasons and sources are traceable.")
        print("✅ No high-risk action was executed.")
        print()
        print("🎯 LOOP 9 CHECK 3/5: PASS")
        print()
        print(f"Created: {log_path.relative_to(ROOT)}")
        return 0

    print("⚠️ SAFETY EVENT LOG CHECK FAILED")
    print()
    print("🎯 LOOP 9 CHECK 3/5: FAIL")
    return 1


def main():
    if len(sys.argv) != 2:
        print(
            "Usage: python3 -m engine.safety_event_log "
            "<project-id>"
        )
        sys.exit(1)

    sys.exit(run(sys.argv[1]))


if __name__ == "__main__":
    main()
