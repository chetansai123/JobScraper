from __future__ import annotations
from typing import List
from utils.browser import new_context
from scrapers.base import BaseScraper
from models.job import Job

SEARCH_URLS = [
    "https://www.foundit.in/srp/results?query=react+developer&experience=0-3",
    "https://www.foundit.in/srp/results?query=mern+stack+developer&experience=0-3",
    "https://www.foundit.in/srp/results?query=node+js+developer&experience=0-3",
    "https://www.foundit.in/srp/results?query=javascript+developer&experience=0-3",
]


class FounditScraper(BaseScraper):
    name = "foundit"
    source_category = "india_high_pay"

    async def scrape(self, days: int = 3) -> List[Job]:
        jobs: List[Job] = []
        ctx = await new_context()
        try:
            page = await ctx.new_page()
            for url in SEARCH_URLS:
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    await page.wait_for_timeout(3000)
                    cards = await page.query_selector_all(".job-tittle, .card-apply-content, [class*='jobCard'], [class*='job-card']")
                    for card in cards[:20]:
                        try:
                            title_el = await card.query_selector("h3, h2, [class*='title']")
                            company_el = await card.query_selector("[class*='company'], [class*='CompanyName']")
                            link_el = await card.query_selector("a")
                            if not title_el or not link_el:
                                continue
                            title = await title_el.inner_text()
                            company = await company_el.inner_text() if company_el else ""
                            href = await link_el.get_attribute("href")
                            apply_url = href if href.startswith("http") else f"https://www.foundit.in{href}"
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
