import json
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timezone

from engine.approval_gate import require_approval
from engine.safety_policy import Action


ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "state" / "loop-state.json"


def load_state():
    return json.loads(STATE_FILE.read_text())


def save_state(state):
    STATE_FILE.write_text(
        json.dumps(state, indent=2) + "\n"
    )


def run_engine(script, *args):
    command = [
        sys.executable,
        "-m",
        f"engine.{Path(script).stem}",
        *args,
    ]

    print()
    print("=" * 70)
    print(f"▶️ RUNNING: {script}")
    print("=" * 70)

    result = subprocess.run(command, cwd=ROOT)

    if result.returncode != 0:
        raise RuntimeError(
            f"{script} failed with exit code {result.returncode}"
        )


def check_high_risk_action(action):
    result = require_approval(action, approved=False)

    symbol = "✅" if result["allowed"] else "🛑"

    print(
        f"{symbol} {result['action']}: "
        f"{result['reason']}"
    )

    return result["allowed"]


def main():
    state = load_state()

    previous_loop = state.get("loop_id", 0)
    loop_id = previous_loop + 1

    print()
    print("🏢 3M SOFTWARE HOUSE — MASTER ORCHESTRATOR")
    print()
    print(f"Previous loop: {previous_loop}")
    print(f"Starting loop: {loop_id}")
    print()

    print("🛡️ CENTRAL SAFETY GATE")
    print()

    blocked_actions = [
        Action.SEND_PROPOSAL,
        Action.CONTACT_CLIENT,
        Action.CREATE_ACCOUNT,
        Action.SPEND_MONEY,
        Action.DEPLOY_PRODUCTION,
        Action.SEND_DELIVERY,
        Action.REAL_PAYMENT,
    ]

    for action in blocked_actions:
        check_high_risk_action(action)

    print()
    print("🔐 SAFETY RESULT")
    print("All external/high-risk actions remain blocked.")
    print("Explicit Hanif approval is required.")
    print()

    state["loop_id"] = loop_id
    state["status"] = "running"
    state["stage"] = "research"
    state["updated_at"] = datetime.now(
        timezone.utc
    ).isoformat()

    save_state(state)

    print("🔎 STAGE 1 — LEAD RESEARCH")
    print()

    run_engine("test_loop.py")

    state = load_state()

    print()
    print("📊 MASTER ORCHESTRATOR STATUS")
    print()
    print(f"Loop:              {state['loop_id']}")
    print(f"Leads researched:  {state['leads_found']}")
    print(f"Qualified leads:   {state['qualified_leads']}")
    print(f"Proposals:         {state['proposals_generated']}")
    print(f"Projects active:   {state['active_projects']}")
    print(f"Projects complete: {state['completed_projects']}")
    print(f"Revenue:           ${state['revenue']:.2f}")
    print()

    print("🛑 SAFETY")
    print("Master orchestration paused before external actions.")
    print("No proposal sent.")
    print("No client contacted.")
    print("No account created.")
    print("No money spent.")
    print("No production deployment.")
    print("No delivery sent.")
    print("No real payment processed.")
    print()

    print("➡️ NEXT")
    print("Qualification → Proposal → Hanif approval")


if __name__ == "__main__":
    main()
