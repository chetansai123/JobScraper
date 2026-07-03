"""
Async URL verification for active jobs.
Does HTTP HEAD check, follows redirects, marks dead links as rejected.
Run AFTER python_filter.py has produced processed_jobs.json.
"""
from __future__ import annotations
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Optional

import httpx

TIMEOUT = 8.0
MAX_CONCURRENT = 20
MAX_REDIRECTS = 4

DEAD_STATUS_CODES = {404, 410, 400}

# These domains return 404 for HEAD but 200/301 for GET — use GET directly
GET_ONLY_DOMAINS = {"workable.com", "jobs.workable.com", "apply.workable.com"}

JOB_CLOSED_PHRASES = [
    "no longer accepting", "position has been filled", "job has been filled",
    "this job is no longer", "this role is no longer", "this position is no longer",
    "job closed", "role closed", "position closed",
    "application closed", "applications are closed",
    "this opening is not currently active",
    "job listing has expired", "posting has expired",
    "this position has been filled",
]

GENERIC_PAGE_INDICATORS = [
    "page not found", "404 not found", "404 error",
    "oops, something went wrong", "site not found",
    # Wellfound returns HTTP 200 with this text for deleted jobs
    "oops! page no longer available",
    "page no longer available",
    "this job is no longer available",
]

# Job-specific path segments — any non-ATS URL must contain at least one of these
# to be considered a real job posting (not just a company homepage)
JOB_PATH_SEGMENTS = [
    "/careers", "/jobs", "/job/", "/apply", "/openings", "/opening/",
    "/positions", "/position/", "/vacancies", "/vacancy/",
    "/work-with-us", "/work-at", "/join-us", "/join-our",
    "/hire", "/recruiting",
]

ATS_DOMAINS_FOR_PATH_CHECK = [
    "greenhouse.io", "lever.co", "ashbyhq.com", "workable.com",
    "smartrecruiters.com", "boards.greenhouse", "jobs.lever",
    "app.lever", "jobs.ashby",
]

# Bare listing-page segments — a path ending in one of these with nothing after
# it is a company's generic careers/jobs index, not a specific posting
GENERIC_LISTING_TERMINALS = {
    "careers", "jobs", "job", "openings", "opening", "positions",
    "position", "vacancies", "vacancy", "join-us", "hire",
    "recruiting", "work-with-us", "work-at", "open-positions",
}


def _has_specific_job_path(url: str) -> bool:
    """True if the URL points at one specific posting, not a generic listing page."""
    from urllib.parse import urlparse, parse_qs
    parsed = urlparse(url)
    path = parsed.path.rstrip("/")
    segments = [s for s in path.split("/") if s]
    query = parse_qs(parsed.query)

    # A job-id query param (Greenhouse gh_jid, generic job_id/id, etc.) is decisive
    for key in ("gh_jid", "job_id", "jobid", "id", "posting_id"):
        if key in query and query[key][0]:
            return True

    if not segments:
        return False

    last = segments[-1].lower()
    if last in GENERIC_LISTING_TERMINALS:
        return False  # e.g. "/careers" or "/jobs" alone — a listing index

    # Numeric job ID in the last segment (e.g. ".../jobs/1573195")
    if re.search(r"\d{3,}", last):
        return True
    # Long hyphenated slug looks like a specific title, not a generic label
    if len(last) > 12 and ("-" in last or "_" in last):
        return True
    # Deep enough path (e.g. /careers/engineering/senior-react-developer)
    if len(segments) >= 3:
        return True
    return False

# ATS-specific closed-job patterns
ATS_CLOSED_PATTERNS = {
    "greenhouse.io": ["no longer accepting applications", "this job has been filled"],
    "lever.co": ["this job is no longer available", "no longer accepting"],
    "ashbyhq.com": ["this job is no longer", "not accepting applications"],
    "workable.com": ["job listing is closed", "job is not accepting"],
}


