---
description: Test a single job board scraper in isolation. Use during development to verify a scraper works before running the full pipeline.
---

Test one source without running the full pipeline.

## Usage
/test-source [source-name] [--limit N]

Examples:
- /test-source remoteok
- /test-source wellfound --limit 5
- /test-source greenhouse --limit 10
- /test-source linkedin

## Steps

1. Run the specific scraper with a limit:
```
python -c "
import asyncio
from dotenv import load_dotenv
load_dotenv()
from scrapers.apis.remoteok import RemoteOKScraper  # change import as needed
async def test():
    s = RemoteOKScraper()
    jobs = await s.run(days=3)
    for j in jobs[:5]:
        print(j.title, '|', j.company, '|', j.apply_url)
    print(f'Total: {len(jobs)} jobs')
asyncio.run(test())
"
```

2. Show a summary:
- Total jobs found
- First 5 job titles and companies
- Count of jobs missing apply_url (these would be rejected)
- Any obvious issues (0 jobs, errors, wrong URLs)

3. If jobs found: run the FrontendAgent on just this data to see how many pass the role filter.

## Common issues to diagnose:
- 0 jobs returned: scraper may be blocked, check for bot detection
- apply_url is the aggregator URL not the employer URL: jd_reader.py needs fixing for this source
- jd_text is empty: JD text extraction failing for this source
- All jobs missing from role filter: keywords not matching, check the JD text content
