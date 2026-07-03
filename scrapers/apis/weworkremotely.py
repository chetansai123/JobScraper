from __future__ import annotations
import html as _html
import re
from typing import List
import xml.etree.ElementTree as ET
from selectolax.parser import HTMLParser
from scrapers.base import BaseScraper
from models.job import Job

DEV_TITLE_SIGNALS = {
    "developer", "engineer", "full stack", "frontend", "front-end", "front end",
    "backend", "back-end", "back end", "fullstack", "sde", "software", "react",
    "node", "javascript", "mern", "next.js", "nextjs", "express", "ui dev",
    "web developer", "ui engineer",
}
JS_KEYWORDS = {
    "react", "reactjs", "redux", "javascript", "node.js", "nodejs", "mern", "next.js",
    "nextjs", "express", "nestjs", "vue", "frontend", "fullstack", "full stack", "full-stack",
}
PROG_CATEGORIES = {"front-end programming", "back-end programming", "full-stack programming"}

AGGREGATOR_DOMAINS = {"weworkremotely.com", "remoteok.com", "remotive.io"}

# Regions that mean the job is NOT open to India
EXCLUDE_REGIONS = {
    "usa only", "us only", "united states", "canada only", "uk only",
    "europe only", "eu only", "latin america", "latam",
}


def _clean(text: str) -> str:
    if not text:
        return ""
    text = _html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = _html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _is_india_open(region: str) -> bool:
    """Return True if the region allows India-based workers."""
    r = region.lower().strip()
    if not r or r in ("remote", "worldwide", "anywhere", "global", "anywhere in the world"):
        return True
    if "india" in r or "asia" in r or "apac" in r:
        return True
    if any(excl in r for excl in EXCLUDE_REGIONS):
        return False
    # Single western country = probably not open to India
    if re.search(r"\b(usa|us|united states|canada|uk|germany|france|europe|eu|latam|latin america)\b", r):
        return False
    return True  # benefit of the doubt


class WeWorkRemotelyScraper(BaseScraper):
    name = "weworkremotely"
    source_category = "remote"

    async def scrape(self, days: int = 3) -> List[Job]:
        resp = await self.get(
            "https://weworkremotely.com/remote-jobs.rss",
            headers={"Accept": "application/rss+xml, application/xml, text/xml"},
        )
        if resp.status_code != 200:
            return []

        try:
            root = ET.fromstring(resp.text)
        except ET.ParseError:
            return []

        channel = root.find("channel")
        if channel is None:
            return []

        jobs: List[Job] = []
        for item in channel.findall("item"):
            cat_el = item.find("category")
            if cat_el is None:
                continue
            cat = (cat_el.text or "").lower()
            if not any(prog in cat for prog in PROG_CATEGORIES):
                continue

            # Title format: "Company: Job Title"
            raw_title = item.find("title").text or ""
            if ": " in raw_title:
                company, title = raw_title.split(": ", 1)
            else:
                company, title = "", raw_title

            title_lower = title.lower()
            if not any(sig in title_lower for sig in DEV_TITLE_SIGNALS):
                continue

            # Extract clean JD text
            desc_el = item.find("description")
            jd_text = ""
            if desc_el is not None and desc_el.text:
                try:
                    tree = HTMLParser(desc_el.text)
                    jd_text = tree.text(strip=True)[:3000]
                except Exception:
                    jd_text = _clean(desc_el.text)[:3000]

            # Title is primary signal — if title matches, include even if JD short
            combined = f"{title_lower} {jd_text.lower()}"
            if not any(kw in combined for kw in JS_KEYWORDS):
                # Title matched but no JS in JD — still include if title is strong
                strong_title = any(kw in title_lower for kw in JS_KEYWORDS)
                if not strong_title:
                    continue

            # Get the WWR job page URL
            link_el = item.find("link") or item.find("guid")
            if link_el is None or not link_el.text:
                continue
            wwr_url = link_el.text.strip()

            # Chase the employer apply URL from the WWR job page
            apply_url = await self._chase_employer_url(wwr_url)
            if not apply_url:
                # Can't resolve employer URL — skip per CLAUDE.md rules
                continue

            region_el = item.find("region")
            region = (region_el.text or "Worldwide") if region_el is not None else "Worldwide"

            # Exclude jobs not open to India
            if not _is_india_open(region):
                continue

            try:
                job = Job(
                    title=title.strip(),
                    company=company.strip(),
                    apply_url=apply_url,
                    location=region if region else "Remote (Worldwide)",
                    jd_text=jd_text,
                    source=self.name,
                    source_category=self.source_category,
                )
                jobs.append(job)
            except Exception:
                continue

        return jobs

    async def _chase_employer_url(self, wwr_url: str) -> str | None:
        """Fetch WWR job page and find the direct employer apply link."""
        if not wwr_url:
            return None
        try:
            resp = await self.get(
                wwr_url,
                headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"},
            )
            if resp.status_code != 200:
                return None
            tree = HTMLParser(resp.text)

            NON_JOB_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".doc", ".docx"}
            NON_JOB_PATHS = {"/downloadables/", "/blog/", "/press/", "/about/", "/pricing/", "/twitter.com", "/linkedin.com/company"}

            def _is_valid_job_url(href: str) -> bool:
                if not href or not href.startswith("http"):
                    return False
                if any(d in href for d in AGGREGATOR_DOMAINS):
                    return False
                lower = href.lower()
                if any(lower.endswith(ext) for ext in NON_JOB_EXTENSIONS):
                    return False
                if any(path in lower for path in NON_JOB_PATHS):
                    return False
                return True

            # Pass 1: known ATS domains — must have job-path indicator
            ATS_DOMAINS_PATTERNS = [
                ("boards.greenhouse.io", ""), ("jobs.greenhouse.io", ""), ("greenhouse.io", "/jobs"),
                ("jobs.lever.co", ""), ("lever.co", ""), ("ashbyhq.com", "/jobs"),
                ("apply.workable.com", ""), ("jobs.workable.com", ""),
                ("jobs.smartrecruiters.com", ""), ("smartrecruiters.com", ""),
            ]
            for a in tree.css("a[href]"):
                href = a.attributes.get("href", "") or ""
                if not _is_valid_job_url(href):
                    continue
                lower_href = href.lower()
                for domain, path_hint in ATS_DOMAINS_PATTERNS:
                    if domain in lower_href:
                        if not path_hint or path_hint in lower_href:
                            return href

            # Pass 2: links with "apply" in button text (WWR "Apply for this Job" button)
            for a in tree.css("a[href]"):
                href = a.attributes.get("href", "") or ""
                text = (a.text() or "").lower().strip()
                if not _is_valid_job_url(href):
                    continue
                if "apply" in text and len(text) < 50:
                    return href

            # Pass 3: any external careers/jobs URL
            for a in tree.css("a[href]"):
                href = a.attributes.get("href", "") or ""
                if not _is_valid_job_url(href):
                    continue
                lower = href.lower()
                if any(path in lower for path in ["/careers/", "/career/", "/jobs/", "/apply"]):
                    return href

        except Exception:
            pass
        return None
