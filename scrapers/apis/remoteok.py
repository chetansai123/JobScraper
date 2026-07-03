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
    "node", "javascript", "mern", "next.js", "nextjs", "express", "nestjs", "vue",
    "ui dev", "ui engineer", "web developer",
}

# Stack must be in title OR description — checked against cleaned plain text
JS_STACK = {
    "react", "reactjs", "react.js", "redux", "next.js", "nextjs", "javascript",
    "node.js", "nodejs", "node", "mern", "express", "nestjs", "vue",
    "frontend", "fullstack", "full stack", "full-stack",
}

TAG_ENDPOINTS = [
    "https://remoteok.com/api?tags=react",
    "https://remoteok.com/api?tags=javascript",
    "https://remoteok.com/api?tags=node-js",
    "https://remoteok.com/api?tags=full-stack",
    "https://remoteok.com/api?tags=frontend",
    "https://remoteok.com/api?tags=next-js",
    "https://remoteok.com/api?tags=typescript",
]

AGGREGATOR_DOMAINS = {"remoteok.com", "weworkremotely.com", "remotive.io", "arc.dev", "himalayas.app"}


def _clean(text: str) -> str:
    """Unescape HTML entities then strip tags → plain text."""
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _is_aggregator_url(url: str) -> bool:
    return any(d in url for d in AGGREGATOR_DOMAINS)


class RemoteOKScraper(BaseScraper):
    name = "remoteok"
    source_category = "remote"
    rate_limit_rps = 0.5

    async def run(self, days: int = 3) -> List[Job]:
        """Override with longer timeout — RemoteOK chases URLs per job."""
        from utils.logger import warn, source as log_source
        try:
            jobs = await asyncio.wait_for(self.scrape(days=days), timeout=180.0)
            log_source(self.name, len(jobs))
            if len(jobs) < 5:
                warn(f"{self.name}: only {len(jobs)} jobs — source may be underperforming")
            return jobs
        except asyncio.TimeoutError:
            warn(f"{self.name}: timed out after 180s — skipping")
            return []
        except Exception as e:
            warn(f"{self.name}: failed — {e}")
            return []

    async def scrape(self, days: int = 3) -> List[Job]:
        # Fetch all 7 tag endpoints in parallel
        tasks = [self._fetch_endpoint(ep) for ep in TAG_ENDPOINTS]
        raw_batches = await asyncio.gather(*tasks, return_exceptions=True)

        seen_ids: set = set()
        candidates = []
        for batch in raw_batches:
            if not isinstance(batch, list):
                continue
            for item in batch:
                if not isinstance(item, dict) or "position" not in item:
                    continue
                job_id = str(item.get("id") or item.get("slug") or "")
                if job_id and job_id in seen_ids:
                    continue
                if job_id:
                    seen_ids.add(job_id)

                title_raw = item.get("position", "")
                title_lower = title_raw.lower()
                if not any(sig in title_lower for sig in DEV_TITLE_SIGNALS):
                    continue

                # Quick stack pre-filter using title + tags before URL chasing
                tags = " ".join(item.get("tags") or [])
                combined_quick = f"{title_lower} {tags.lower()}"
                if not any(kw in combined_quick for kw in JS_STACK):
                    continue

                candidates.append(item)

        # Chase employer URLs in parallel with bounded concurrency
        url_sem = asyncio.Semaphore(10)

        async def _resolve(item: dict) -> dict | None:
            apply_url = item.get("apply") or ""
            page_url = item.get("url") or ""
            if not apply_url or _is_aggregator_url(apply_url):
                async with url_sem:
                    apply_url = await self._chase_employer_url(page_url) or ""
            if not apply_url or _is_aggregator_url(apply_url):
                return None
            item["_resolved_url"] = apply_url
            return item

        resolved = await asyncio.gather(*[_resolve(c) for c in candidates])

        jobs: List[Job] = []
        for item in resolved:
            if item is None:
                continue
            title_raw = item.get("position", "")
            apply_url = item["_resolved_url"]
            raw_desc = item.get("description") or ""
            tags = " ".join(item.get("tags") or [])
            jd_clean = _clean(raw_desc)

            combined = f"{title_raw.lower()} {jd_clean.lower()} {tags.lower()}"
            if not any(kw in combined for kw in JS_STACK):
                continue

            salary_min = item.get("salary_min") or ""
            salary_max = item.get("salary_max") or ""
            salary = f"${salary_min}–${salary_max}" if salary_min and salary_max else None

            try:
                job = Job(
                    title=title_raw,
                    company=item.get("company", ""),
                    apply_url=apply_url,
                    location="Remote (Worldwide)",
                    salary_range=salary,
                    jd_text=f"Tags: {tags}\n\n{jd_clean}"[:3000],
                    source=self.name,
                    source_category=self.source_category,
                )
                jobs.append(job)
            except Exception:
                continue

        return jobs

    async def _fetch_endpoint(self, endpoint: str) -> list:
        """Fetch one tag endpoint — no sleep (parallel callers handle rate limiting)."""
        try:
            await asyncio.sleep(0.5)  # minimal courtesy delay
            resp = await self.get(endpoint, headers={"Accept": "application/json"})
            if resp.status_code == 200:
                return resp.json()
        except Exception:
            pass
        return []

    async def _chase_employer_url(self, page_url: str) -> str | None:
        """Fetch RemoteOK job page and extract the employer apply URL."""
        if not page_url:
            return None
        try:
            from selectolax.parser import HTMLParser
            resp = await self.get(
                page_url,
                headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"},
            )
            if resp.status_code != 200:
                return None
            tree = HTMLParser(resp.text)
            # RemoteOK job pages have a data-href attribute on the apply button that reveals the real URL
            for el in tree.css("[data-href]"):
                href = el.attributes.get("data-href", "")
                if href and href.startswith("http") and not _is_aggregator_url(href):
                    return href
            # Also check regular links that go external
            for a in tree.css("a.button-primary, a[class*='apply'], a[href*='greenhouse'], a[href*='lever'], a[href*='ashby'], a[href*='workable'], a[href*='careers'], a[href*='jobs/']"):
                href = a.attributes.get("href", "")
                if href and href.startswith("http") and not _is_aggregator_url(href):
                    return href
        except Exception:
            pass
        return None
