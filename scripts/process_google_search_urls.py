#!/usr/bin/env python3
"""
Process Google Search ATS URLs → fetch job details → add to raw JSON.
Handles Lever, Ashby, Greenhouse, SmartRecruiters, Workable.
"""
from __future__ import annotations
import asyncio
import html
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone, date
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx

_DEFAULT_RAW_JSON = str(
    Path(__file__).resolve().parent.parent / "output" / "raw" / f"scraped_{date.today().isoformat()}.json"
)
RAW_JSON = os.environ.get("RAW_JSON_OVERRIDE", _DEFAULT_RAW_JSON)

# Recency window — only jobs posted/updated within this many days are kept.
# Override per-run with the MAX_DAYS_OLD env var (e.g. MAX_DAYS_OLD=3).
MAX_DAYS_OLD = int(os.environ.get("MAX_DAYS_OLD", "3"))


def _within_days(posted: date) -> bool:
    cutoff = datetime.now(timezone.utc).date() - timedelta(days=MAX_DAYS_OLD)
    return posted >= cutoff

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

# Stack keywords to accept
JS_KEYWORDS = {
    "react", "reactjs", "redux", "javascript", "node.js", "nodejs", "mern",
    "next.js", "nextjs", "express", "nestjs", "vue", "frontend", "fullstack",
    "full stack", "full-stack", "typescript", "ui developer", "web developer",
}

# Titles/stacks to reject
REJECT_TITLE = {
    "ios", "android", "devops", "sre", "data scientist", "ml engineer",
    "ai engineer", "computer vision", "embedded", "salesforce", ".net",
    "java developer", "python developer", "qa ", "quality assurance",
    "product manager", "designer", "data engineer", "android developer",
    "ios developer", "rust developer", "c++ developer", "php developer",
    "ruby developer", "angular developer", "vue.js developer",
}

# Location-based rejects (US/EU/etc only)
REJECT_LOCATION_PATTERNS = [
    r"\bunited states\b", r"\busa\b", r"\bu\.s\.\b", r"\bcanada\b",
    r"\buk\b", r"\bunited kingdom\b", r"\beurope\b", r"\bgermany\b",
    r"\bfrance\b", r"\bnetherlands\b", r"\bpoland\b", r"\bchina\b",
    r"\bsingapore\b", r"\baustralia\b", r"\bbrazil\b", r"\bargentina\b",
    r"\bmexico\b", r"\blatam\b", r"\bremote[\s-]+us\b",
    r"remote.*\bunited states\b", r"^us remote$", r"^us$",
]

INDIA_KEYWORDS = {
    "india", "bangalore", "bengaluru", "hyderabad", "mumbai", "delhi",
    "pune", "chennai", "noida", "gurugram", "gurgaon", "ahmedabad",
    "remote", "worldwide", "global", "anywhere", "distributed", "apac",
}


def strip_html(text: str) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def is_js_stack(title: str, jd: str) -> bool:
    combined = f"{title} {jd}".lower()
    return any(kw in combined for kw in JS_KEYWORDS)


def is_title_ok(title: str) -> bool:
    t = title.lower()
    return not any(bad in t for bad in REJECT_TITLE)


def is_location_india_ok(location: str) -> bool:
    loc = location.lower()
    for pat in REJECT_LOCATION_PATTERNS:
        if re.search(pat, loc):
            return False
    return any(kw in loc for kw in INDIA_KEYWORDS)


def is_exp_ok(title: str, jd: str) -> bool:
    text = f"{title} {jd}".lower()[:5000]
    patterns = [
        r"(\d+)\+\s*years?\s+(?:of\s+)?(?:professional\s+)?(?:software\s+)?experience",
        r"minimum\s+(\d+)\s*(?:\+)?\s*years?",
        r"at\s+least\s+(\d+)\s+years?",
        r"(\d+)\s+to\s+\d+\s+years?\s+of\s+experience",
        r"(\d+)-\d+\s+years?\s+of\s+experience",
        r"(\d{1,2})\+\s*yrs?",
    ]
    for pat in patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            try:
                n = int(m.group(1))
                if n >= 4:
                    return False
            except Exception:
                pass
    return True


