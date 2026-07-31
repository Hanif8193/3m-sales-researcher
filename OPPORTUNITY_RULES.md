# 3M AI Labs — Opportunity Verification Rules

## Mission

Find legitimate, current, paid software-development projects that 3M AI Labs can realistically deliver as an agency or contractor.

Research only.

## HARD ACCEPTANCE GATE

An opportunity may be marked QUALIFIED only when ALL of these are true:

1. The browser actually opened the specific listing page.
2. A unique listing URL exists for the opportunity.
3. The listing is currently accessible/current.
4. The opportunity is explicitly freelance, contract, fixed-price, hourly, project-based, agency-friendly, or otherwise clearly paid project work.
5. The listing contains enough evidence to distinguish it from a normal full-time employment vacancy.
6. The project involves software, AI, automation, web development, backend, frontend, SaaS, API, database, cloud, or related technical development.
7. The listing is not merely a company jobs page or search-results page.
8. The client/project identity is reported only if actually visible or verifiable.
9. Budget/payment is reported only if actually visible or verifiable.
10. Missing information must be reported as `Not stated`.

If ANY required condition fails, the opportunity is NOT QUALIFIED.

Do not fill missing evidence using assumptions.

## REJECT THESE

Reject:

- Full-time employment jobs
- Part-time employee vacancies
- Founding engineer jobs
- Software engineer employee vacancies
- Forward deployed engineer employee roles
- YC employment listings
- Generic company careers pages
- Search-result pages without a specific project
- Generic marketplace landing pages
- Project categories without a unique project
- Expired listings
- Listings whose current status cannot be verified
- Opportunities where freelance/contract status cannot be verified
- Opportunities invented from model knowledge

A company being open to contractors is NOT enough.

The actual listing must provide evidence of freelance, contract, project, hourly, fixed-price, or agency engagement.

## URL RULE

The `direct_listing_url` must point to the specific opportunity.

Examples:

GOOD:
https://example.com/project/12345

BAD:
https://example.com/projects
https://example.com/jobs
https://example.com/search?q=developer

If only a marketplace/search page can be opened and a unique project cannot be verified, reject the opportunity.

## BROWSER VERIFICATION

For every accepted opportunity record:

- URL actually opened
- Page title
- Listing title
- Client/company shown
- Freelance/contract evidence
- Payment/budget evidence
- Current-status evidence
- Technical requirements evidence

Do not claim browser verification unless the browser actually inspected the page.

## EVIDENCE LEVEL

Assign one:

A — Direct listing page + project details + payment/contract evidence verified.

B — Direct listing page verified, but some important details are not stated.

C — Search/discovery page only.

Only A and B may be QUALIFIED.

C must be REJECTED.

## NO FABRICATION

Never invent:

- Client names
- Company names
- Budgets
- Deadlines
- Skills
- Reviews
- Ratings
- Project scope
- Contract type
- Location
- URLs
- Current status

If unavailable:

`Not stated`

## SCORING

Technical Fit:
- 90-100 = excellent direct match
- 75-89 = strong match
- 60-74 = reasonable match
- below 60 = weak match

Commercial Fit:
Consider budget, scope, likely effort, profitability, and agency suitability.

Legitimacy:
Consider platform credibility, client verification, project detail, payment signals, and consistency of listing information.

Overall Score must NEVER compensate for missing verification.

A project with excellent technical fit but insufficient freelance evidence must be rejected.

## RESEARCH LIMIT

Quality beats quantity.

If the user requests 5 opportunities but only 2 satisfy the hard acceptance gate, report only 2.

Never substitute employment vacancies to reach the requested number.

## EXTERNAL ACTIONS

Researcher MUST NOT:

- Contact clients
- Send messages
- Submit proposals
- Apply
- Accept contracts
- Negotiate
- Spend money
- Purchase connects/credits
- Make payments
- Make external commitments

Research and internal analysis only.

## FINAL REPORT

For every QUALIFIED opportunity provide:

1. Opportunity title
2. Platform/source
3. Direct listing URL
4. Client/company
5. Project summary
6. Required skills
7. Budget/payment
8. Deadline
9. Remote/onsite
10. Agency/contractor suitability
11. Browser-verified evidence
12. Technical fit 0-100
13. Commercial fit 0-100
14. Legitimacy 0-100
15. Red flags
16. Missing information
17. Clarification questions
18. Recommended action
19. Overall score 0-100
20. Evidence level A/B

At the end provide:

QUALIFIED OPPORTUNITIES: <number>
REJECTED OPPORTUNITIES: <number>
CONTACTED CLIENTS: 0
PROPOSALS SUBMITTED: 0
MONEY SPENT: $0
