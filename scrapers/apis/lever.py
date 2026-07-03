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

DEV_TITLE_SIGNALS = {
    "developer", "engineer", "full stack", "frontend", "front-end", "front end",
    "backend", "back-end", "back end", "fullstack", "sde", "software", "react",
    "node", "javascript", "mern", "vue", "ui dev", "web developer", "ui engineer",
}
JS_KEYWORDS = {
    "react", "reactjs", "redux", "javascript", "node.js", "nodejs", "mern",
    "next.js", "nextjs", "express", "nestjs", "vue", "frontend", "fullstack",
    "full stack", "full-stack",
}

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "../../config/ats_companies.yaml")


def _strip_html(text: str) -> str:
    """Unescape HTML entities then strip tags, returning plain text."""
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


class LeverScraper(BaseScraper):
    name = "lever"
    source_category = "startup"
    rate_limit_rps = 3.0

    async def scrape(self, days: int = 3) -> List[Job]:
        with open(CONFIG_PATH) as f:
            config = yaml.safe_load(f)
        companies = config.get("lever", [])

        tasks = [self._scrape_company(c, days) for c in companies]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        jobs: List[Job] = []
        for r in results:
            if isinstance(r, list):
                jobs.extend(r)
        return jobs

    async def _scrape_company(self, company_slug: str, days: int = 3) -> List[Job]:
        url = f"https://api.lever.co/v0/postings/{company_slug}?mode=json"
        try:
            resp = await self.get(url)
            if resp.status_code != 200:
                return []
            data = resp.json()
        except Exception:
            return []

        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        jobs = []
        for item in data:
            created_ms = item.get("createdAt")
            posted_date = None
            if created_ms:
                try:
                    posted_dt = datetime.fromtimestamp(created_ms / 1000, tz=timezone.utc)
                    posted_date = posted_dt.date()
                    if posted_dt < cutoff:
                        continue  # older than the requested window — skip
                except Exception:
                    pass

            title = (item.get("text") or "").strip()
            title_lower = title.lower()

            if not any(sig in title_lower for sig in DEV_TITLE_SIGNALS):
                continue

            # Lever JDs: description, lists[*].content, additional — all HTML-encoded
            description = _strip_html(item.get("description") or "")
            lists_text = " ".join(
                _strip_html(lst.get("content") or "")
                for lst in (item.get("lists") or [])
            )
            additional = _strip_html(item.get("additional") or "")
            jd_text = f"{description}\n{lists_text}\n{additional}".strip()

            combined = f"{title_lower} {jd_text.lower()}"

            # Title-first: if title has JS keyword, include even if JD text is thin
            title_has_js = any(kw in title_lower for kw in JS_KEYWORDS)
            jd_has_js = any(kw in jd_text.lower() for kw in JS_KEYWORDS)
            if not title_has_js and not jd_has_js:
                continue

            apply_url = item.get("hostedUrl") or item.get("applyUrl")
            if not apply_url:
                continue

            cats = item.get("categories") or {}
            location = cats.get("location", "") or ""
            if isinstance(location, list):
                location = location[0] if location else ""

            try:
                job = Job(
                    title=title,
                    company=company_slug.replace("-", " ").title(),
                    apply_url=apply_url,
                    location=location,
                    jd_text=jd_text[:3000],
                    source=self.name,
                    source_category=self.source_category,
                    posted_at=posted_date,
                )
                jobs.append(job)
            except Exception:
                continue

        return jobs
