from __future__ import annotations
import asyncio
import json
import os
from datetime import date
from typing import List
import yaml

from models.job import Job
from utils.dedup import deduplicate
from utils.logger import info, success, warn
from storage.db import init_db, filter_new, mark_seen

# API scrapers
from scrapers.apis.remoteok import RemoteOKScraper
from scrapers.apis.remotive import RemotiveScraper
from scrapers.apis.weworkremotely import WeWorkRemotelyScraper
from scrapers.apis.workingnomads import WorkingNomadsScraper
from scrapers.apis.greenhouse import GreenhouseScraper
from scrapers.apis.lever import LeverScraper
from scrapers.apis.ashby import AshbyScraper
from scrapers.apis.workable import WorkableScraper
from scrapers.apis.smartrecruiters import SmartRecruitersScraper
from scrapers.apis.hirist import HiristScraper

# Browser scrapers
from scrapers.browser.wellfound import WellfoundScraper
from scrapers.browser.ycombinator import YCScraper
from scrapers.browser.hackernews import HackerNewsScraper
from scrapers.browser.himalayas import HimalayasScraper
from scrapers.browser.cutshort import CutshortScraper
from scrapers.browser.instahyre import InstahyreScraper
from scrapers.browser.foundit import FounditScraper
from scrapers.browser.remote_co import RemoteCo
from scrapers.browser.arc_dev import ArcDevScraper
from scrapers.browser.four_day_week import FourDayWeekScraper
from scrapers.browser.careers_page import CareerPageScraper

# Social scrapers
from scrapers.social.reddit import RedditScraper
from scrapers.social.linkedin_posts import LinkedInPostsScraper

SOURCE_MAP = {
    "startup": [
        GreenhouseScraper, LeverScraper, AshbyScraper, WorkableScraper, SmartRecruitersScraper,
        HiristScraper, WellfoundScraper, YCScraper, HackerNewsScraper, CutshortScraper,
        InstahyreScraper, FounditScraper,
    ],
    "remote": [
        RemoteOKScraper, RemotiveScraper, WeWorkRemotelyScraper, WorkingNomadsScraper,
        HimalayasScraper, RemoteCo, ArcDevScraper, FourDayWeekScraper, RedditScraper,
    ],
    "india": [
        CareerPageScraper, FounditScraper,
    ],
    "linkedin": [
        LinkedInPostsScraper,
    ],
}

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "../output/raw")


async def run_pipeline(sources: List[str], days: int = 3) -> str:
    """
    Run all scrapers for the given source categories.
    Returns the path to the raw JSON output file.
    """
    await init_db()
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # Collect unique scraper classes
    scraper_classes = []
    seen_classes = set()
    for src in sources:
        for cls in SOURCE_MAP.get(src, []):
            if cls not in seen_classes:
                scraper_classes.append(cls)
                seen_classes.add(cls)

    info(f"Running {len(scraper_classes)} scrapers across sources: {', '.join(sources)}")

    # Run all scrapers in parallel
    scrapers = [cls() for cls in scraper_classes]
    tasks = [s.run(days=days) for s in scrapers]
    results = await asyncio.gather(*tasks)

    # Flatten all results
    all_jobs: List[Job] = []
    source_counts: dict[str, int] = {}
    for scraper, job_list in zip(scrapers, results):
        source_counts[scraper.name] = len(job_list)
        all_jobs.extend(job_list)

    info(f"Raw total before dedup: {len(all_jobs)} jobs")

    # Deduplicate
    all_jobs = deduplicate(all_jobs)
    info(f"After dedup: {len(all_jobs)} jobs")

    # Filter jobs already seen in previous runs
    new_jobs = await filter_new(all_jobs)
    info(f"New jobs (not seen before): {len(new_jobs)}")

    # Mark all new jobs as seen
    for job in new_jobs:
        await mark_seen(job.id, job.company, job.title, job.source)

    # Warn about underperforming sources
    for src_name, count in source_counts.items():
        if count < 5:
            warn(f"Source '{src_name}' returned only {count} jobs — may be broken or empty")

    # Serialize to JSON
    today = date.today().isoformat()
    out_path = os.path.join(OUTPUT_DIR, f"scraped_{today}.json")

    # Append if file exists (multiple runs same day)
    existing = []
    if os.path.exists(out_path):
        with open(out_path) as f:
            existing = json.load(f)

    all_serialized = existing + [json.loads(j.model_dump_json()) for j in new_jobs]

    with open(out_path, "w") as f:
        json.dump(all_serialized, f, indent=2, default=str)

    # Write source health summary
    summary = {
        "date": today,
        "total_raw": len(all_jobs),
        "new_jobs": len(new_jobs),
        "source_counts": source_counts,
    }
    summary_path = os.path.join(OUTPUT_DIR, f"summary_{today}.json")
    with open(summary_path, "w") as f:
        json.dump(summary, f, indent=2)

    success(f"Saved {len(new_jobs)} new jobs → {out_path}")
    return out_path
