#!/usr/bin/env python3
"""
Filter Wellfound Apify output → valid Job format with resolved apply URLs.
Only keeps React/Node.js/MERN/JavaScript/TypeScript-Node roles, exp ≤ 3 yr.
"""
from __future__ import annotations
import asyncio
import html
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

DATA_FILE = sys.argv[1] if len(sys.argv) > 1 else ""
OUTPUT_FILE = str(Path(__file__).resolve().parent.parent / "output" / "raw" / "wellfound_apify.json")

JS_KEYWORDS = {
    "react", "reactjs", "react.js", "redux", "next.js", "nextjs", "javascript",
    "node.js", "nodejs", "node", "mern", "express", "nestjs", "nestjs",
    "frontend", "fullstack", "full stack", "full-stack", "typescript",
    "vue", "angular",  # we'll reject angular later in filter
}

REJECT_KEYWORDS = {
    "c++", "python", "java", "scala", "ios", "android", "swift", "kotlin",
    "embedded", "rust", "ruby", "php", ".net", "c#", "salesforce", "netsuite",
    "data science", "machine learning", "computer vision", "robotics", "ai/ml",
    "ml engineer", "ai engineer",
}

REJECT_TITLE_WORDS = {
    "ios", "android", "embedded", "salesforce", "netsuite", "data scientist",
    "ml engineer", "ai engineer", "computer vision", "devops", "sre", "qa",
    "product manager", "designer", "lead", "staff", "principal",
}

# Known no-ATS company career page patterns
CAREER_PAGE_MAP = {
    "clearfeedai": "https://clearfeed.ai/about#careers",
    "tooljet": "https://tooljet.com/careers",
    "lighthearted-ai": "https://www.lighthearted.ai/careers",
    "loyalty-juggernaut": "https://www.loyaltyjuggernaut.com/careers",
    "canopi": "https://www.canopi.eco/careers",
    "cypherock": "https://www.cypherock.com/careers",
    "zethic": "https://zethic.com/careers",
    "openleaf": "https://www.openleaf.in/careers",
    "navtech": "https://navtech.ai/careers",
    "allminds-2": "https://getallminds.com/careers",
}


def strip_html(text: str) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def is_js_stack(title: str, desc: str) -> bool:
    combined = f"{title} {desc}".lower()
    has_js = any(kw in combined for kw in JS_KEYWORDS)
    if not has_js:
        return False
    # Reject if primary stack is clearly non-JS
    reject_count = sum(1 for kw in REJECT_KEYWORDS if kw in combined)
    js_count = sum(1 for kw in JS_KEYWORDS if kw in combined)
    # If overwhelmingly non-JS, reject
    if reject_count > js_count * 2:
        return False
    return True


def exp_ok(years_min, years_max, desc: str) -> bool:
    """True if experience requirement ≤ 3 years or not stated."""
    # If Wellfound provides explicit years
    if years_min is not None and int(years_min) > 3:
        return False
    if years_max is not None and int(years_max) > 3:
        return False

    # Scan description text for experience mentions
    patterns = [
        r"(\d+)\+\s*years?\s+(?:of\s+)?(?:professional\s+)?(?:software\s+)?(?:engineering\s+)?experience",
        r"(\d+)\+\s*yrs?",
        r"minimum\s+(\d+)\s*(?:\+)?\s*years?",
        r"at\s+least\s+(\d+)\s+years?",
        r"(\d+)\s+to\s+\d+\s+years?\s+of\s+experience",
        r"(\d+)-\d+\s+years?\s+of\s+experience",
    ]
    for pat in patterns:
        for m in re.finditer(pat, desc, re.IGNORECASE):
            try:
                n = int(m.group(1))
                if n > 3:
                    return False
            except Exception:
                pass
    return True


def title_ok(title: str) -> bool:
    t = title.lower()
    for word in REJECT_TITLE_WORDS:
        if word in t:
            return False
    return True


async def resolve_url(slug: str, ats_raw: str, client: httpx.AsyncClient) -> str | None:
    """Try to find a working apply/careers URL for the company."""
    slug = slug.lower()
    ats = (ats_raw or "").lower()

    # Use our known map first
    if slug in CAREER_PAGE_MAP:
        return CAREER_PAGE_MAP[slug]

    # ATS-backed companies
    if "greenhouse" in ats:
        candidates = [
            f"https://boards.greenhouse.io/{slug}",
            f"https://job-boards.greenhouse.io/{slug}",
        ]
    elif "lever" in ats:
        candidates = [f"https://jobs.lever.co/{slug}"]
    elif "ashby" in ats:
        candidates = [f"https://jobs.ashbyhq.com/{slug}"]
    elif "workable" in ats:
        candidates = [f"https://{slug}.workable.com"]
    else:
        # Try common patterns for no-ATS companies
        candidates = [
            f"https://{slug}.com/careers",
            f"https://www.{slug}.com/careers",
            f"https://{slug}.io/careers",
            f"https://{slug}.ai/careers",
        ]

    for url in candidates:
        try:
            resp = await client.head(url, timeout=5.0, follow_redirects=True)
            if resp.status_code < 400:
                return url
        except Exception:
            continue
    return None


