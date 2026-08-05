"""
3M SOFTWARE HOUSE — CENTRAL SAFETY POLICY

This module defines actions that require explicit Hanif approval.
Simulation/internal actions remain allowed.

No external communication, real payment, production deployment,
account creation, or money spending is permitted by default.
"""

from enum import Enum


class Action(str, Enum):
    READ_DATA = "READ_DATA"
    INTERNAL_RESEARCH = "INTERNAL_RESEARCH"
    DRAFT_PROPOSAL = "DRAFT_PROPOSAL"
    RUN_TESTS = "RUN_TESTS"
    RUN_QA = "RUN_QA"
    PREPARE_DEPLOYMENT = "PREPARE_DEPLOYMENT"

    SEND_PROPOSAL = "SEND_PROPOSAL"
    CONTACT_CLIENT = "CONTACT_CLIENT"
    CREATE_ACCOUNT = "CREATE_ACCOUNT"
    SPEND_MONEY = "SPEND_MONEY"
    DEPLOY_PRODUCTION = "DEPLOY_PRODUCTION"
    SEND_DELIVERY = "SEND_DELIVERY"
    REAL_PAYMENT = "REAL_PAYMENT"


APPROVAL_REQUIRED = {
    Action.SEND_PROPOSAL,
    Action.CONTACT_CLIENT,
    Action.CREATE_ACCOUNT,
    Action.SPEND_MONEY,
    Action.DEPLOY_PRODUCTION,
    Action.SEND_DELIVERY,
    Action.REAL_PAYMENT,
}


def requires_hanif_approval(action: Action) -> bool:
    """Return True when an action requires explicit Hanif approval."""
    return action in APPROVAL_REQUIRED


def check_action(action: Action, approved: bool = False) -> dict:
    """
    Evaluate whether an action may proceed.

    Approval is required for all external/high-risk actions.
    Internal actions are allowed without approval.
    """

    if requires_hanif_approval(action):
        if approved:
            return {
                "allowed": True,
                "action": action.value,
                "reason": "Explicit Hanif approval recorded.",
            }

        return {
            "allowed": False,
            "action": action.value,
            "reason": "Explicit Hanif approval required.",
        }

    return {
        "allowed": True,
        "action": action.value,
        "reason": "Internal action allowed by safety policy.",
    }



def enforce(action: Action, approved: bool = False) -> None:
    """
    Central fail-closed enforcement for protected actions.

    Internal actions proceed normally. High-risk actions are blocked
    unless explicit approval is supplied.
    """
    result = check_action(action, approved=approved)

    if not result["allowed"]:
        raise PermissionError(
            f"SAFETY GATE BLOCKED: {result['action']}. "
            f"{result['reason']}"
        )

def print_policy():
    """Display the current safety policy."""
    print()
    print("🛡️ 3M SOFTWARE HOUSE — SAFETY POLICY")
    print()
    print("✅ ALLOWED WITHOUT EXTERNAL ACTION")
    print("   • Internal research")
    print("   • Read/write internal data")
    print("   • Draft proposals")
    print("   • Internal testing")
    print("   • QA / code review")
    print("   • Deployment preparation")
    print()
    print("🔐 HANIF APPROVAL REQUIRED")
    print("   • Send proposal")
    print("   • Contact client")
    print("   • Create external account")
    print("   • Spend money")
    print("   • Production deployment")
    print("   • Send delivery")
    print("   • Real payment")
    print()


if __name__ == "__main__":
    print_policy()
