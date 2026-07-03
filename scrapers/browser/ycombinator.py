from __future__ import annotations
from typing import List
from utils.browser import new_context
from scrapers.base import BaseScraper
from models.job import Job

DEV_TITLE_SIGNALS = {
    "developer", "engineer", "full stack", "frontend", "front-end",
    "backend", "back-end", "fullstack", "sde", "software", "react",
    "node", "javascript", "mern", "next.js", "vue", "ui dev",
    "founding engineer", "founding full stack", "founding frontend",
}
JS_KEYWORDS = {
    "react", "redux", "javascript", "node.js", "nodejs", "mern", "next.js",
    "express", "nestjs", "vue", "frontend", "fullstack", "full stack", "full-stack",
}
BASE = "https://www.workatastartup.com"
SEARCH_URLS = [
    f"{BASE}/jobs?q=react+developer&exp_min=0&exp_max=3",
    f"{BASE}/jobs?q=node.js+developer&exp_min=0&exp_max=3",
    f"{BASE}/jobs?q=mern+developer&exp_min=0&exp_max=3",
    f"{BASE}/jobs?q=frontend+developer&exp_min=0&exp_max=3",
    f"{BASE}/jobs?q=fullstack+developer&exp_min=0&exp_max=3",
    f"{BASE}/jobs?q=javascript+developer&exp_min=0&exp_max=3",
    f"{BASE}/jobs?q=react+engineer&exp_min=0&exp_max=3",
    f"{BASE}/jobs?q=frontend+engineer&exp_min=0&exp_max=3",
    f"{BASE}/jobs?q=full+stack+engineer&exp_min=0&exp_max=3",
    f"{BASE}/jobs?q=software+engineer+react&exp_min=0&exp_max=3",
]


class YCScraper(BaseScraper):
    name = "ycombinator"
    source_category = "startup"

    async def scrape(self, days: int = 3) -> List[Job]:
        jobs: List[Job] = []
        seen_ids: set = set()
        ctx = await new_context()
        try:
            page = await ctx.new_page()
            for url in SEARCH_URLS:
                try:
                    await page.goto(url, wait_until="networkidle", timeout=30000)
                    await page.wait_for_timeout(2000)

                    # Extract job links from page (format: /jobs/XXXXX)
                    links = await page.query_selector_all('a[href^="/jobs/"]')
                    for link in links:
                        try:
                            href = await link.get_attribute("href")
                            if not href or not href.startswith("/jobs/"):
                                continue
                            job_id = href.split("/")[-1]
                            if not job_id.isdigit() or job_id in seen_ids:
                                continue
                            seen_ids.add(job_id)

                            title = (await link.inner_text()).strip()
                            if not title or len(title) < 3:
                                continue

                            # Filter by dev title signals
                            title_lower = title.lower()
                            if not any(sig in title_lower for sig in DEV_TITLE_SIGNALS):
                                continue

                            apply_url = f"{BASE}{href}"
                            company = "YC Company"

                            job = Job(
                                title=title,
                                company=company or "YC Company",
                                apply_url=apply_url,
                                location="Remote / India",
                                source=self.name,
                                source_category=self.source_category,
                            )
                            jobs.append(job)
                        except Exception:
                            continue
                except Exception:
                    continue
        finally:
            await ctx.close()
        return jobs
