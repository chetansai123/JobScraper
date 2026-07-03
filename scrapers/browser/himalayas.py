from __future__ import annotations
import asyncio
import html
import re
from typing import List
from scrapers.base import BaseScraper
from models.job import Job

DEV_TITLE_SIGNALS = {
    "developer", "engineer", "full stack", "frontend", "front-end", "front end",
    "backend", "back-end", "back end", "fullstack", "sde", "software", "react",
    "node", "javascript", "mern", "next.js", "vue", "ui dev", "web developer",
}
JS_KEYWORDS = {
    "react", "reactjs", "redux", "javascript", "node.js", "nodejs", "mern",
    "next.js", "nextjs", "express", "nestjs", "vue", "frontend", "fullstack",
    "full stack", "full-stack",
}
AGGREGATOR_DOMAINS = {"himalayas.app", "remoteok.com", "weworkremotely.com", "remotive.io"}

SEARCH_QUERIES = ["react", "node", "javascript", "fullstack", "mern"]

EXCLUDE_REGIONS = {
    "usa only", "us only", "united states only", "canada only", "uk only",
    "europe only", "eu only", "latam only", "latin america",
}


def _strip_html(text: str) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _is_india_open(location: str) -> bool:
    loc = location.lower().strip()
    if not loc or loc in ("remote", "worldwide", "anywhere", "global"):
        return True
    if "india" in loc or "asia" in loc or "apac" in loc:
        return True
    if any(excl in loc for excl in EXCLUDE_REGIONS):
        return False
    if re.search(r"\b(usa|us|united states|canada|uk|germany|france|europe|eu|latam|latin america|australia)\b", loc):
        return False
    return True


class HimalayasScraper(BaseScraper):
    name = "himalayas"
    source_category = "remote"
    rate_limit_rps = 1.0

    async def scrape(self, days: int = 3) -> List[Job]:
        tasks = [self._scrape_query(q) for q in SEARCH_QUERIES]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        seen_ids: set = set()
        jobs: List[Job] = []
        for r in results:
            if isinstance(r, list):
                for job in r:
                    if job.id not in seen_ids:
                        seen_ids.add(job.id)
                        jobs.append(job)
        return jobs

    async def _scrape_query(self, query: str) -> List[Job]:
        # Himalayas public jobs API — returns JSON
        url = f"https://himalayas.app/jobs/api?q={query}&limit=50"
        try:
            await asyncio.sleep(1)
            resp = await self.get(url, headers={"Accept": "application/json"})
            if resp.status_code != 200:
                return []
            data = resp.json()
        except Exception:
            return await self._scrape_query_rss(query)

        jobs_data = data if isinstance(data, list) else data.get("jobs", [])
        jobs: List[Job] = []

        for item in jobs_data:
            title = (item.get("title") or "").strip()
            title_lower = title.lower()

            if not any(sig in title_lower for sig in DEV_TITLE_SIGNALS):
                continue

            jd_raw = item.get("description") or item.get("content") or ""
            jd_text = _strip_html(jd_raw)
            combined = f"{title_lower} {jd_text.lower()}"

            title_has_js = any(kw in title_lower for kw in JS_KEYWORDS)
            jd_has_js = any(kw in combined for kw in JS_KEYWORDS)
            if not title_has_js and not jd_has_js:
                continue

            # Get direct employer apply URL — prefer non-aggregator
            apply_url = (
                item.get("applyUrl")
                or item.get("apply_url")
                or item.get("url")
                or ""
            )
            if not apply_url:
                continue
            # Skip if we only have aggregator URLs
            if any(d in apply_url for d in AGGREGATOR_DOMAINS):
                # Try to get from applicationUrl field
                apply_url = item.get("applicationUrl") or item.get("application_url") or ""
                if not apply_url or any(d in apply_url for d in AGGREGATOR_DOMAINS):
                    continue

            location = (
                item.get("locationRestrictions")
                or item.get("location")
                or item.get("regions")
                or "Worldwide"
            )
            if isinstance(location, list):
                location = ", ".join(location)

            if not _is_india_open(str(location)):
                continue

            company = (
                item.get("companyName")
                or item.get("company")
                or item.get("company_name")
                or ""
            )
            salary = item.get("salary") or item.get("salaryRange") or None

            try:
                job = Job(
                    title=title,
                    company=company,
                    apply_url=apply_url,
                    location=str(location),
                    salary_range=str(salary) if salary else None,
                    jd_text=jd_text[:3000],
                    source=self.name,
                    source_category=self.source_category,
                )
                jobs.append(job)
            except Exception:
                continue

        return jobs

    async def _scrape_query_rss(self, query: str) -> List[Job]:
        """Fallback: Himalayas RSS feed if JSON API fails."""
        import xml.etree.ElementTree as ET
        url = f"https://himalayas.app/jobs/rss?q={query}"
        try:
            resp = await self.get(url)
            if resp.status_code != 200:
                return []
            root = ET.fromstring(resp.text)
            channel = root.find("channel")
            if channel is None:
                return []

            jobs: List[Job] = []
            for item in channel.findall("item"):
                title_el = item.find("title")
                link_el = item.find("link")
                desc_el = item.find("description")
                if title_el is None or link_el is None:
                    continue

                title = (title_el.text or "").strip()
                title_lower = title.lower()
                if not any(sig in title_lower for sig in DEV_TITLE_SIGNALS):
                    continue

                apply_url = (link_el.text or "").strip()
                if not apply_url or any(d in apply_url for d in AGGREGATOR_DOMAINS):
                    continue

                jd_text = _strip_html(desc_el.text or "") if desc_el is not None else ""
                combined = f"{title_lower} {jd_text.lower()}"
                if not any(kw in combined for kw in JS_KEYWORDS) and not any(kw in title_lower for kw in JS_KEYWORDS):
                    continue

                try:
                    job = Job(
                        title=title,
                        company="",
                        apply_url=apply_url,
                        location="Remote (Worldwide)",
                        jd_text=jd_text[:3000],
                        source=self.name,
                        source_category=self.source_category,
                    )
                    jobs.append(job)
                except Exception:
                    continue

            return jobs
        except Exception:
            return []
