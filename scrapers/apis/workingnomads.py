from __future__ import annotations
import asyncio
import html
import re
from typing import List
from selectolax.parser import HTMLParser
from scrapers.base import BaseScraper
from models.job import Job

JS_KEYWORDS = [
    "react", "reactjs", "redux", "javascript", "node", "mern", "next.js",
    "nextjs", "express", "frontend", "fullstack", "full stack", "full-stack", "vue",
]
DEV_TITLE_SIGNALS = {
    "developer", "engineer", "full stack", "frontend", "front-end", "backend",
    "fullstack", "sde", "software", "react", "node", "javascript", "mern", "vue", "web",
}

AGGREGATOR_DOMAINS = {"workingnomads.com", "remoteok.com", "weworkremotely.com", "remotive.io", "arc.dev", "himalayas.app"}
EXCLUDE_REGIONS = {"usa only", "us only", "united states", "canada only", "uk only", "europe only", "latam"}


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
    if re.search(r"\b(usa|us|united states|canada|uk|germany|france|europe|eu|latam|latin america)\b", loc):
        return False
    return True


def _extract_employer_url_from_html(page_html: str) -> str | None:
    """Parse WorkingNomads job page HTML to find direct employer apply URL."""
    try:
        tree = HTMLParser(page_html)
        # ATS links first
        for a in tree.css("a[href]"):
            href = a.attributes.get("href", "") or ""
            if not href.startswith("http"):
                continue
            if any(ats in href for ats in ["greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "smartrecruiters.com", "boards.greenhouse", "jobs.lever", "apply.workable"]):
                return href
        # Apply button / link
        for a in tree.css("a[href]"):
            href = a.attributes.get("href", "") or ""
            text = (a.text() or "").lower()
            if not href.startswith("http") or any(d in href for d in AGGREGATOR_DOMAINS):
                continue
            if "apply" in text or "apply" in href.lower() or "careers" in href.lower():
                return href
    except Exception:
        pass
    return None


class WorkingNomadsScraper(BaseScraper):
    name = "workingnomads"
    source_category = "remote"
    rate_limit_rps = 1.0

    async def scrape(self, days: int = 3) -> List[Job]:
        resp = await self.get("https://www.workingnomads.com/api/exposed_jobs/?category=development")
        if resp.status_code != 200:
            return []
        data = resp.json()
        jobs: List[Job] = []

        # Process in batches to avoid hammering — chase employer URL per job
        tasks = [self._process_item(item) for item in data[:200]]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for r in results:
            if r is not None and not isinstance(r, Exception):
                jobs.append(r)

        return jobs

    async def _process_item(self, item: dict) -> Job | None:
        title = (item.get("title") or "").strip()
        title_lower = title.lower()

        if not any(sig in title_lower for sig in DEV_TITLE_SIGNALS):
            return None

        tags = " ".join(item.get("tags") or []).lower()
        combined = f"{title_lower} {tags}"
        title_has_js = any(kw in title_lower for kw in JS_KEYWORDS)
        tags_has_js = any(kw in tags for kw in JS_KEYWORDS)
        if not title_has_js and not tags_has_js:
            return None

        location = item.get("location") or "Worldwide"
        if not _is_india_open(str(location)):
            return None

        # The `url` field is the Working Nomads page URL (aggregator)
        # We need to fetch that page and extract the employer's direct apply URL
        wn_page_url = item.get("url") or ""
        if not wn_page_url:
            return None

        # If the url field is already a non-aggregator URL, use it directly
        if wn_page_url.startswith("http") and not any(d in wn_page_url for d in AGGREGATOR_DOMAINS):
            apply_url = wn_page_url
        else:
            # Chase employer URL from Working Nomads page
            apply_url = await self._chase_employer_url(wn_page_url)
            if not apply_url:
                return None

        company = item.get("company") or ""

        try:
            return Job(
                title=title,
                company=company,
                apply_url=apply_url,
                location=str(location),
                jd_text=f"Tags: {tags}",
                source=self.name,
                source_category=self.source_category,
            )
        except Exception:
            return None

    async def _chase_employer_url(self, page_url: str) -> str | None:
        """Fetch Working Nomads job page and extract the employer apply URL."""
        try:
            await asyncio.sleep(0.5)
            resp = await self.get(page_url, headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
            })
            if resp.status_code != 200:
                return None
            return _extract_employer_url_from_html(resp.text)
        except Exception:
            return None
