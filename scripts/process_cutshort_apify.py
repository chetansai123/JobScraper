#!/usr/bin/env python3
"""
Filter CutShort Apify output → valid Job format with resolved apply URLs.
Applies: stack check, exp ≤ 3yr, salary ≥ 16 LPA, IT-services block, URL resolution.
"""
from __future__ import annotations
import asyncio
import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

import httpx

DATA_FILE = sys.argv[1] if len(sys.argv) > 1 else ""
OUTPUT_FILE = str(Path(__file__).resolve().parent.parent / "output" / "raw" / "cutshort_apify.json")

# --- Hard blocks ---
IT_SERVICES_BLOCK = {
    "tcs", "tata consultancy", "infosys", "wipro", "capgemini", "accenture",
    "hcl technologies", "hcl tech", "cognizant", "tech mahindra", "mphasis",
    "hexaware", "coforge", "birlasoft", "zensar", "kpit", "ltimindtree",
    "persistent systems", "ust global", "ust", "virtusa", "cgi", "movate",
    "css corp",
}
IT_SERVICES_KEYWORDS = {
    "staffing", "recruitment", "recruiter", "outsourcing", "bpo", "kpo",
    "rpo", "body shop", "manpower",
}
IT_SERVICES_PATTERNS = [
    r"\bit\s+services?\b", r"\bit\s+consulting\b", r"\bout?sourcing\b",
]

# --- Stack ---
JS_PRIMARY = {
    "react", "reactjs", "react.js", "redux", "next.js", "nextjs", "javascript",
    "node.js", "nodejs", "node", "mern", "express", "nestjs", "vue.js",
    "frontend", "fullstack", "full stack", "full-stack",
}
JS_SECONDARY = {"typescript", "vue"}
REJECT_STACK = {"angular", "java", "spring", "python", "golang", "ruby", "php",
                "c#", ".net", "asp.net", "kotlin", "swift", "flutter"}

MIN_SALARY_INR = 1_600_000  # 16 LPA


def strip_html(text: str) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def is_it_services(company_name: str) -> bool:
    name_lower = company_name.lower()
    # Direct name match
    for blocked in IT_SERVICES_BLOCK:
        if blocked in name_lower:
            return True
    # Keyword in name
    for kw in IT_SERVICES_KEYWORDS:
        if kw in name_lower:
            return True
    # Pattern match
    for pat in IT_SERVICES_PATTERNS:
        if re.search(pat, name_lower):
            return True
    return False


def is_consulting(company_name: str) -> bool:
    """Consulting companies are often staffing/body-shop."""
    name_lower = company_name.lower()
    # 'consulting' in name unless it's clearly a product company brand
    if "consulting" in name_lower and "technologies" not in name_lower:
        return True
    if "solutions" in name_lower and any(x in name_lower for x in ["it", "tech", "software"]):
        return True
    return False


def stack_ok(title: str, desc: str, skills: list) -> bool:
    """Must have React/Node.js/MERN as primary, not Angular/Java/Python-only."""
    combined = f"{title} {desc} {' '.join(skills or [])}".lower()

    # Check for primary JS tech
    has_primary = any(kw in combined for kw in JS_PRIMARY)
    if not has_primary:
        return False

    # Angular alone is a hard reject
    if "angular" in combined and "react" not in combined:
        return False

    # If Java/Spring is primary backend and no Node.js → reject fullstack roles
    if "spring boot" in combined or "spring mvc" in combined:
        if "node" not in combined and "nodejs" not in combined:
            return False

    # Python/Go/Ruby backend without Node.js → reject
    non_js_backends = {"django", "flask", "fastapi", "rails", "laravel", "symfony"}
    has_non_js_backend = any(b in combined for b in non_js_backends)
    if has_non_js_backend and "node" not in combined:
        return False

    return True


def exp_ok(exp_min: float | None, exp_max: float | None) -> bool:
    """True if max experience ≤ 3 years or unspecified."""
    if exp_min is not None and float(exp_min) > 3:
        return False
    if exp_max is not None and float(exp_max) > 3:
        return False
    return True


def salary_ok(sal_min: int | None, sal_max: int | None, currency: str | None) -> bool:
    """
    India INR roles: must be ≥ 16 LPA (1,600,000 INR) if salary is stated.
    Remote USD/EUR roles: no floor.
    If salary not stated (0 or null): include.
    """
    if currency and currency.upper() != "INR":
        return True  # USD/EUR: no floor

    # If both are 0 or null: not disclosed → include
    if (not sal_min and not sal_max) or (sal_min == 0 and sal_max == 0):
        return True

    # If max is stated and is below 16 LPA → reject
    if sal_max and sal_max > 0 and sal_max < MIN_SALARY_INR:
        return False

    return True


def location_ok(location: str, locations: list, is_remote: bool) -> tuple[bool, str]:
    """Return (is_ok, location_string). Only India or genuine worldwide remote."""
    india_keywords = {
        "india", "bengaluru", "bangalore", "hyderabad", "mumbai", "delhi",
        "pune", "chennai", "noida", "gurugram", "gurgaon", "kolkata",
        "thane", "ahmedabad", "chandigarh", "kochi", "remote",
    }

    loc_all = ((location or "") + " " + " ".join(locations or [])).lower()

    has_india = any(kw in loc_all for kw in india_keywords)

    if has_india or is_remote:
        loc_str = location or ("Remote" if is_remote else "India")
        return True, loc_str

    return False, ""


