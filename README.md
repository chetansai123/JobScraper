# JobScraper

A personal job-hunting pipeline that scrapes React/Node.js/MERN job postings from ATS APIs (Greenhouse, Lever, Ashby, Workable, SmartRecruiters), startup boards, and targeted Google Search, then filters them down to a small, high-quality shortlist matched to your actual experience level, stack, location, and salary floor — with every apply link verified live before it reaches the report.

It exists because generic job boards (LinkedIn Jobs, Naukri) bury you under thousands of applicants per posting and mismatched seniority levels. This pipeline is deliberately strict: it would rather hand you 40 correct jobs than 400 noisy ones.

## Architecture

The pipeline runs in four stages, each a separate script/module so you can re-run any stage independently on the same intermediate file:

```
1. SCRAPE           scrape.py  /  scripts/process_google_search_urls.py
   ├─ Direct ATS APIs: Greenhouse, Lever, Ashby, Workable, SmartRecruiters
   │  (no auth needed — public JSON endpoints)
   ├─ Startup/remote boards: HackerNews "Who's Hiring", YCombinator, Wellfound (via Apify)
   └─ Targeted Google Search (via Apify) for company-specific ATS postings
      that the direct scrapers don't cover
   → writes output/raw/scraped_YYYY-MM-DD.json (or a custom path)

2. FILTER            orchestrator/python_filter.py
   Deterministic, regex-based quality gate. For every raw job, in order:
     - title-based role-type reject (QA, DevOps, Sales, Product Manager, ...)
     - seniority-mismatch reject (Senior/Staff/Principal/Lead/SDE-2+, driven
       by config/candidate_profile.yaml's max_exp_years)
     - apply_url must be a direct ATS/company link, never an aggregator
     - IT-services / staffing-agency block (named list + JD self-description
       heuristics, e.g. "digital transformation partner for Fortune 1000")
     - India-accessibility check on the location field AND title (catches
       "Remote (USA Only)" even when the location field just says "Remote")
     - stack classification (frontend / backend / fullstack / wrong_stack —
       React+Java, PHP, Ruby-on-Rails, WordPress, Power Platform, Flutter
       all hard-rejected even if React is also mentioned)
     - experience-cap check (regex over the JD body, driven by max_exp_years)
     - salary floor for India-based roles (driven by min_salary_lpa; remote
       USD/EUR roles have no floor)
   → writes a JSON file with every job carrying either `rejection_reason: null`
     (active) or a specific reason (for the rejected report)

3. VERIFY             orchestrator/verify_urls.py
   HTTP-checks every "active" apply_url. Anything that isn't a live, job-
   specific posting is dropped — not flagged, dropped:
     - dead links (404/410/400)
     - generic company homepage or bare "/careers" listing page (no job ID
       or slug — can't tell if a specific role is even open)
     - ATS-specific "this job is no longer accepting applications" content
   → writes the same shape, with dead jobs re-labeled as rejected

4. REPORT             reports/generate.py
   Renders two static HTML files via Jinja2:
     - output/active/report_<timestamp>.html  — the shortlist, sorted by
       relevance score, grouped by source
     - output/rejected/rejected_<timestamp>.html — everything cut, grouped
       by rejection reason (useful for auditing whether a filter is too
       strict or too loose)
```

A fifth, optional layer — Claude Code sub-agents (`.claude/agents/*.md`) — can do JD-level judgment calls the regex layer can't: e.g. reading a full job description to confirm a "Remote" role's fine-print doesn't secretly restrict it to Brazil, or checking whether a "5+ years" line is a strict requirement or a nice-to-have. These are invoked ad hoc via the Agent tool inside a Claude Code session, not part of the scripted pipeline.

### Why regex instead of an LLM for filtering?

Speed and cost. The Python filter processes 600–900 raw jobs in under a second and needs no API key at all. LLM judgment is reserved for the harder, lower-volume calls (see above) where a regex genuinely can't do the job.

## Project layout

