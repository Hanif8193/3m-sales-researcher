# 3M Software House — Loop Engine

## Mission

Coordinate the complete sales-to-delivery workflow for the 3M Software House.

## Core loop

RESEARCH
→ QUALIFY
→ SAVE LEADS
→ GENERATE A-GRADE PROPOSALS
→ CREATE APPROVAL REQUESTS
→ UPDATE STATE
→ UPDATE REPORT

## Stage 1 — RESEARCH

Research public and current software-development opportunities.

Allowed:
- public freelance opportunities
- active project requests
- GitHub implementation requests
- company development requirements
- SaaS opportunities
- AI/automation opportunities

Maximum leads per loop:
3

Research must provide evidence and source URLs.

## Stage 2 — QUALIFY

Score every lead from 0-10 using:

leads/qualification-rules.md

Classification:

A = 8-10
B = 5-7
C = 0-4

Only A-grade leads continue to proposal generation.

## Stage 3 — SAVE LEADS

Every researched lead must be saved as an individual JSON file under:

leads/

The structure must follow:

leads/lead-schema.json

Update:

leads/index.json

## Stage 4 — PROPOSALS

Only A-grade leads may receive proposal drafts.

Use:

proposals/proposal-instructions.md

Proposal status:

PENDING_APPROVAL

Never send automatically.

## Stage 5 — APPROVAL

For every proposal create an approval record under:

approvals/

Use:

approvals/approval-schema.json

Status:

PENDING_APPROVAL

Hanif approval is mandatory before external communication.

## Stage 6 — STATE

Update:

state/loop-state.json

Track:

- loop_id
- stage
- leads_found
- qualified_leads
- proposals_generated
- proposals_pending_approval
- proposals_sent
- client_replies
- active_projects
- completed_projects
- revenue

## Stage 7 — REPORT

Update:

reports/loop-<number>.md

Every report must contain:

- leads researched
- A-grade leads
- B-grade leads
- rejected leads
- proposals generated
- proposals awaiting approval
- proposals sent
- client replies
- active projects
- completed projects
- revenue
- Hanif action required
- next loop

## Safety

The engine must STOP when an action requires Hanif approval.

Never automatically:

- contact a prospect
- send a proposal
- submit an application
- create an account
- accept a contract
- negotiate price
- spend money
- issue refunds
- deploy production systems
- delete important client data

## Loop output

At the end of every loop produce:

🏢 3M SOFTWARE HOUSE — LOOP #XXX

🔎 SALES
Leads researched:
A-grade:
B-grade:
Rejected:

📝 PROPOSALS
Generated:
Pending approval:
Approved:
Sent:

💬 CLIENTS
Replies:
Interested:
Negotiations:

💻 PROJECTS
Active:
Completed:

💰 FINANCE
Revenue:

🛑 HANIF ACTION
Required action:

⏭️ NEXT LOOP
Next stage:

## Model failure handling

If the configured model/provider fails:

1. Do not fabricate research.
2. Do not create fake leads.
3. Do not claim the loop completed.
4. Preserve existing state.
5. Report the provider failure.
6. STOP safely.

## Current development mode

Until model routing is verified, the loop engine must operate in:

RESEARCH + QUALIFY TEST MODE

No external communication is permitted.