async def resolve_apply_url(website: str, client: httpx.AsyncClient) -> str | None:
    """Try company website /careers or /jobs page."""
    if not website:
        return None

    # Normalize website
    base = website.rstrip("/")
    if not base.startswith("http"):
        base = "https://" + base

    candidates = [
        f"{base}/careers",
        f"{base}/jobs",
        f"{base}/career",
        f"{base}/about/careers",
        f"{base}/company/careers",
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
        print("Usage: python process_cutshort_apify.py <data_file>")
        sys.exit(1)

    with open(DATA_FILE) as f:
        data = json.load(f)

    items = data.get("items", [])
    print(f"Loaded {len(items)} CutShort items\n")

    candidates = []
    rejected_reasons = {}

    for item in items:
        title = (item.get("title") or "").strip()
        company = (item.get("companyName") or "").strip()
        desc = strip_html(item.get("descriptionText") or "")
        skills = item.get("skills") or []
        exp_min = item.get("experienceMin")
        exp_max = item.get("experienceMax")
        sal_min = item.get("salaryMin")
        sal_max = item.get("salaryMax")
        currency = item.get("salaryCurrency")
        location = item.get("location") or ""
        locations = item.get("locations") or []
        is_remote = item.get("remote", False)
        website = (item.get("companyWebsite") or "").strip()

        # IT services block
        if is_it_services(company):
            rejected_reasons[company] = f"IT services blocked: {company}"
            print(f"  BLOCK IT:  {title} @ {company}")
            continue

        if is_consulting(company):
            print(f"  BLOCK CON: {title} @ {company}")
            continue

        # Stack check
        if not stack_ok(title, desc, skills):
            print(f"  SKIP stk:  {title} @ {company}")
            continue

        # Experience check
        if not exp_ok(exp_min, exp_max):
            print(f"  SKIP exp:  {title} @ {company} ({exp_min}-{exp_max}yr)")
            continue

        # Salary check
        if not salary_ok(sal_min, sal_max, currency):
            sal_display = f"₹{sal_max // 100_000:.0f}L" if sal_max else "?"
            print(f"  SKIP sal:  {title} @ {company} ({sal_display} < 16L)")
            continue

        # Location check
        loc_ok, loc_str = location_ok(location, locations, is_remote)
        if not loc_ok:
            print(f"  SKIP loc:  {title} @ {company} ({location})")
            continue

        # Need company website for apply URL
        if not website:
            print(f"  SKIP URL:  {title} @ {company} (no companyWebsite)")
            continue

        candidates.append({
            "title": title,
            "company": company,
            "website": website,
            "location": loc_str,
            "desc": desc,
            "skills": skills,
            "exp_min": exp_min,
            "exp_max": exp_max,
            "sal_min": sal_min,
            "sal_max": sal_max,
            "currency": currency,
        })
        print(f"  PASS: {title} @ {company} ({loc_str})")

    print(f"\n{len(candidates)} candidates after filtering\n")

    # Resolve apply URLs in parallel
    headers = {"User-Agent": "Mozilla/5.0 (compatible; JobScraper/1.0)"}
    jobs = []

    async with httpx.AsyncClient(headers=headers, follow_redirects=True) as client:
        tasks = [(c, resolve_apply_url(c["website"], client)) for c in candidates]
        for c, coro in tasks:
            apply_url = await coro
            if not apply_url:
                print(f"  No URL: {c['title']} @ {c['company']} ({c['website']}) - SKIPPING")
                continue
            print(f"  URL OK: {c['title']} @ {c['company']} → {apply_url}")

            # Build salary string
            sal_str = None
            if c.get("sal_max") and c["sal_max"] > 0:
                if c.get("currency") == "INR":
                    sal_str = f"₹{c['sal_min'] // 100_000}L–{c['sal_max'] // 100_000}L"
                else:
                    sal_str = f"{c['currency']} {c.get('sal_min', 0) // 1000}k–{c['sal_max'] // 1000}k"

            # Exp string
            exp_str = ""
            if c.get("exp_min") is not None and c.get("exp_max") is not None:
                exp_str = f"{c['exp_min']:.0f}–{c['exp_max']:.0f} yrs"
            elif c.get("exp_max"):
                exp_str = f"up to {c['exp_max']:.0f} yrs"

            job = {
                "title": c["title"],
                "company": c["company"],
                "apply_url": apply_url,
                "location": c["location"],
                "salary_range": sal_str,
                "experience_required": exp_str,
                "posted_at": None,
                "jd_text": c["desc"][:3000],
                "source": "cutshort_apify",
                "source_category": "startup",
                "rejection_reason": None,
            }
            jobs.append(job)

    Path(OUTPUT_FILE).parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_FILE, "w") as f:
        json.dump(jobs, f, indent=2)

    print(f"\nWrote {len(jobs)} jobs → {OUTPUT_FILE}")


asyncio.run(main())
