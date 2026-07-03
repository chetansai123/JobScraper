from __future__ import annotations
import asyncio
from typing import List
import yaml
import os
from scrapers.base import BaseScraper
from models.job import Job

JS_KEYWORDS = {"react", "redux", "javascript", "node.js", "nodejs", "mern", "next.js", "express", "nestjs", "vue", "frontend", "fullstack", "full stack", "full-stack"}

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "../../config/ats_companies.yaml")


class SmartRecruitersScraper(BaseScraper):
    name = "smartrecruiters"
    source_category = "startup"
    rate_limit_rps = 2.0

    async def scrape(self, days: int = 3) -> List[Job]:
        with open(CONFIG_PATH) as f:
            config = yaml.safe_load(f)
        companies = config.get("smartrecruiters", [])

        tasks = [self._scrape_company(c) for c in companies]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        jobs: List[Job] = []
        for r in results:
            if isinstance(r, list):
                jobs.extend(r)
        return jobs

    async def _scrape_company(self, company_id: str) -> List[Job]:
        url = f"https://api.smartrecruiters.com/v1/companies/{company_id}/postings"
        try:
            resp = await self.get(url)
            if resp.status_code != 200:
                return []
            data = resp.json().get("content", [])
        except Exception:
            return []

        jobs = []
        for item in data:
            title = (item.get("name") or "").lower()
            dept = (item.get("department", {}) or {}).get("label", "").lower()
            combined = f"{title} {dept}"

            if not any(kw in combined for kw in JS_KEYWORDS):
                continue

            job_id = item.get("id")
            if not job_id:
                continue
            apply_url = f"https://jobs.smartrecruiters.com/{company_id}/{job_id}"
            location = (item.get("location") or {}).get("city") or ""

            try:
                job = Job(
                    title=item.get("name", ""),
                    company=company_id,
                    apply_url=apply_url,
                    location=location,
                    source=self.name,
                    source_category=self.source_category,
                )
                jobs.append(job)
            except Exception:
                continue

        return jobs
