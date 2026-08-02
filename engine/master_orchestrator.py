import json
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timezone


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
        str(ROOT / "engine" / script),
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
    print("🛡️ SAFETY MODE")
    print("External communication: BLOCKED")
    print("Real payments: BLOCKED")
    print("Production deployment: BLOCKED")
    print("Account creation: BLOCKED")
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
    print()
    print("➡️ NEXT")
    print("Qualification → Proposal → Hanif approval")


if __name__ == "__main__":
    main()
