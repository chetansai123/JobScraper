from __future__ import annotations
import html
import re
from typing import List
from selectolax.parser import HTMLParser
from scrapers.base import BaseScraper
from models.job import Job

DEV_TITLE_SIGNALS = {
    "developer", "engineer", "full stack", "frontend", "front-end", "front end",
    "backend", "back-end", "back end", "fullstack", "sde", "software", "react",
    "node", "javascript", "mern", "vue", "ui dev", "web developer",
}
JS_KEYWORDS = [
    "react", "reactjs", "redux", "javascript", "node.js", "nodejs", "mern",
    "next.js", "nextjs", "express", "nestjs", "vue", "frontend", "fullstack",
    "full stack", "full-stack",
]

# Regions where India is NOT allowed
EXCLUDE_REGIONS = {"usa only", "us only", "united states", "canada only", "uk only", "europe only", "eu only", "latam"}
AGGREGATOR_DOMAINS = {"remotive.com", "remoteok.com", "weworkremotely.com", "arc.dev", "himalayas.app"}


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


def _extract_apply_url_from_html(description_html: str) -> str | None:
    """Parse Remotive description HTML to find the employer's direct apply URL."""
    if not description_html:
        return None
    try:
        tree = HTMLParser(description_html)
        # Look for ATS links first (most reliable)
        for a in tree.css("a[href]"):
            href = a.attributes.get("href", "") or ""
            if not href.startswith("http"):
                continue
            # Direct ATS URL — return immediately
            if any(ats in href for ats in ["greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "smartrecruiters.com", "apply.workable", "jobs.lever", "boards.greenhouse"]):
                return href
        # Fallback: any external link with "apply" in text or href
        for a in tree.css("a[href]"):
            href = a.attributes.get("href", "") or ""
            link_text = (a.text() or "").lower()
            if not href.startswith("http") or any(d in href for d in AGGREGATOR_DOMAINS):
                continue
            if "apply" in href.lower() or "apply" in link_text or "careers" in href.lower():
                return href
        # Last resort: any external link that isn't aggregator
        for a in tree.css("a[href]"):
            href = a.attributes.get("href", "") or ""
            if href.startswith("http") and not any(d in href for d in AGGREGATOR_DOMAINS):
                return href
    except Exception:
        pass
    return None


class RemotiveScraper(BaseScraper):
    name = "remotive"
    source_category = "remote"
    rate_limit_rps = 1.0

    async def scrape(self, days: int = 3) -> List[Job]:
        resp = await self.get("https://remotive.com/api/remote-jobs?category=software-dev&limit=200")
        if resp.status_code != 200:
            return []
        data = resp.json().get("jobs", [])
        jobs: List[Job] = []

        for item in data:
            title = (item.get("title") or "").strip()
            title_lower = title.lower()

            if not any(sig in title_lower for sig in DEV_TITLE_SIGNALS):
                continue

            # Check location — must be open to India
            location = item.get("candidate_required_location") or "Worldwide"
            if not _is_india_open(location):
                continue

            # Get JD from description HTML
            description_html = item.get("description") or ""
            jd_text = _strip_html(description_html)
            tags = " ".join(item.get("tags") or []).lower()
            combined = f"{title_lower} {jd_text.lower()} {tags}"

            title_has_js = any(kw in title_lower for kw in JS_KEYWORDS)
            jd_has_js = any(kw in combined for kw in JS_KEYWORDS)
            if not title_has_js and not jd_has_js:
                continue

            # The Remotive `url` field is the Remotive page URL (aggregator).
            # Extract the actual employer apply URL from the description HTML.
            apply_url = _extract_apply_url_from_html(description_html)
            if not apply_url:
                # Remotive's `url` is aggregator — skip per CLAUDE.md rules
                continue

            try:
                job = Job(
                    title=title,
                    company=item.get("company_name", ""),
                    apply_url=apply_url,
                    location=location,
                    salary_range=item.get("salary") or None,
                    jd_text=jd_text[:3000],
                    source=self.name,
                    source_category=self.source_category,
                )
                jobs.append(job)
            except Exception:
                continue

        return jobs