# ─── Lever ───────────────────────────────────────────────────────────────────

async def fetch_lever(client: httpx.AsyncClient, url: str) -> Optional[dict]:
    """Parse jobs.lever.co/{company}/{uuid} → fetch job JSON."""
    # Normalize URL: strip /apply suffix and query params
    parsed = urlparse(url)
    path_parts = [p for p in parsed.path.strip("/").split("/") if p]
    if len(path_parts) < 2:
        return None
    if path_parts[-1] == "apply":
        path_parts = path_parts[:-1]
    company = path_parts[0]
    job_uuid = path_parts[1] if len(path_parts) > 1 else None
    if not job_uuid or len(job_uuid) < 10:
        return None

    api_url = f"https://api.lever.co/v0/postings/{company}/{job_uuid}?mode=json"
    try:
        resp = await client.get(api_url, timeout=10)
        if resp.status_code != 200:
            return None
        data = resp.json()
    except Exception:
        return None

    title = data.get("text", "")
    location = (data.get("categories") or {}).get("location") or data.get("location") or ""
    commitment = (data.get("categories") or {}).get("commitment") or ""
    team = (data.get("categories") or {}).get("team") or ""

    posted_at = None
    created_ms = data.get("createdAt")
    if created_ms:
        try:
            posted_at = datetime.fromtimestamp(created_ms / 1000, tz=timezone.utc).date()
            if not _within_days(posted_at):
                return None
        except Exception:
            pass

    # Build JD from lists
    lists = data.get("lists") or []
    jd_parts = [f"{item.get('text','')} {' '.join(item.get('content',[]))}" for item in lists]
    additional = strip_html(data.get("additional") or "")
    description = strip_html(data.get("description") or "")
    jd_text = f"{description} {' '.join(jd_parts)} {additional}".strip()

    if not is_title_ok(title):
        return None
    if not is_js_stack(title, jd_text):
        return None
    if not is_exp_ok(title, jd_text):
        return None
    if not is_location_india_ok(location):
        return None

    apply_url = data.get("applyUrl") or url.rstrip("/apply")

    return {
        "title": title,
        "company": data.get("company") or company.replace("-", " ").title(),
        "apply_url": apply_url,
        "location": location or commitment or "Remote",
        "salary_range": None,
        "experience_required": "",
        "posted_at": posted_at,
        "jd_text": jd_text[:3000],
        "source": "google_search_lever",
        "source_category": "startup",
        "rejection_reason": None,
    }


# ─── Ashby ───────────────────────────────────────────────────────────────────

