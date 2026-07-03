from __future__ import annotations
from typing import List
from utils.browser import new_context
from scrapers.base import BaseScraper
from models.job import Job

SEARCH_URLS = [
    "https://cutshort.io/jobs?keywords=react&experience=0-3",
    "https://cutshort.io/jobs?keywords=mern&experience=0-3",
    "https://cutshort.io/jobs?keywords=nodejs&experience=0-3",
    "https://cutshort.io/jobs?keywords=javascript&experience=0-3",
    "https://cutshort.io/jobs?keywords=fullstack&experience=0-3",
]


class CutshortScraper(BaseScraper):
    name = "cutshort"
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
                    cards = await page.query_selector_all('[class*="job-card"], [class*="JobCard"], .job-item')
                    for card in cards[:20]:
                        try:
                            title_el = await card.query_selector("h2, h3, [class*='title']")
                            company_el = await card.query_selector("[class*='company']")
                            link_el = await card.query_selector("a")
                            if not title_el or not link_el:
                                continue
                            title = await title_el.inner_text()
                            company = await company_el.inner_text() if company_el else ""
                            href = await link_el.get_attribute("href")
                            apply_url = href if href.startswith("http") else f"https://cutshort.io{href}"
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
