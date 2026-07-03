from __future__ import annotations
import asyncio
import html
import re
from datetime import datetime, timedelta, timezone
from typing import List
import yaml
import os
from scrapers.base import BaseScraper
from models.job import Job


def _strip_html(text: str) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()

DEV_TITLE_SIGNALS = {
    "developer", "engineer", "full stack", "frontend", "front-end",
    "backend", "back-end", "fullstack", "sde", "software", "react",
    "node", "javascript", "mern", "vue", "ui dev",
}
JS_KEYWORDS = {"react", "redux", "javascript", "node.js", "nodejs", "mern", "next.js", "express", "nestjs", "vue", "frontend", "fullstack", "full stack", "full-stack"}

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "../../config/ats_companies.yaml")


class AshbyScraper(BaseScraper):
    name = "ashby"
    source_category = "startup"
    rate_limit_rps = 3.0

    async def scrape(self, days: int = 3) -> List[Job]:
        with open(CONFIG_PATH) as f:
            config = yaml.safe_load(f)
        companies = config.get("ashby", [])

        tasks = [self._scrape_company(c, days) for c in companies]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        jobs: List[Job] = []
        for r in results:
            if isinstance(r, list):
                jobs.extend(r)
        return jobs

    async def _scrape_company(self, company_slug: str, days: int = 3) -> List[Job]:
        url = f"https://api.ashbyhq.com/posting-api/job-board/{company_slug}"
        try:
            resp = await self.get(url)
            if resp.status_code != 200:
                return []
            data = resp.json().get("jobs", [])
        except Exception:
            return []

        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        jobs = []
        for item in data:
            posted_date = None
            published_at = item.get("publishedAt")
            if published_at:
                try:
                    posted_dt = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
                    posted_date = posted_dt.date()
                    if posted_dt < cutoff:
                        continue  # older than the requested window — skip
                except Exception:
                    pass

            title = (item.get("title") or "").lower()
            if not any(sig in title for sig in DEV_TITLE_SIGNALS):
                continue
            raw_desc = item.get("descriptionHtml") or item.get("description") or ""
            clean_desc = _strip_html(raw_desc)
            combined = f"{title} {clean_desc[:2000]}"

            if not any(kw in combined for kw in JS_KEYWORDS):
                continue

            apply_url = item.get("jobUrl")
            if not apply_url:
                continue

            location = item.get("locationName") or item.get("location") or ""

            try:
                job = Job(
                    title=item.get("title", ""),
                    company=company_slug.replace("-", " ").title(),
                    apply_url=apply_url,
                    location=location,
                    jd_text=clean_desc,
                    source=self.name,
                    source_category=self.source_category,
                    posted_at=posted_date,
                )
                jobs.append(job)
            except Exception:
                continue

        return jobs
