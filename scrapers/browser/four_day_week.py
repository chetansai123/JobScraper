from __future__ import annotations
from typing import List
from selectolax.parser import HTMLParser
from scrapers.base import BaseScraper
from models.job import Job

JS_KEYWORDS = ["react", "javascript", "node", "mern", "frontend", "fullstack", "full stack", "full-stack", "vue", "express"]
BASE = "https://4dayweek.io"


class FourDayWeekScraper(BaseScraper):
    name = "four_day_week"
    source_category = "remote"

    async def scrape(self, days: int = 3) -> List[Job]:
        resp = await self.get(f"{BASE}/jobs/engineering")
        tree = HTMLParser(resp.text)
        jobs: List[Job] = []

        for card in tree.css("[class*='job'], article, li[class*='listing']"):
            title_el = card.css_first("h2, h3, [class*='title']")
            company_el = card.css_first("[class*='company']")
            link_el = card.css_first("a")
            if not title_el or not link_el:
                continue

            title = title_el.text(strip=True)
            if not any(kw in title.lower() for kw in JS_KEYWORDS):
                continue

            href = link_el.attributes.get("href", "")
            apply_url = href if href.startswith("http") else f"{BASE}{href}"

            try:
                job = Job(
                    title=title,
                    company=company_el.text(strip=True) if company_el else "",
                    apply_url=apply_url,
                    location="Remote",
                    source=self.name,
                    source_category=self.source_category,
                )
                jobs.append(job)
            except Exception:
                continue

        return jobs