async def _check_url(client: httpx.AsyncClient, url: str) -> tuple[str, Optional[str]]:
    """
    Returns (status, rejection_reason).
    status: "ok" | "dead" | "unverified"
    rejection_reason: string if dead, None if ok
    """
    if not url or not url.startswith("http"):
        return ("dead", "invalid URL")

    # Reject company homepages passed as job URLs (e.g. https://fintechos.com/)
    # A valid job URL must either be on an ATS domain OR have a job-specific path segment
    try:
        from urllib.parse import urlparse
        parsed = urlparse(url)
        is_ats = any(ats in parsed.netloc for ats in ATS_DOMAINS_FOR_PATH_CHECK)
        if not is_ats:
            path = parsed.path.rstrip("/")
            if not path or path == "":
                return ("unverified", "homepage URL — navigate to company careers page")
            has_job_path = any(seg in url.lower() for seg in JOB_PATH_SEGMENTS)
            if not has_job_path:
                return ("unverified", "no job path in URL — check company site for this role")
            if not _has_specific_job_path(url):
                return ("unverified", "generic careers listing page, not a specific posting")
    except Exception:
        pass

    try:
        from urllib.parse import urlparse as _urlparse
        _netloc = _urlparse(url).netloc
        _use_get = any(d in _netloc for d in GET_ONLY_DOMAINS)

        if _use_get:
            # Some domains (e.g. Workable) return 404 for HEAD but 200 for GET
            resp = await client.get(url, follow_redirects=True)
        else:
            # HEAD first (fast)
            resp = await client.head(url, follow_redirects=True)

            if resp.status_code in DEAD_STATUS_CODES:
                return ("dead", f"dead URL — HTTP {resp.status_code}")

            # For 405 (method not allowed on HEAD), try GET
            if resp.status_code == 405:
                resp = await client.get(url, follow_redirects=True)

        if resp.status_code in DEAD_STATUS_CODES:
            return ("dead", f"dead URL — HTTP {resp.status_code}")

        # For 2xx or 3xx resolved: check for content-based job-closed signal
        final_url = str(resp.url)

        # Do a GET to check content only for ATS domains that we know close jobs properly
        ats_domains = list(ATS_CLOSED_PATTERNS.keys())
        if any(d in final_url for d in ats_domains):
            try:
                # Reuse GET body if already fetched; otherwise do a separate GET
                if _use_get and hasattr(resp, "text"):
                    content = resp.text.lower()[:5000]
                else:
                    get_resp = await client.get(url, follow_redirects=True)
                    content = get_resp.text.lower()[:5000]

                # Check generic page indicators
                for phrase in GENERIC_PAGE_INDICATORS:
                    if phrase in content:
                        return ("dead", f"dead URL — page not found content")

                # Check ATS-specific closed patterns
                for domain, phrases in ATS_CLOSED_PATTERNS.items():
                    if domain in final_url:
                        for phrase in phrases:
                            if phrase in content:
                                return ("dead", f"job closed — {phrase[:50]}")
                        break

                # Generic closed phrases
                for phrase in JOB_CLOSED_PHRASES:
                    if phrase in content:
                        return ("dead", f"job closed — {phrase[:50]}")

            except Exception:
                pass  # GET failed but HEAD was ok → keep job

        return ("ok", None)

    except httpx.TimeoutException:
        return ("unverified", "URL check timed out — verify manually")
    except httpx.ConnectError:
        return ("unverified", "connection error — verify manually")
    except Exception as e:
        return ("unverified", f"check failed — {str(e)[:50]}")


async def verify_all(jobs: list[dict]) -> list[dict]:
    """Verify apply URLs for all active jobs. Returns updated job list."""
    active = [j for j in jobs if not j.get("rejection_reason")]
    rejected = [j for j in jobs if j.get("rejection_reason")]

    print(f"Verifying {len(active)} active job URLs (concurrency={MAX_CONCURRENT})...")

    semaphore = asyncio.Semaphore(MAX_CONCURRENT)

    async def _bounded_check(job: dict) -> dict:
        async with semaphore:
            url = str(job.get("apply_url") or "")
            status, reason = await _check_url(client, url)
            job_copy = dict(job)
            if status == "dead":
                job_copy["rejection_reason"] = reason
            elif status == "unverified":
                # Quality bar: an apply_url that isn't a confirmed, job-specific,
                # live link is not good enough — drop it rather than keep it as
                # a maybe. This is what filters out homepage/listing-page URLs
                # (e.g. company.com/careers with no job slug) and dead shortlinks.
                job_copy["rejection_reason"] = f"unverifiable apply URL — {reason}"
            else:
                job_copy["url_verified"] = True
            return job_copy

    limits = httpx.Limits(max_connections=MAX_CONCURRENT, max_keepalive_connections=10)
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }
    async with httpx.AsyncClient(
        timeout=TIMEOUT,
        limits=limits,
        headers=headers,
        follow_redirects=True,
        max_redirects=MAX_REDIRECTS,
    ) as client:
        tasks = [_bounded_check(j) for j in active]
        results = await asyncio.gather(*tasks)

    newly_dead = [j for j in results if j.get("rejection_reason")]
    still_active = [j for j in results if not j.get("rejection_reason")]

    print(f"  → {len(still_active)} active after URL check")
    print(f"  → {len(newly_dead)} dead/closed URLs removed")

    return still_active + newly_dead + rejected


if __name__ == "__main__":
    import argparse
    sys.path.insert(0, str(Path(__file__).parent.parent))

    parser = argparse.ArgumentParser(description="Verify apply URLs for active jobs")
    parser.add_argument("--input", required=True, help="Processed jobs JSON path")
    parser.add_argument("--output", required=True, help="Output path for verified jobs")
    args = parser.parse_args()

    with open(args.input) as f:
        jobs = json.load(f)

    verified = asyncio.run(verify_all(jobs))

    with open(args.output, "w") as f:
        json.dump(verified, f, indent=2, default=str)

    active_count = sum(1 for j in verified if not j.get("rejection_reason"))
    print(f"Written {len(verified)} jobs ({active_count} active) → {args.output}")
