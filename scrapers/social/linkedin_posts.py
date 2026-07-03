from __future__ import annotations
import os
import re
from typing import List
from scrapers.base import BaseScraper
from models.job import Job

URL_RE = re.compile(r'https?://[^\s\)\]\>\"]+')

SEARCH_QUERIES = [
    "we're hiring React developer India",
    "hiring MERN stack developer",
    "hiring Node.js developer India",
    "looking for frontend developer React",
    "hiring JavaScript developer India",
    "React developer position open",
    "fullstack developer MERN hiring",
]


class LinkedInPostsScraper(BaseScraper):
    name = "linkedin_posts"
    source_category = "linkedin_posts"

    async def scrape(self, days: int = 3) -> List[Job]:
        apify_token = os.getenv("APIFY_TOKEN", "")
        if not apify_token:
            from utils.logger import warn
            warn("APIFY_TOKEN not set — skipping LinkedIn Posts")
            return []

        from apify_client import ApifyClient
        client = ApifyClient(apify_token)

        jobs: List[Job] = []

        for query in SEARCH_QUERIES:
            try:
                run_input = {
                    "searchTerms": [query],
                    "resultsLimit": 25,
                    "dateRange": f"past-{days}-days",
                    "proxy": {"useApifyProxy": True},
                }

                run = client.actor("curious_coder/linkedin-post-search-scraper").call(
                    run_input=run_input,
                    timeout_secs=120,
                )

                dataset_id = run.get("defaultDatasetId")
                if not dataset_id:
                    continue

                items = client.dataset(dataset_id).iterate_items()
                for item in items:
                    text = (item.get("text") or item.get("content") or "").strip()
                    if not text:
                        continue

                    # Extract apply URL from post text and comments
                    all_text = text
                    comments = item.get("comments") or []
                    for c in comments:
                        all_text += " " + (c.get("text") or "")

                    urls = URL_RE.findall(all_text)
                    apply_url = next(
                        (u for u in urls if any(kw in u for kw in ["apply", "careers", "jobs", "greenhouse", "lever"])),
                        urls[0] if urls else None,
                    )

                    if not apply_url:
                        post_url = item.get("url") or item.get("postUrl")
                        if not post_url:
                            continue
                        apply_url = post_url

                    author = item.get("authorName") or item.get("author", {}).get("name") or "LinkedIn Post"
                    first_line = text.split("\n")[0][:100]

                    try:
                        job = Job(
                            title=first_line or "Hiring Post",
                            company=author,
                            apply_url=apply_url,
                            location="India / Remote",
                            jd_text=text[:3000],
                            source=self.name,
                            source_category=self.source_category,
                        )
                        jobs.append(job)
                    except Exception:
                        continue

            except Exception as e:
                from utils.logger import warn
                warn(f"LinkedIn Posts actor failed for query '{query}': {e}")
                continue

        return jobs