async def fetch_ashby(client: httpx.AsyncClient, url: str) -> Optional[dict]:
    """Parse jobs.ashbyhq.com/{company}/{uuid} → fetch job details from JSON-LD."""
    parsed = urlparse(url)
    path_parts = [p for p in parsed.path.strip("/").split("/") if p]
    if len(path_parts) < 2:
        return None

    company_slug = path_parts[0]
    job_uuid = path_parts[1] if len(path_parts) > 1 else None
    if not job_uuid or len(job_uuid) < 10:
        return None

    # Ashby embeds job data as JSON in the page
    page_url = f"https://jobs.ashbyhq.com/{company_slug}/{job_uuid}"
    try:
        resp = await client.get(page_url, timeout=10)
        if resp.status_code != 200:
            return None
        page_html = resp.text
    except Exception:
        return None

    # Extract from __NEXT_DATA__ or JSON-LD
    title = ""
    location = ""
    jd_text = ""
    company_name = company_slug.replace("-", " ").title()
    posted_at = None

    # Try to find JSON-LD
    jld_match = re.search(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', page_html, re.DOTALL)
    if jld_match:
        try:
            jld = json.loads(jld_match.group(1))
            title = jld.get("title") or jld.get("name") or ""
            loc_obj = jld.get("jobLocation") or {}
            if isinstance(loc_obj, list):
                loc_obj = loc_obj[0] if loc_obj else {}
            address = loc_obj.get("address") or {}
            location = address.get("addressLocality") or address.get("addressCountry") or ""
            jd_text = strip_html(jld.get("description") or "")
            org = jld.get("hiringOrganization") or {}
            company_name = org.get("name") or company_name
            date_posted = jld.get("datePosted")
            if date_posted:
                posted_at = datetime.fromisoformat(date_posted.replace("Z", "+00:00")).date()
        except Exception:
            pass

    # Fallback: extract from NEXT_DATA
    if not title:
        nd_match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page_html, re.DOTALL)
        if nd_match:
            try:
                nd = json.loads(nd_match.group(1))
                props = nd.get("props") or {}
                page_props = props.get("pageProps") or {}
                job = page_props.get("jobPosting") or {}
                title = job.get("title") or ""
                location = job.get("locationName") or ""
                jd_text = strip_html(job.get("descriptionHtml") or "")
                org = page_props.get("organization") or {}
                company_name = org.get("name") or company_name
                published_at = job.get("publishedAt")
                if published_at:
                    posted_at = datetime.fromisoformat(published_at.replace("Z", "+00:00")).date()
            except Exception:
                pass

    if posted_at and not _within_days(posted_at):
        return None

    # Last resort: extract title from page <h1>
    if not title:
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", page_html, re.IGNORECASE | re.DOTALL)
        if h1:
            title = strip_html(h1.group(1))

    if not title or not is_title_ok(title):
        return None
    if not is_js_stack(title, jd_text):
        return None
    if not is_exp_ok(title, jd_text):
        return None
    if not is_location_india_ok(location or "remote"):
        return None

    return {
        "title": title,
        "company": company_name,
        "apply_url": page_url,
        "location": location or "Remote",
        "salary_range": None,
        "experience_required": "",
        "posted_at": posted_at,
        "jd_text": jd_text[:3000],
        "source": "google_search_ashby",
        "source_category": "startup",
        "rejection_reason": None,
    }


# ─── Greenhouse ──────────────────────────────────────────────────────────────

async def fetch_greenhouse(client: httpx.AsyncClient, url: str) -> Optional[dict]:
    """Parse boards.greenhouse.io/{company}/jobs/{job_id} → fetch JSON."""
    parsed = urlparse(url)
    path_parts = [p for p in parsed.path.strip("/").split("/") if p]
    # Path: /company/jobs/job_id
    if len(path_parts) < 3 or path_parts[1] != "jobs":
        return None

    company = path_parts[0]
    job_id = path_parts[2].split("?")[0]
    try:
        int(job_id)
    except ValueError:
        return None

    api_url = f"https://boards-api.greenhouse.io/v1/boards/{company}/jobs/{job_id}"
    try:
        resp = await client.get(api_url, timeout=10)
        if resp.status_code != 200:
            return None
        data = resp.json()
    except Exception:
        return None

    title = data.get("title") or ""
    location_obj = data.get("location") or {}
    location = location_obj.get("name") or ""
    jd_html = data.get("content") or ""
    jd_text = strip_html(jd_html)
    company_name = data.get("company") or {}
    if isinstance(company_name, dict):
        company_name = company_name.get("name") or company.replace("-", " ").title()

    posted_at = None
    updated_at = data.get("updated_at")
    if updated_at:
        try:
            posted_dt = datetime.fromisoformat(updated_at)
            posted_at = posted_dt.date()
            if not _within_days(posted_at):
                return None
        except Exception:
            pass

    if not is_title_ok(title):
        return None
    if not is_js_stack(title, jd_text):
        return None
    if not is_exp_ok(title, jd_text):
        return None
    if not is_location_india_ok(location):
        return None

    apply_url = data.get("absolute_url") or url

    return {
        "title": title,
        "company": company_name,
        "apply_url": apply_url,
        "location": location or "Remote",
        "salary_range": None,
        "experience_required": "",
        "posted_at": posted_at,
        "jd_text": jd_text[:3000],
        "source": "google_search_greenhouse",
        "source_category": "startup",
        "rejection_reason": None,
    }


# ─── SmartRecruiters ─────────────────────────────────────────────────────────