```
config/
  candidate_profile.yaml            gitignored — YOUR name/experience/stack/salary floor
  candidate_profile.example.yaml    template — copy this to candidate_profile.yaml
  filters.yaml                      shared filter reference (blocked companies, keywords)
  ats_companies.yaml                company list queried by the Greenhouse/Lever/Ashby scrapers
  sources.yaml, roles.yaml, indian_companies.yaml, vc_portfolios.yaml

scrapers/
  apis/          Greenhouse, Lever, Ashby, Workable, SmartRecruiters, RemoteOK, etc.
  browser/       HackerNews, YCombinator, Wellfound, Cutshort, ...
  social/        Reddit, LinkedIn posts (via Apify)

scripts/
  process_google_search_urls.py     turns Apify Google Search results into raw job JSON
  process_wellfound_apify.py, process_cutshort_apify.py, process_naukri_apify.py

orchestrator/
  pipeline.py         wires scrapers together for `scrape.py`
  python_filter.py    the quality gate (stage 2 above)
  verify_urls.py       the live-link check (stage 3 above)

reports/generate.py + templates/*.html.j2    HTML report rendering
models/job.py                                 the Job schema (pydantic)
output/raw/, output/active/, output/rejected/ pipeline artifacts (gitignored)
```

## Setup

**1. Clone and install dependencies**

```bash
git clone <this-repo-url>
cd JobScraper
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install   # only needed if you use the browser-based scrapers
```

**2. Set up your secrets — `.env`**

```bash
cp .env.example .env
```

Fill in:

