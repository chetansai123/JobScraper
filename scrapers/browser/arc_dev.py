from __future__ import annotations
import asyncio
from typing import List
from utils.browser import new_context
from scrapers.base import BaseScraper
from models.job import Job

DEV_TITLE_SIGNALS = {
    "developer", "engineer", "full stack", "frontend", "front-end",
    "backend", "back-end", "fullstack", "sde", "software", "react",
    "node", "javascript", "mern", "next.js", "vue", "ui dev",
}
JS_SKILLS = {
    "react", "redux", "javascript", "node.js", "nodejs", "node", "mern",
    "next.js", "nextjs", "express", "nestjs", "vue", "typescript",
    "frontend", "fullstack", "full stack", "full-stack",
}
AGGREGATOR_DOMAINS = {"arc.dev", "remoteok.com", "weworkremotely.com", "remotive.io", "himalayas.app"}

SEARCH_URLS = [
    "https://arc.dev/remote-jobs?query=react+developer",
    "https://arc.dev/remote-jobs?query=node.js+developer",
    "https://arc.dev/remote-jobs?query=fullstack+javascript",
    "https://arc.dev/remote-jobs?query=mern+developer",
]


class ArcDevScraper(BaseScraper):
    name = "arc_dev"
    source_category = "remote"

    async def scrape(self, days: int = 3) -> List[Job]:
        jobs: List[Job] = []
        seen_hrefs: set = set()
        arc_job_pages: list = []  # (arc_url, title, company, card_text)

        ctx = await new_context()
        try:
            page = await ctx.new_page()
            for url in SEARCH_URLS:
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=25000)
                    await page.wait_for_timeout(3000)
                    cards = await page.query_selector_all('[class*="job-card"], [class*="JobCard"]')
                    for card in cards:
                        try:
                            card_text = (await card.inner_text()).strip()
                            link_el = await card.query_selector("a")
                            if not link_el:
                                continue
                            href = await link_el.get_attribute("href")
                            if not href or href in seen_hrefs:
                                continue
                            seen_hrefs.add(href)

                            arc_url = href if href.startswith("http") else f"https://arc.dev{href}"

                            # Only keep dev roles
                            lines = [ln.strip() for ln in card_text.split("\n") if ln.strip()]
                            title = ""
                            for line in lines:
                                if len(line) > 10 and any(sig in line.lower() for sig in DEV_TITLE_SIGNALS):
                                    title = line
                                    break
                            if not title:
                                title = next((ln for ln in lines if len(ln) > 10), "")
                            if not title:
                                continue

                            title_lower = title.lower()
                            card_lower = card_text.lower()

                            if not any(sig in title_lower for sig in DEV_TITLE_SIGNALS):
                                continue
                            if not any(skill in card_lower for skill in JS_SKILLS):
                                continue

                            # Don't store arc.dev URL — chase employer URL after
                            arc_job_pages.append((arc_url, title, card_text))
                        except Exception:
                            continue
                except Exception:
                    continue

            # Now visit each arc.dev job page to get employer apply URL
            for arc_url, title, card_text in arc_job_pages:
                try:
                    await page.goto(arc_url, wait_until="domcontentloaded", timeout=20000)
                    await page.wait_for_timeout(2000)

                    # Look for direct employer apply links
                    apply_url = None
                    # Arc.dev job pages have an "Apply" or "Apply Now" button
                    for selector in [
                        'a[href*="greenhouse.io"]', 'a[href*="lever.co"]',
                        'a[href*="ashbyhq.com"]', 'a[href*="workable.com"]',
                        'a[href*="smartrecruiters.com"]', 'a[href*="/apply"]',
                        'a:text("Apply Now")', 'a:text("Apply")',
                        'a[href*="careers"]', 'a[href*="/jobs/"]',
                    ]:
                        try:
                            el = page.locator(selector).first
                            if await el.count() > 0:
                                href = await el.get_attribute("href")
                                if href and href.startswith("http") and not any(d in href for d in AGGREGATOR_DOMAINS):
                                    apply_url = href
                                    break
                        except Exception:
                            continue

                    if not apply_url:
                        continue

                    # Extract company from page
                    company = ""
                    try:
                        co_el = page.locator('[class*="company"], [class*="employer"]').first
                        if await co_el.count() > 0:
                            company = (await co_el.inner_text()).strip()
                    except Exception:
                        pass

                    # Salary from card text
                    salary = None
                    for line in card_text.split("\n"):
                        if "$" in line or "€" in line:
                            salary = line.strip()
                            break

                    try:
                        job = Job(
                            title=title,
                            company=company,
                            apply_url=apply_url,
                            location="Remote",
                            salary_range=salary,
                            jd_text=card_text[:1000],
                            source=self.name,
                            source_category=self.source_category,
                        )
                        jobs.append(job)
                    except Exception:
                        continue

                    await asyncio.sleep(0.5)
                except Exception:
                    continue
        finally:
            await ctx.close()
        return jobs