async def fetch_smartrecruiters(client: httpx.AsyncClient, url: str) -> Optional[dict]:
    """Parse jobs.smartrecruiters.com/{company}/{job_id} → fetch via API."""
    parsed = urlparse(url)
    path_parts = [p for p in parsed.path.strip("/").split("/") if p]
    if len(path_parts) < 2:
        return None

    company = path_parts[0]
    if company in ("?keyword", "keyword"):
        return None  # search page, not a job
    job_id = path_parts[1]

    api_url = f"https://api.smartrecruiters.com/v1/companies/{company}/postings/{job_id}"
    try:
        resp = await client.get(api_url, timeout=10)
        if resp.status_code != 200:
            return None
        data = resp.json()
    except Exception:
        return None

    title = data.get("name") or ""
    location_obj = data.get("location") or {}
    city = location_obj.get("city") or ""
    country = location_obj.get("country") or ""
    remote = location_obj.get("remote", False)
    location = f"{city}, {country}".strip(", ") if (city or country) else ("Remote" if remote else "")

    jd_sections = data.get("jobAd") or {}
    desc = strip_html(jd_sections.get("sections", {}).get("companyDescription", {}).get("text") or "")
    req = strip_html(jd_sections.get("sections", {}).get("jobRequirements", {}).get("text") or "")
    exp_text = strip_html(jd_sections.get("sections", {}).get("jobDetails", {}).get("text") or "")
    jd_text = f"{desc} {req} {exp_text}".strip()

    company_name = data.get("company") or {}
    if isinstance(company_name, dict):
        company_name = company_name.get("name") or company.replace("-", " ").title()

    posted_at = None
    released_date = data.get("releasedDate")
    if released_date:
        try:
            posted_at = datetime.fromisoformat(released_date.replace("Z", "+00:00")).date()
            if not _within_days(posted_at):
                return None
        except Exception:
            pass

    if not is_title_ok(title):
        return None
    if not is_js_stack(title, jd_text):
        return None
    if not is_exp_ok(title, jd_text):
        return None
    if not is_location_india_ok(location or ("remote" if remote else "")):
        return None

    apply_url = f"https://jobs.smartrecruiters.com/{company}/{job_id}"

    return {
        "title": title,
        "company": company_name,
        "apply_url": apply_url,
        "location": location or ("Remote" if remote else "India"),
        "salary_range": None,
        "experience_required": "",
        "posted_at": posted_at,
        "jd_text": jd_text[:3000],
        "source": "google_search_smartrecruiters",
        "source_category": "startup",
        "rejection_reason": None,
    }


# ─── Workable ────────────────────────────────────────────────────────────────

async def fetch_workable(client: httpx.AsyncClient, url: str) -> Optional[dict]:
    """Parse jobs.workable.com/view/{shortcode}/{slug} → fetch via public job API."""
    parsed = urlparse(url)
    path_parts = [p for p in parsed.path.strip("/").split("/") if p]
    if len(path_parts) < 2 or path_parts[0] != "view":
        return None
    shortcode = path_parts[1]

    api_url = f"https://jobs.workable.com/api/v1/jobs/{shortcode}"
    try:
        resp = await client.get(api_url, timeout=10)
        if resp.status_code != 200:
            return None
        data = resp.json()
    except Exception:
        return None

    title = data.get("title") or ""
    location_obj = data.get("location") or {}
    city = location_obj.get("city") or ""
    country = location_obj.get("countryName") or ""
    location = f"{city}, {country}".strip(", ") if (city or country) else "Remote"

    jd_text = " ".join([
        strip_html(data.get("description") or ""),
        strip_html(data.get("requirementsSection") or ""),
        strip_html(data.get("benefitsSection") or ""),
    ]).strip()

    company_obj = data.get("company") or {}
    company_name = company_obj.get("title") or ""

    posted_at = None
    created = data.get("created")
    if created:
        try:
            posted_at = datetime.fromisoformat(created.replace("Z", "+00:00")).date()
            if not _within_days(posted_at):
                return None
        except Exception:
            pass

    if not is_title_ok(title):
        return None
    if not is_js_stack(title, jd_text):
        return None
    if not is_exp_ok(title, jd_text):
        return None
    if not is_location_india_ok(location):
        return None

    apply_url = data.get("url") or url

    return {
        "title": title,
        "company": company_name,
        "apply_url": apply_url,
        "location": location or "Remote",
        "salary_range": None,
        "experience_required": "",
        "posted_at": posted_at,
        "jd_text": jd_text[:3000],
        "source": "google_search_workable",
        "source_category": "startup",
        "rejection_reason": None,
    }


