from __future__ import annotations
import asyncio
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
JS_KEYWORDS = {
    "react", "reactjs", "redux", "javascript", "node.js", "nodejs", "mern",
    "next.js", "nextjs", "express", "nestjs", "vue", "frontend", "fullstack",
    "full stack", "full-stack",
}

SEARCH_QUERIES = [
    ("react developer", "0-3"),
    ("mern stack developer", "0-3"),
    ("node.js developer", "0-3"),
    ("javascript developer", "0-3"),
    ("full stack developer", "0-3"),
    ("react node.js developer", "0-3"),
    ("frontend developer react", "0-3"),
]


def _strip_html(text: str) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


class HiristScraper(BaseScraper):
    name = "hirist"
    source_category = "startup"
    rate_limit_rps = 1.0

    async def scrape(self, days: int = 3) -> List[Job]:
        tasks = [self._scrape_query(q, exp) for q, exp in SEARCH_QUERIES]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        seen: set = set()
        jobs: List[Job] = []
        for r in results:
            if isinstance(r, list):
                for job in r:
                    if job.id not in seen:
                        seen.add(job.id)
                        jobs.append(job)
        return jobs

    async def _scrape_query(self, query: str, exp: str) -> List[Job]:
        # Hirist search API
        url = f"https://www.hirist.tech/api/v1/jobs/search?q={query.replace(' ', '+')}&exp={exp}&limit=50"
        try:
            await asyncio.sleep(0.5)
            resp = await self.get(url)
            if resp.status_code == 200:
                data = resp.json()
                jobs_data = data.get("jobs") or data.get("data") or data.get("results") or []
                if jobs_data:
                    return self._parse_api_response(jobs_data)
        except Exception:
            pass

        # Fallback: try the search results page HTML
        return await self._scrape_html(query, exp)

    def _parse_api_response(self, jobs_data: list) -> List[Job]:
        jobs: List[Job] = []
        for item in jobs_data:
            title = (item.get("title") or item.get("job_title") or "").strip()
            title_lower = title.lower()

            if not any(sig in title_lower for sig in DEV_TITLE_SIGNALS):
                continue

            # Build JD text from available fields
            jd_raw = (
                item.get("description") or
                item.get("job_description") or
                item.get("skills") or ""
            )
            jd_text = _strip_html(str(jd_raw)) if jd_raw else ""
            combined = f"{title_lower} {jd_text.lower()}"

            title_has_js = any(kw in title_lower for kw in JS_KEYWORDS)
            if not title_has_js and not any(kw in combined for kw in JS_KEYWORDS):
                continue

            # Apply URL
            apply_url = (
                item.get("apply_url") or
                item.get("job_url") or
                item.get("url") or
                item.get("link") or ""
            )
            if not apply_url:
                job_id = item.get("id") or item.get("job_id")
                if job_id:
                    apply_url = f"https://www.hirist.tech/j/{job_id}"
            if not apply_url:
                continue

            company = (item.get("company") or item.get("company_name") or "").strip()
            location = (item.get("location") or item.get("city") or "India").strip()
            salary = item.get("salary") or item.get("salary_range") or None

            try:
                job = Job(
                    title=title,
                    company=company,
                    apply_url=apply_url,
                    location=location or "India",
                    salary_range=str(salary) if salary else None,
                    jd_text=jd_text[:3000],
                    source=self.name,
                    source_category=self.source_category,
                )
                jobs.append(job)
            except Exception:
                continue

        return jobs

    async def _scrape_html(self, query: str, exp: str) -> List[Job]:
        """Fallback HTML scraping for Hirist search results."""
        url = f"https://www.hirist.tech/search?q={query.replace(' ', '+')}&exp={exp}"
        try:
            resp = await self.get(url)
            if resp.status_code != 200:
                return []

            tree = HTMLParser(resp.text)
            jobs: List[Job] = []

            for card in tree.css(".job-card, [class*='job-listing'], [class*='job-item'], .hirist-job"):
                try:
                    title_el = card.css_first("h2, h3, .job-title, [class*='title']")
                    company_el = card.css_first(".company, [class*='company']")
                    link_el = card.css_first("a[href]")

                    if not title_el or not link_el:
                        continue

                    title = (title_el.text() or "").strip()
                    title_lower = title.lower()
                    if not any(sig in title_lower for sig in DEV_TITLE_SIGNALS):
                        continue
                    if not any(kw in title_lower for kw in JS_KEYWORDS):
                        continue

                    href = link_el.attributes.get("href", "")
                    apply_url = href if href.startswith("http") else f"https://www.hirist.tech{href}"

                    company = (company_el.text() or "").strip() if company_el else ""

                    job = Job(
                        title=title,
                        company=company,
                        apply_url=apply_url,
                        location="India",
                        source=self.name,
                        source_category=self.source_category,
                    )
                    jobs.append(job)
                except Exception:
                    continue

            return jobs
        except Exception:
            return []
