from __future__ import annotations
from typing import List
from utils.browser import new_context
from scrapers.base import BaseScraper
from models.job import Job

SEARCH_URLS = [
    "https://wellfound.com/jobs?role=Frontend+Engineer&jobType=full-time",
    "https://wellfound.com/jobs?role=Full+Stack+Engineer&jobType=full-time",
    "https://wellfound.com/jobs?role=Backend+Engineer&jobType=full-time",
    "https://wellfound.com/jobs?q=React+Developer&jobType=full-time",
    "https://wellfound.com/jobs?q=Node.js+Developer&jobType=full-time",
    "https://wellfound.com/jobs?q=MERN+Stack&jobType=full-time",
]


class WellfoundScraper(BaseScraper):
    name = "wellfound"
    source_category = "startup"

    async def scrape(self, days: int = 3) -> List[Job]:
        jobs: List[Job] = []
        ctx = await new_context()
        try:
            page = await ctx.new_page()
            for url in SEARCH_URLS:
                try:
                    await page.goto(url, wait_until="networkidle", timeout=30000)
                    await page.wait_for_timeout(2000)
                    cards = await page.query_selector_all('[data-test="JobListing"], .job-listing, [class*="JobListingCard"]')
                    for card in cards[:30]:
                        try:
                            title_el = await card.query_selector('[class*="title"], h2, h3')
                            company_el = await card.query_selector('[class*="company"], [class*="startup"]')
                            link_el = await card.query_selector('a[href*="/jobs/"]')
                            if not title_el or not link_el:
                                continue
                            title = await title_el.inner_text()
                            company = await company_el.inner_text() if company_el else ""
                            href = await link_el.get_attribute("href")
                            if not href:
                                continue
                            apply_url = href if href.startswith("http") else f"https://wellfound.com{href}"
                            job = Job(
                                title=title.strip(),
                                company=company.strip(),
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
