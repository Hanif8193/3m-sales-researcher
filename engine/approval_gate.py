"""
3M SOFTWARE HOUSE — CENTRAL APPROVAL GATE

All high-risk actions must pass through this gate.

Default behavior:
- Internal actions may proceed.
- External/high-risk actions are blocked.
- Explicit Hanif approval is required.
"""

from engine.safety_policy import Action, check_action


def require_approval(action: Action, approved: bool = False) -> dict:
    """
    Check whether an action is permitted.

    Returns a structured result instead of silently allowing
    a blocked action.
    """

    result = check_action(action, approved=approved)

    if result["allowed"]:
        return {
            "allowed": True,
            "action": action.value,
            "status": "APPROVED",
            "reason": result["reason"],
        }

    return {
        "allowed": False,
        "action": action.value,
        "status": "BLOCKED",
        "reason": result["reason"],
    }


def enforce(action: Action, approved: bool = False) -> None:
    """
    Enforce the safety gate.

    Raises PermissionError when an action is not approved.
    """

    result = require_approval(action, approved=approved)

    if not result["allowed"]:
        raise PermissionError(
            f"🛑 BLOCKED: {action.value} — {result['reason']}"
        )


def print_gate_result(action: Action, approved: bool = False) -> None:
    """Display the approval decision."""

    result = require_approval(action, approved=approved)

    symbol = "✅" if result["allowed"] else "🛑"

    print(f"{symbol} {result['action']}")
    print(f"   Status: {result['status']}")
    print(f"   Reason: {result['reason']}")


if __name__ == "__main__":
    print()
    print("🏢 3M SOFTWARE HOUSE — APPROVAL GATE TEST")
    print()

    print("Internal action:")
    print_gate_result(Action.INTERNAL_RESEARCH)

    print()
    print("Risky action without approval:")
    print_gate_result(Action.SEND_PROPOSAL)

    print()
    print("Risky action with explicit approval:")
    print_gate_result(Action.SEND_PROPOSAL, approved=True)

    print()