# ─── Main ─────────────────────────────────────────────────────────────────────

def classify_url(url: str) -> str:
    if "jobs.lever.co" in url or "app.lever.co" in url:
        return "lever"
    elif "jobs.ashbyhq.com" in url:
        return "ashby"
    elif "boards.greenhouse.io" in url or "job-boards.greenhouse.io" in url:
        return "greenhouse"
    elif "jobs.smartrecruiters.com" in url:
        return "smartrecruiters"
    elif "jobs.workable.com" in url:
        return "workable"
    return "unknown"


def is_specific_job_url(url: str, ats_type: str) -> bool:
    parsed = urlparse(url)
    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if ats_type == "lever":
        return len(parts) >= 2 and len(parts[1]) > 20 and parts[1] != "apply"
    elif ats_type == "ashby":
        return len(parts) >= 2 and len(parts[1]) > 20
    elif ats_type == "greenhouse":
        return len(parts) >= 3 and parts[1] == "jobs"
    elif ats_type == "smartrecruiters":
        return len(parts) >= 2 and parts[0] not in ("?keyword",) and len(parts[1]) > 10
    elif ats_type == "workable":
        return len(parts) >= 2 and parts[0] == "view" and len(parts[1]) > 10
    return False


async def main():
    if len(sys.argv) < 2:
        print("Usage: python3 process_google_search_urls.py <path-to-apify-search-results.json>")
        sys.exit(1)
    google_search_result_file = sys.argv[1]

    with open(google_search_result_file) as f:
        data = json.load(f)

    items = data.get("items", []) if isinstance(data, dict) else []
    all_organic_urls = []
    for item in items:
        for result in item.get("organicResults", []):
            all_organic_urls.append(result.get("url", ""))

    print(f"Total organic URLs: {len(all_organic_urls)}")

    # Load existing raw JSON to dedup
    with open(RAW_JSON) as f:
        existing_jobs = json.load(f)
    existing_urls = {j.get("apply_url", "") for j in existing_jobs}
    print(f"Existing raw jobs: {len(existing_jobs)}")

    # Filter to promising new ATS URLs
    candidates = []
    seen_urls = set()
    for url in all_organic_urls:
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        ats_type = classify_url(url)
        if ats_type == "unknown":
            continue
        # Skip already-known URLs
        if url in existing_urls:
            continue
        # Must be a specific job URL (not just a company listing)
        if not is_specific_job_url(url, ats_type):
            continue
        candidates.append((url, ats_type))

    print(f"New candidate ATS URLs to fetch: {len(candidates)}")

    # Fetch job details concurrently
    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True) as client:
        tasks = []
        for url, ats_type in candidates:
            if ats_type == "lever":
                tasks.append((url, ats_type, fetch_lever(client, url)))
            elif ats_type == "ashby":
                tasks.append((url, ats_type, fetch_ashby(client, url)))
            elif ats_type == "greenhouse":
                tasks.append((url, ats_type, fetch_greenhouse(client, url)))
            elif ats_type == "smartrecruiters":
                tasks.append((url, ats_type, fetch_smartrecruiters(client, url)))
            elif ats_type == "workable":
                tasks.append((url, ats_type, fetch_workable(client, url)))

        new_jobs = []
        for url, ats_type, coro in tasks:
            try:
                result = await coro
                if result:
                    print(f"  PASS: [{ats_type}] {result['title']} @ {result['company']} | {result['location']}")
                    new_jobs.append(result)
                else:
                    print(f"  skip: [{ats_type}] {url[:80]}")
            except Exception as e:
                print(f"  error [{ats_type}] {url[:60]}: {e}")

    print(f"\nNew jobs found: {len(new_jobs)}")

    if new_jobs:
        existing_jobs.extend(new_jobs)
        with open(RAW_JSON, "w") as f:
            json.dump(existing_jobs, f, indent=2, default=str)
        print(f"Saved {len(existing_jobs)} total jobs to {RAW_JSON}")
    else:
        print("No new jobs to add.")


asyncio.run(main())
