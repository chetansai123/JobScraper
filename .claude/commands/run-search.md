---
description: Run the full job search pipeline. Scrapes job boards, filters with role agents, verifies links, finds contacts, generates HTML reports.
---

Run the complete JobScraper pipeline.

## Usage
/run-search [sources] [--days N]

Examples:
- /run-search startup remote
- /run-search india linkedin --days 5
- /run-search startup remote india linkedin --days 3

## Steps

1. Run the Python scraper:
```
python scrape.py startup remote india linkedin --days 3
```
Wait for it to complete. It outputs to output/raw/scraped_YYYY-MM-DD.json

2. Read the raw JSON file from output/raw/

3. Spawn three role agents in parallel using the Agent tool:
   - Agent with .claude/agents/frontend_scraper.md as system prompt → returns frontend jobs
   - Agent with .claude/agents/fullstack_scraper.md as system prompt → returns fullstack jobs
   - Agent with .claude/agents/backend_scraper.md as system prompt → returns backend jobs

4. Merge all three arrays into combined_jobs

5. Spawn FilterVerify agent (.claude/agents/filter_verify.md):
   Input: combined_jobs
   Output: { "active": [...], "rejected": [...] }

6. Spawn ContactAgent (.claude/agents/contact_finder.md) — NON-BLOCKING:
   Input: active jobs array
   Output: active jobs enriched with contacts
   If this agent fails or times out, continue with empty contacts

7. Write processed results to output/raw/processed_YYYY-MM-DD.json

8. Generate HTML reports:
```
python reports/generate.py --input output/raw/processed_YYYY-MM-DD.json
```

9. Reports auto-open in browser. Show the user:
   - Active report path
   - Rejected report path
   - Total active jobs count
   - Total rejected jobs count
   - Source contribution summary
