#!/usr/bin/env python3

"""
3M AI Labs — Research Engine

Purpose:
    Discover, verify, score, and save software-development opportunities.

Safety:
    Research only.
    No client contact.
    No proposal submission.
    No account creation.
    No spending.
    No external commitments.
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent

LEADS_DIR = ROOT / "leads"
LEADS_INDEX = LEADS_DIR / "index.json"
STATE_FILE = ROOT / "state" / "loop-state.json"


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


SIMULATION_ONLY = True


def assert_simulation_only():
    """Research must remain simulation-only and fail closed."""
    if not SIMULATION_ONLY:
        raise RuntimeError(
            "🛑 SAFETY VIOLATION: Research engine must remain "
            "simulation-only."
        )


def slugify(value):
    value = value.lower().strip()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-")


def verify_candidate(candidate):
    """
    Apply the hard acceptance gate from OPPORTUNITY_RULES.md.

    This function does not browse by itself.
    It evaluates evidence supplied by the research layer.
    """

    required_fields = [
        "listing_url",
        "page_title",
        "listing_title",
        "current_status",
        "engagement_type",
        "technical_requirements",
    ]

    missing = []

    for field in required_fields:
        value = candidate.get(field)

        if value is None or value == "" or value == "Not stated":
            missing.append(field)

    if missing:
        return {
            "qualified": False,
            "reason": "Missing verification fields",
            "missing": missing,
        }

    if not candidate.get("page_opened"):
        return {
            "qualified": False,
            "reason": "Specific listing page was not verified",
            "missing": [],
        }

    if not candidate.get("unique_listing"):
        return {
            "qualified": False,
            "reason": "Unique listing URL was not verified",
            "missing": [],
        }

    if not candidate.get("current"):
        return {
            "qualified": False,
            "reason": "Current listing status was not verified",
            "missing": [],
        }

    if not candidate.get("paid_project"):
        return {
            "qualified": False,
            "reason": "Paid freelance/contract/project evidence not verified",
            "missing": [],
        }

    if candidate.get("employment_listing"):
        return {
            "qualified": False,
            "reason": "Employment listing",
            "missing": [],
        }

    if not candidate.get("technical_project"):
        return {
            "qualified": False,
            "reason": "Technical development requirement not verified",
            "missing": [],
        }

    evidence_level = candidate.get("evidence_level")

    if evidence_level not in {"A", "B"}:
        return {
            "qualified": False,
            "reason": "Evidence level must be A or B",
            "missing": [],
        }

    return {
        "qualified": True,
        "reason": "Hard acceptance gate passed",
        "missing": [],
    }


def calculate_score(candidate):
    """
    Calculate an internal 0–100 opportunity score.

    This score must never override the hard acceptance gate.
    """

    technical = int(candidate.get("technical_fit", 0))
    commercial = int(candidate.get("commercial_fit", 0))
    legitimacy = int(candidate.get("legitimacy", 0))

    technical = max(0, min(100, technical))
    commercial = max(0, min(100, commercial))
    legitimacy = max(0, min(100, legitimacy))

    overall = round(
        technical * 0.40
        + commercial * 0.30
        + legitimacy * 0.30
    )

    return {
        "technical_fit": technical,
        "commercial_fit": commercial,
        "legitimacy": legitimacy,
        "overall_score": overall,
    }


def build_lead(candidate, loop_id, lead_number):
    lead_id = f"lead-{loop_id:03d}-{lead_number:03d}"

    client = candidate.get("client", "Not stated")
    project = candidate.get("listing_title", "Untitled opportunity")

    verification = verify_candidate(candidate)
    scores = calculate_score(candidate)

    qualification = "A" if (
        verification["qualified"]
        and scores["overall_score"] >= 80
    ) else "B" if (
        verification["qualified"]
        and scores["overall_score"] >= 60
    ) else "C"

    status = (
        "proposal_ready"
        if qualification == "A"
        else "new"
        if qualification == "B"
        else "rejected"
    )

    return {
        "lead_id": lead_id,
        "loop_id": loop_id,

        "client": client,
        "project": project,

        "problem": candidate.get(
            "project_summary",
            "Not stated",
        ),

        "source_url": candidate.get(
            "listing_url",
            "Not stated",
        ),

        "evidence": candidate.get(
            "browser_verified_evidence",
            "Not stated",
        ),

        "skills_required": candidate.get(
            "skills_required",
            [],
        ),

        "budget": candidate.get(
            "budget",
            "Not stated",
        ),

        "deadline": candidate.get(
            "deadline",
            "Not stated",
        ),

        "remote_onsite": candidate.get(
            "remote_onsite",
            "Not stated",
        ),

        "engagement_type": candidate.get(
            "engagement_type",
            "Not stated",
        ),

        "technical_fit": scores["technical_fit"],
        "commercial_fit": scores["commercial_fit"],
        "legitimacy": scores["legitimacy"],
        "overall_score": scores["overall_score"],

        "evidence_level": candidate.get(
            "evidence_level",
            "C",
        ),

        "qualification": qualification,
        "qualification_reason": verification["reason"],

        "red_flags": candidate.get(
            "red_flags",
            [],
        ),

        "missing_information": candidate.get(
            "missing_information",
            [],
        ),

        "clarification_questions": candidate.get(
            "clarification_questions",
            [],
        ),

        "proposal_angle": candidate.get(
            "proposal_angle",
            "",
        ),

        "status": status,

        "page_opened": bool(
            candidate.get("page_opened")
        ),

        "current_verified": bool(
            candidate.get("current")
        ),

        "paid_project_verified": bool(
            candidate.get("paid_project")
        ),

        "researched_at": utc_now(),
    }


def save_lead(lead):
    client_slug = slugify(lead["client"])

    path = (
        LEADS_DIR
        / f"{lead['lead_id']}-{client_slug}.json"
    )

    save_json(path, lead)

    return path


def run_research(candidates, loop_id=None):
    """
    Process candidate evidence into verified, scored, saved leads.

    Every candidate passes through the hard acceptance gate
    (verify_candidate) and scoring (calculate_score) via build_lead,
    preserving the original per-candidate behavior exactly.

    Deterministic lead ids (lead-<loop>-<n>) make replay idempotent:
    re-running overwrites the same files and creates no duplicates.

    Returns the list of saved leads.
    """
    assert_simulation_only()

    if loop_id is None:
        try:
            state = load_json(STATE_FILE)
            loop_id = int(state.get("loop_id", 0))
        except Exception:
            loop_id = 0

    created = []

    for number, candidate in enumerate(candidates, start=1):
        lead = build_lead(candidate, loop_id, number)
        save_lead(lead)
        created.append(lead)

    return created


def main():
    print()
    print("🏢 3M AI LABS — RESEARCH ENGINE")
    print()
    print("Mode: RESEARCH ONLY")
    print()
    print("🛑 External communication: BLOCKED")
    print("🛑 Proposal submission: BLOCKED")
    print("🛑 Account creation: BLOCKED")
    print("🛑 Money spending: BLOCKED")
    print()

    state = load_json(STATE_FILE)
    loop_id = state.get("loop_id", 0)

    print(f"Current loop: {loop_id}")
    print()
    print("Research engine initialized.")
    print()
    print("Next step:")
    print("  1. Obtain real candidate listings.")
    print("  2. Open and verify each specific listing.")
    print("  3. Build candidate evidence.")
    print("  4. Run the hard acceptance gate.")
    print("  5. Score qualified opportunities.")
    print("  6. Save verified leads.")
    print()
    print("No external action will be performed.")


if __name__ == "__main__":
    main()
