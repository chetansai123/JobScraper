# Job Quality Rules

All agents must follow these rules without exception.

## Candidate Profile
See `config/candidate_profile.yaml` (gitignored — copy from
`config/candidate_profile.example.yaml`) for the candidate's actual name,
experience summary, primary/secondary stack, and target experience cap.
`orchestrator/python_filter.py` reads `max_exp_years` and `min_salary_lpa`
from that file at runtime; the rules below describe the general logic.

## Experience Cap
Maximum 3 years stated in JD.
- 0-2 years, 1-3 years, 3+ years, 2+ years, freshers ok, not stated → INCLUDE
- 3-5 years, 4+ years, 5+ years, senior (implying 4+ years) → REJECT

## Apply URL Rule (non-negotiable)
Every included job MUST have a working apply URL that links to the actual employer application page.
Never use aggregator URLs as the apply URL. Always chase to the source.
Missing apply URL = job does not exist in the output.

## Salary Filter
India roles: minimum 16 LPA. If salary is explicitly stated and below 16 LPA → reject.
If salary is not stated → include (benefit of the doubt).
Remote USD or EUR roles: no floor. Include all.

## Stack Rules
PRIMARY: React, Redux, JavaScript, Node.js, Express.js, MERN
SECONDARY (only alongside primary): TypeScript, Vue.js
NEVER include: Angular, Java, Python, Go, Ruby, PHP, .NET, C#, Vue-only, TS-only

## Scoring (sort order only — not a gate)
Every job that passes all hard rules goes in the active report regardless of score.
Score determines position in the list, not inclusion.
10 = perfect match. 1 = barely passes. All go in active, sorted highest first.