| Variable | Required for | Where to get it |
|---|---|---|
| `APIFY_TOKEN` | Google Search scraping, LinkedIn posts, Wellfound | [console.apify.com/settings/integrations](https://console.apify.com/settings/integrations) — free tier gives ~$5/month credits |
| `REDDIT_CLIENT_ID` / `REDDIT_CLIENT_SECRET` | Reddit scraper (optional) | Create a "script" app at [reddit.com/prefs/apps](https://www.reddit.com/prefs/apps) |
| `REDDIT_USER_AGENT` | Reddit scraper (optional) | Any descriptive string, e.g. `JobScraper/1.0 by YourRedditUsername` |

`.env` is gitignored — it is never committed.

**3. Set up your candidate profile — `config/candidate_profile.yaml`**

```bash
cp config/candidate_profile.example.yaml config/candidate_profile.yaml
```

Fill in your name, total years of experience, `max_exp_years` (the hard cap — jobs requiring more than this are rejected), `min_salary_lpa` (India-only salary floor), and your stack. This file drives the actual filter thresholds in `orchestrator/python_filter.py` at runtime — it is gitignored and never committed. If you skip this step the pipeline still runs, using the fallback defaults defined in `orchestrator/python_filter.py` (see `_PROFILE_DEFAULTS`) — set your own values before your first real run so the results actually match your situation.

## Configuring your job filters

**Every threshold that decides what counts as "a match for me" lives in `config/candidate_profile.yaml` — nowhere else. You must fill this in before running a real search; the whole point of this pipeline is that its filters match *your* profile, not a stranger's.**

1. `cp config/candidate_profile.example.yaml config/candidate_profile.yaml` (if you haven't already from the Setup step above).
2. Open `config/candidate_profile.yaml` and set:
   - `max_exp_years` — the most years of experience a job can require before it's rejected. Set this to your actual years of experience (± a small buffer if you want to reach slightly senior roles too).
   - `min_salary_lpa` — the minimum stated salary (in lakhs/year) for an India-based role to pass. Has no effect on remote USD/EUR roles, which are never salary-floored.
   - `primary_stack` / `secondary_stack` — informational only; the real keyword matching lives in `FRONTEND_SIGNALS` / `BACKEND_SIGNALS` / `FULLSTACK_SIGNALS` / `WRONG_STACK` near the top of `orchestrator/python_filter.py` — edit those constants directly if you're targeting a different stack than React/Node/MERN.
   - `location` — informational only.
3. Save the file. `orchestrator/python_filter.py` reads it at import time, so every run of the filter/verify/report pipeline picks up your values automatically — no code changes needed for the two numeric thresholds.

If you want to change *which titles count as too senior* (currently: Senior/Staff/Principal/Lead/SDE-II+, rejected regardless of what the JD body says), edit `SENIORITY_MISMATCH_PATTERNS` in `orchestrator/python_filter.py` directly — that's a title-pattern heuristic, not a per-candidate config value, since it's about role framing rather than years of experience.

## Running a job search

**Step 1 — scrape.** Pulls from ATS APIs and startup/remote boards for the last N days:

```bash
python3 scrape.py startup remote --days 3
```

This writes `output/raw/scraped_<date>.json`. Run `python3 scrape.py --all` to include every source category (`startup remote india linkedin`).

**Step 1b (optional but recommended) — Google Search sweep.** The direct scrapers only cover companies in `config/ats_companies.yaml`. To catch everything else, run a targeted Google Search (via the Apify `google-search-scraper` actor, from inside a Claude Code session or any Apify-client script) for queries like `site:jobs.lever.co india react developer`, save the actor's dataset output to a JSON file, then:

```bash
python3 scripts/process_google_search_urls.py path/to/apify_search_results.json
```

This fetches full job details from each matched ATS's public API (Lever/Ashby/Greenhouse/SmartRecruiters/Workable) and appends new jobs to the same raw file. Set `MAX_DAYS_OLD=N` to control the recency window (default 3), and `RAW_JSON_OVERRIDE=/path/to/file.json` to target a specific raw file instead of today's default.

**Step 2 — filter:**

```bash
python3 orchestrator/python_filter.py --input output/raw/scraped_<date>.json --output /tmp/filtered.json
```

**Step 3 — verify links:**

```bash
python3 orchestrator/verify_urls.py --input /tmp/filtered.json --output /tmp/verified.json
```

**Step 4 — generate the report:**

```bash
python3 reports/generate.py --input /tmp/verified.json --open
```

Opens `output/active/report_<timestamp>.html` (your shortlist) and `output/rejected/rejected_<timestamp>.html` (everything cut, with reasons) in your browser.

### Running it inside Claude Code

If you're using Claude Code, `.claude/commands/run-search.md` wires steps 1–4 together as a single `/run-search` slash command, and can additionally spawn the `.claude/agents/*.md` sub-agents for JD-level judgment calls (contact-finding, deeper location/seniority verification) that the regex filter can't make on its own.

## Tuning the filters

- **Experience cap / salary floor** — edit `config/candidate_profile.yaml` (`max_exp_years`, `min_salary_lpa`). Both are read at import time by `orchestrator/python_filter.py`; the experience-cap regexes are generated dynamically from `max_exp_years`, so raising or lowering it doesn't require touching any code.
- **Blocked IT-services companies / staffing keywords** — `IT_SERVICES_BLOCKLIST`, `IT_SERVICES_ACRONYMS`, `STAFFING_KEYWORDS`, and `IT_SERVICES_JD_PATTERNS` near the top of `orchestrator/python_filter.py`.
- **Stack matching** — `FRONTEND_SIGNALS`, `BACKEND_SIGNALS`, `FULLSTACK_SIGNALS`, `WRONG_STACK`, `WRONG_STACK_REGEX` in the same file.
- **Seniority filter** — `SENIORITY_MISMATCH_PATTERNS` (currently rejects Senior/Staff/Principal/Lead/SDE-II+ titles regardless of what the JD body states).
- **India-accessibility rules** — `INDIA_CITY_KEYWORDS`, `LOCATION_NOT_OK_PATTERNS`, `TITLE_RESTRICT_PATTERNS`.
- **ATS company list** — add companies to `config/ats_companies.yaml` under the relevant ATS key to have the direct scrapers query them.

## Notes on data integrity

- Every apply URL in the active report is a direct ATS or company careers link, HTTP-verified as live and job-specific — never an aggregator (WeWorkRemotely, RemoteOK, join.com, cryptojobslist, etc.).
- The pipeline never fabricates a job posting, apply URL, or experience requirement — everything traces back to `output/raw/*.json`, which is the literal scraped data.
- `output/raw/`, `output/active/`, and `output/rejected/` are gitignored — they're your personal run artifacts, not something to publish.
