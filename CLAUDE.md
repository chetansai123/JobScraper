# JobScraper — Project Rules

Inherits all rules from ~/.claude/CLAUDE.md (global). Project-specific additions below.

## Role Scope
React/JavaScript frontend, MERN fullstack, Node.js backend only.
Angular, Java, Python, Go, Ruby, PHP, .NET = reject silently.

### Stack definitions (non-negotiable)
- **Frontend**: React.js MUST be the primary/main tech stack. Not "mentioned". Not a minor bonus. The JD must require React as the core frontend framework. Accept alongside: TypeScript, Next.js, Redux, GraphQL.
- **Fullstack**: Must require React + Node.js together (MERN / JavaScript full-stack). If backend is Java/Python/Go = reject.
- **Backend**: Must require Node.js or Express.js as primary runtime. Not "any backend" — specifically Node/JS backend.

## HARD RULE: Apply URL must be the actual company careers page
NEVER use aggregator URLs as apply_url. The user CANNOT apply through RemoteOK, WeWorkRemotely, Remotive, Himalayas, Arc.dev, or any other aggregator — these are paid services that wall off applications.

apply_url MUST be one of:
- `https://*.greenhouse.io/...` — Greenhouse ATS
- `https://jobs.lever.co/...` or `https://app.lever.co/...` — Lever ATS
- `https://jobs.ashbyhq.com/...` — Ashby ATS
- `https://*.workable.com/...` — Workable ATS
- `https://*.smartrecruiters.com/...` — SmartRecruiters ATS
- `https://company.com/careers/...` — Direct company careers page
- `https://company.com/jobs/...` — Direct company jobs page

If the only URL is from remoteok.com / weworkremotely.com / remotive.io / arc.dev / himalayas.app / wellfound.com / workingnomads.com → the scraper MUST follow the "Apply" button on that aggregator page to get the real company URL before storing apply_url. If the real URL cannot be obtained → SKIP that job entirely. Do NOT store aggregator URLs.

## HARD RULE: Remote = open to India
"Remote" jobs are ONLY included if they are genuinely open to workers based in India.

INCLUDE:
- Location says "Remote" with no country restriction
- Location says "Worldwide" or "Anywhere in the World" or "Global Remote"
- Location says "India" or specific Indian cities
- Location says "Asia" or "APAC" (includes India)

EXCLUDE (these require local work authorization — India-based worker cannot apply):
- "Remote - United States" or "Remote - US" or "US Remote" → NOT open to India
- "Remote - Canada" or "Canada Remote" → NOT open to India
- "Remote - UK" or "Remote - Germany" or any single European country → NOT open to India
- "Remote - Americas" or "Americas" → usually NOT open to India (assume US/LATAM only unless JD says otherwise)
- "Hybrid - [Any City]" → NOT remote, requires physical presence

When in doubt: if the location names a specific western country and does NOT say "worldwide/global/open to all" → EXCLUDE.

## HARD RULE: JD text must be clean plain text before keyword matching
All JD text (jd_text field) must be stored and searched as plain text — not HTML, not HTML-entity-encoded.
Before any keyword search (react, javascript, node.js, etc.), the text MUST be unescaped and stripped of HTML tags.
Entity-encoded HTML like `&lt;div&gt;react&lt;/div&gt;` will cause react keyword to be MISSED — this is a critical pipeline bug.

Fix: always run `html.unescape(text)` then `re.sub(r'<[^>]+>', ' ', text)` BEFORE storing jd_text and BEFORE keyword matching.

## HARD RULE: Job title is a primary signal — use it
If the job TITLE contains "React", "Node.js", "JavaScript", "MERN", "Frontend", "Fullstack" etc., it PASSES the stack check regardless of what the JD body says.
Agents must check the title FIRST. If title matches → include, then verify JD.
Do NOT reject a job titled "React Developer" or "Node.js Engineer" because the JD extraction failed or keywords weren't found in the body.

## HARD RULE: Fix broken scrapers — never accept 0 permanently
If a scraper returns 0 jobs, it must be FIXED, not left broken. The pipeline must produce 600+ raw jobs per run to get 100+ after filtering.
Sources returning 0 must be investigated and repaired or replaced with a working alternative.
Current broken sources that MUST be fixed before any final run:
- Wellfound (DataDome) — use Apify actor or alternative source
- Himalayas (Cloudflare) — use Apify WebSearch for their jobs
- Cutshort — investigate anti-bot, use API if available
- Instahyre — investigate API endpoint
- Foundit — investigate

## Data Integrity
- Never fabricate a job posting or URL. Only use data from output/raw/*.json.
- Never guess experience requirements. Extract exactly what the JD states.
- apply_url must be the ORIGINAL employer URL — see HARD RULE above.

## Salary Filter
- India roles: minimum 16 LPA. If salary stated AND below 16 LPA → reject.
- Remote USD/EUR roles: no floor — include all. USD remote jobs do not need a salary floor.

## When to call Python
Use Bash tool to run scrapers: `python scrape.py --sources <categories> --days <n>`
Do NOT attempt to scrape yourself with browser tools — the Python scraper handles that.

## Candidate Profile
Loaded at runtime from `config/candidate_profile.yaml` (gitignored — copy
`config/candidate_profile.example.yaml` and fill in your own values; see
README.md). Holds: name, experience summary, max years of experience to
target, salary floor, primary/secondary stack, and location.

## Output
Always produce two HTML files: output/active/ and output/rejected/
Call `python reports/generate.py` after agents complete.
Every apply_url in the active report MUST be a direct company application page — not an aggregator.
