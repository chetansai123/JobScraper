from __future__ import annotations
import asyncio
import html
import re
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from scrapers.base import BaseScraper
from models.job import Job

DEV_TITLE_SIGNALS = {
    "developer", "engineer", "full stack", "frontend", "front-end", "front end",
    "backend", "back-end", "back end", "fullstack", "sde", "software", "react",
    "node", "javascript", "mern", "vue", "ui dev", "web developer",
}
JS_KEYWORDS = {
    "react", "reactjs", "redux", "javascript", "node.js", "nodejs", "mern",
    "next.js", "nextjs", "express", "nestjs", "vue", "frontend", "fullstack",
    "full stack", "full-stack",
}

# Queries run with location=India (on-site + hybrid + remote in India)
INDIA_QUERIES = [
    "react developer",
    "node.js developer",
    "mern stack developer",
    "fullstack javascript developer",
    "react frontend engineer",
    "nodejs backend developer",
    "react engineer",
    "javascript developer",
    "frontend developer",
    "software engineer javascript",
]

# Queries run without location filter, but we only keep genuinely remote-worldwide jobs
REMOTE_QUERIES = [
    "react developer",
    "node.js developer",
    "mern developer",
    "fullstack javascript",
]


def _strip_html(text: str) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _is_india_accessible(item: dict) -> bool:
    """Return True if this role is accessible to India-based workers."""
    workplace = (item.get("workplace") or "").lower()
    location = item.get("location") or {}
    country_code = (location.get("countryCode") or "")
    country = (location.get("countryName") or "").lower()

    if workplace in ("onsite", "hybrid"):
        # On-site/hybrid: must be in India
        if country_code and country_code != "IN":
            return False
        if country and country != "india":
            return False
        return True

    if workplace == "remote":
        # Remote: allow if country is India or no country specified (worldwide)
        if not country and not country_code:
            return True  # no geographic restriction
        if country_code == "IN" or country == "india":
            return True
        # Remote but tied to a specific non-India country
        return False

    # Unspecified workplace: allow and let python_filter decide
    return True


class WorkableScraper(BaseScraper):
    name = "workable"
    source_category = "startup"
    rate_limit_rps = 1.0

    async def scrape(self, days: int = 3) -> List[Job]:
        india_tasks = [self._scrape_query(q, location="India", days=days) for q in INDIA_QUERIES]
        remote_tasks = [self._scrape_query(q, location=None, days=days) for q in REMOTE_QUERIES]
        results = await asyncio.gather(*india_tasks, *remote_tasks, return_exceptions=True)

        seen_ids: set = set()
        jobs: List[Job] = []
        for r in results:
            if isinstance(r, list):
                for job in r:
                    if job.id not in seen_ids:
                        seen_ids.add(job.id)
                        jobs.append(job)
        return jobs

    async def _scrape_query(self, query: str, location: Optional[str] = None, days: int = 3) -> List[Job]:
        loc_param = f"&location={location}" if location else ""
        base_url = f"https://jobs.workable.com/api/v1/jobs?query={query.replace(' ', '+')}{loc_param}&limit=20"
        all_items: list[dict] = []
        page_token: str | None = None
        max_pages = 15  # up to 300 jobs per query

        for _ in range(max_pages):
            url = base_url
            if page_token:
                url += f"&nextPageToken={page_token}"
            try:
                await asyncio.sleep(0.5)
                resp = await self.get(url)
                if resp.status_code != 200:
                    break
                data = resp.json()
            except Exception:
                break

            batch = data.get("jobs") or []
            if not batch:
                break
            all_items.extend(batch)

            page_token = data.get("nextPageToken")
            if not page_token:
                break

        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        jobs: List[Job] = []
        for item in all_items:
            posted_date = None
            created = item.get("created")
            if created:
                try:
                    posted_dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
                    posted_date = posted_dt.date()
                    if posted_dt < cutoff:
                        continue  # older than the requested window — skip
                except Exception:
                    pass

            title = (item.get("title") or "").strip()
            title_lower = title.lower()

            if not any(sig in title_lower for sig in DEV_TITLE_SIGNALS):
                continue

            if not _is_india_accessible(item):
                continue

            jd_html = (
                item.get("description") or
                item.get("requirementsSection") or
                item.get("benefitsSection") or ""
            )
            jd_text = _strip_html(jd_html)
            combined = f"{title_lower} {jd_text.lower()}"

            title_has_js = any(kw in title_lower for kw in JS_KEYWORDS)
            if not title_has_js and not any(kw in combined for kw in JS_KEYWORDS):
                continue

            apply_url = item.get("url") or ""
            if not apply_url:
                continue

            location_obj = item.get("location") or {}
            city = location_obj.get("city") or ""
            country = location_obj.get("countryName") or ""
            workplace = item.get("workplace") or ""
            if city and country:
                location_str = f"{city}, {country}"
            elif country:
                location_str = country
            elif workplace == "remote":
                location_str = "Remote (Worldwide)"
            else:
                location_str = "Remote"

            company_obj = item.get("company") or {}
            company = company_obj.get("title") or company_obj.get("name") or ""

            try:
                job = Job(
                    title=title,
                    company=company,
                    apply_url=apply_url,
                    location=location_str,
                    jd_text=jd_text[:3000],
                    source=self.name,
                    source_category=self.source_category,
                    posted_at=posted_date,
                )
                jobs.append(job)
            except Exception:
                continue

        return jobs