async def main():
    if not DATA_FILE:
        print("Usage: python process_wellfound_apify.py <data_file>")
        sys.exit(1)

    with open(DATA_FILE) as f:
        data = json.load(f)

    # Support both {items: [...]} wrapper and bare list
    items = data.get("items", []) if isinstance(data, dict) else data
    print(f"Loaded {len(items)} Wellfound items\n")

    candidates = []
    for item in items:
        title = item.get("title", "").strip()
        desc_raw = item.get("description", "")
        desc = strip_html(desc_raw)

        # Title check (reject ios/android/lead/staff etc.)
        if not title_ok(title):
            print(f"  SKIP title: {title} @ {item.get('company_name')}")
            continue

        # Stack check
        if not is_js_stack(title, desc):
            print(f"  SKIP stack: {title} @ {item.get('company_name')}")
            continue

        # Experience check
        ymin = item.get("years_experience_min")
        ymax = item.get("years_experience_max")
        if not exp_ok(ymin, ymax, desc):
            print(f"  SKIP exp:   {title} @ {item.get('company_name')} ({ymin}-{ymax} yrs)")
            continue

        # Location check: must include India locations or remote
        loc_names = [l.lower() for l in (item.get("location_names") or [])]
        is_remote = item.get("remote", False)

        india_keywords = {
            "india", "bengaluru", "bangalore", "hyderabad", "mumbai", "delhi",
            "pune", "chennai", "noida", "gurugram", "gurgaon", "kolkata",
            "thane", "ahmedabad", "chandigarh", "kochi",
        }
        has_india = any(any(ik in ln for ik in india_keywords) for ln in loc_names)

        if not (has_india or is_remote):
            print(f"  SKIP loc:   {title} @ {item.get('company_name')} ({item.get('location_names')})")
            continue

        candidates.append(item)
        loc_display = ", ".join(item.get("location_names") or [])
        print(f"  PASS: {title} @ {item.get('company_name')} | loc={loc_display} | ats={item.get('ats_source') or 'none'}")

    print(f"\n{len(candidates)} candidates after filtering\n")

    # Resolve apply URLs
    headers = {"User-Agent": "Mozilla/5.0 (compatible; JobScraper/1.0)"}
    jobs = []
    async with httpx.AsyncClient(headers=headers, follow_redirects=True) as client:
        for item in candidates:
            slug = item.get("company_slug", "")
            ats_raw = item.get("ats_source") or ""
            apply_url = await resolve_url(slug, ats_raw, client)

            if not apply_url:
                print(f"  No URL: {item['title']} @ {item.get('company_name')} - SKIPPING")
                continue

            print(f"  URL OK: {item['title']} @ {item.get('company_name')} → {apply_url}")

            # Build location string
            loc_names = item.get("location_names") or []
            is_remote = item.get("remote", False)
            if is_remote and loc_names:
                loc_str = f"Remote ({', '.join(loc_names)})"
            elif is_remote:
                loc_str = "Remote (Worldwide)"
            elif loc_names:
                loc_str = ", ".join(loc_names)
            else:
                loc_str = "India"

            # Build salary string
            comp = ""
            base = item.get("base_salary") or {}
            if base and base.get("min_value"):
                curr = base.get("currency", "USD")
                min_v = base["min_value"]
                max_v = base.get("max_value", min_v)
                comp = f"{curr} {min_v // 1000}k–{max_v // 1000}k/yr"
            elif item.get("compensation"):
                comp = item["compensation"]

            # Posted date
            live_ts = item.get("live_start_at")
            posted_at = None
            if live_ts:
                try:
                    posted_at = datetime.fromtimestamp(int(live_ts), tz=timezone.utc).strftime("%Y-%m-%d")
                except Exception:
                    pass

            desc_raw = item.get("description", "")
            desc = strip_html(desc_raw)

            job = {
                "title": item.get("title", "").strip(),
                "company": item.get("company_name", "").strip(),
                "apply_url": apply_url,
                "location": loc_str,
                "salary_range": comp or None,
                "experience_required": "",
                "posted_at": posted_at,
                "jd_text": desc[:3000],
                "source": "wellfound_apify",
                "source_category": "startup",
                "rejection_reason": None,
            }
            jobs.append(job)

    Path(OUTPUT_FILE).parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_FILE, "w") as f:
        json.dump(jobs, f, indent=2)

    print(f"\nWrote {len(jobs)} jobs → {OUTPUT_FILE}")


asyncio.run(main())
