from __future__ import annotations
from typing import List
from utils.browser import new_context
from scrapers.base import BaseScraper
from models.job import Job

SEARCH_URLS = [
    "https://www.instahyre.com/search-jobs/?q=react+developer&exp=0-3",
    "https://www.instahyre.com/search-jobs/?q=node+js+developer&exp=0-3",
    "https://www.instahyre.com/search-jobs/?q=mern+stack&exp=0-3",
    "https://www.instahyre.com/search-jobs/?q=javascript+developer&exp=0-3",
    "https://www.instahyre.com/search-jobs/?q=full+stack+developer&exp=0-3",
]


class InstahyreScraper(BaseScraper):
    name = "instahyre"
    source_category = "startup"

    async def scrape(self, days: int = 3) -> List[Job]:
        jobs: List[Job] = []
        ctx = await new_context()
        try:
            page = await ctx.new_page()
            for url in SEARCH_URLS:
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    await page.wait_for_timeout(3000)
                    cards = await page.query_selector_all(".job-row, .job-listing, [class*='JobCard']")
                    for card in cards[:20]:
                        try:
                            title_el = await card.query_selector("h2, h3, .job-title, [class*='title']")
                            company_el = await card.query_selector(".company-name, [class*='company']")
                            link_el = await card.query_selector("a[href*='/jobs/']")
                            if not title_el or not link_el:
                                continue
                            title = await title_el.inner_text()
                            company = await company_el.inner_text() if company_el else ""
                            href = await link_el.get_attribute("href")
                            apply_url = href if href.startswith("http") else f"https://www.instahyre.com{href}"
                            job = Job(
                                title=title.strip(),
                                company=company.strip(),
                                apply_url=apply_url,
                                location="India",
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
