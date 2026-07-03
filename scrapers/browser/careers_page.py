from __future__ import annotations
import asyncio
from typing import List
import yaml
import os
from utils.browser import new_context
from scrapers.base import BaseScraper
from models.job import Job
from scrapers.utils.jd_reader import fetch_jd

COMPANIES_CONFIG = os.path.join(os.path.dirname(__file__), "../../config/indian_companies.yaml")
VC_CONFIG = os.path.join(os.path.dirname(__file__), "../../config/vc_portfolios.yaml")

TITLE_BLOCKERS = ["qa", "quality assurance", "data scientist", "machine learning", "ml engineer",
                  "devops", "sre", "ios", "android", "product manager", "designer", "ui/ux",
                  "sales", "marketing", "recruiter", "finance", "legal", "operations"]

JS_KEYWORDS = {"react", "redux", "javascript", "node.js", "nodejs", "mern", "next.js",
               "express", "nestjs", "vue", "frontend", "fullstack", "full stack",
               "full-stack", "sde", "software engineer", "developer"}


class CareerPageScraper(BaseScraper):
    name = "careers_page"
    source_category = "india_high_pay"

    async def scrape(self, days: int = 3) -> List[Job]:
        companies = self._load_companies()
        tasks = [self._scrape_company(c) for c in companies]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        jobs: List[Job] = []
        for r in results:
            if isinstance(r, list):
                jobs.extend(r)
        return jobs

    def _load_companies(self) -> list:
        companies = []
        try:
            with open(COMPANIES_CONFIG) as f:
                data = yaml.safe_load(f)
            companies.extend(data.get("companies", []))
        except Exception:
            pass
        try:
            with open(VC_CONFIG) as f:
                data = yaml.safe_load(f)
            for vc in data.get("portfolios", []):
                companies.extend(vc.get("companies", []))
        except Exception:
            pass
        return companies

    async def _scrape_company(self, company: dict) -> List[Job]:
        name = company.get("name", "")
        careers_url = company.get("careers_url", "")
        ats = company.get("ats", "direct")
        tier = company.get("tier", "C")

        if not careers_url:
            return []

        # ATS-backed companies are handled by dedicated scrapers — skip here
        if ats in ("greenhouse", "lever", "ashby", "workable", "smartrecruiters"):
            return []

        try:
            ctx = await new_context()
            page = await ctx.new_page()
            await page.goto(careers_url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2000)

            # Generic job listing extraction
            cards = await page.query_selector_all(
                "tr[class*='job'], li[class*='job'], div[class*='job-card'], "
                "div[class*='opening'], div[class*='position'], article"
            )

            jobs: List[Job] = []
            for card in cards[:40]:
                try:
                    title_el = await card.query_selector("h2, h3, h4, td, [class*='title'], [class*='role']")
                    link_el = await card.query_selector("a[href]")
                    if not title_el or not link_el:
                        continue

                    title = (await title_el.inner_text()).strip()
                    title_lower = title.lower()

                    if any(blocker in title_lower for blocker in TITLE_BLOCKERS):
                        continue
                    if not any(kw in title_lower for kw in JS_KEYWORDS):
                        continue

                    href = await link_el.get_attribute("href")
                    if not href:
                        continue
                    apply_url = href if href.startswith("http") else f"{careers_url.rstrip('/')}/{href.lstrip('/')}"

                    job = Job(
                        title=title,
                        company=name,
                        apply_url=apply_url,
                        location="India",
                        source=self.name,
                        source_category=self.source_category,
                    )
                    jobs.append(job)
                except Exception:
                    continue

            await ctx.close()
            return jobs
        except Exception:
            return []
