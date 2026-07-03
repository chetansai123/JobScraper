#!/usr/bin/env python3
"""
Filter Naukri Apify output and resolve real apply URLs via company name lookups.
Naukri applyUrl is always naukri.com (aggregator) — we must find real company URL.
"""
from __future__ import annotations
import asyncio
import json
import re
import sys
from pathlib import Path

import httpx

DATA_FILE = sys.argv[1] if len(sys.argv) > 1 else ""
OUTPUT_FILE = str(Path(__file__).resolve().parent.parent / "output" / "raw" / "naukri_apify.json")

MIN_SALARY_INR = 1_600_000  # 16 LPA

IT_SERVICES_BLOCK = {
    "tcs", "tata consultancy", "infosys", "wipro", "capgemini", "accenture",
    "hcl technologies", "hcl tech", "cognizant", "tech mahindra", "mphasis",
    "hexaware", "coforge", "birlasoft", "zensar", "kpit", "ltimindtree",
    "persistent systems", "ust global", "ust", "virtusa", "cgi", "movate",
    "css corp",
}
IT_SERVICES_KEYWORDS = {
    "staffing", "recruitment", "outsourcing", "bpo", "kpo", "manpower",
    "placement",
}
IT_PATTERNS = [r"\bit\s+services?\b", r"\bit\s+consulting\b"]

WRONG_STACK = {
    "angularjs", "angular.js", "django", "flask", "spring boot", "spring mvc",
    "java developer", "php developer", "ruby on rails", ".net developer",
}

JS_STACK = {
    "react", "reactjs", "react.js", "react js", "redux", "next.js", "nextjs",
    "node.js", "nodejs", "node js", "mern", "express", "nestjs", "vue.js",
    "frontend", "fullstack", "full stack", "full-stack", "javascript",
}

# Map known Indian company names (from Naukri) → their actual careers URL or ATS slug
KNOWN_COMPANY_URLS = {
    "razorpay": "https://jobs.lever.co/razorpay",
    "swiggy": "https://boards.greenhouse.io/swiggy",
    "meesho": "https://meesho.io/careers",
    "phonepe": "https://boards.greenhouse.io/phonepe",
    "cred": "https://jobs.lever.co/cred",
    "groww": "https://groww.in/careers",
    "zerodha": "https://zerodha.com/careers",
    "freshworks": "https://boards.greenhouse.io/freshworks",
    "zomato": "https://www.zomato.com/careers",
    "ola": "https://olaelectric.com/careers",
    "rapido": "https://rapido.bike/careers",
    "nykaa": "https://jobs.lever.co/nykaa",
    "clevertap": "https://clevertap.com/careers",
    "chargebee": "https://jobs.lever.co/chargebee",
    "postman": "https://boards.greenhouse.io/postman",
    "browserstack": "https://jobs.lever.co/browserstack",
    "fareportal": "https://www.fareportal.com/careers",
    "urbancompany": "https://www.urbancompany.com/careers",
    "urban company": "https://www.urbancompany.com/careers",
    "urban-company": "https://www.urbancompany.com/careers",
    "dream11": "https://dream11.com/careers",
    "licious": "https://boards.greenhouse.io/licious",
    "ofbusiness": "https://ofbusiness.in/careers",
    "innovaccer": "https://boards.greenhouse.io/innovaccer",
    "simpl": "https://getsimpl.com/careers",
    "juspay": "https://juspay.in/careers",
    "niyo solutions": "https://goniyo.com/careers",
    "niyo": "https://goniyo.com/careers",
    "smallcase": "https://smallcase.com/careers",
    "wingify": "https://wingify.com/careers",
}


def is_it_services(company: str) -> bool:
    c = company.lower()
    for blocked in IT_SERVICES_BLOCK:
        if blocked in c:
            return True
    for kw in IT_SERVICES_KEYWORDS:
        if kw in c:
            return True
    for pat in IT_PATTERNS:
        if re.search(pat, c):
            return True
    return False


def stack_ok(title: str, desc: str, skills: list) -> bool:
    combined = f"{title} {desc} {' '.join(skills or [])}".lower()
    has_js = any(kw in combined for kw in JS_STACK)
    if not has_js:
        return False
    # Reject Angular-only (no React)
    if "angular" in combined and "react" not in combined:
        return False
    # Reject Spring/Django/Java-primary
    if ("spring boot" in combined or "django" in combined) and "node" not in combined:
        return False
    return True


def exp_ok(exp_min: float | None, exp_max: float | None) -> bool:
    if exp_min is not None and float(exp_min) > 3:
        return False
    if exp_max is not None and float(exp_max) > 3:
        return False
    return True


def parse_salary_inr(salary_text: str) -> float | None:
    """Parse 'X-Y Lacs PA' or 'X Lacs PA' → max value in INR."""
    if not salary_text or "not disclosed" in salary_text.lower():
        return None
    m = re.search(r"([\d.]+)\s*(?:to|-)\s*([\d.]+)\s*lacs?\s*(?:pa|p\.a\.)?", salary_text, re.I)
    if m:
        return float(m.group(2)) * 100_000  # max value
    m = re.search(r"([\d.]+)\s*lacs?\s*(?:pa|p\.a\.)?", salary_text, re.I)
    if m:
        return float(m.group(1)) * 100_000
    return None


def location_ok(location: str) -> tuple[bool, str]:
    india_keywords = {
        "bangalore", "bengaluru", "hyderabad", "mumbai", "delhi", "pune",
        "chennai", "noida", "gurugram", "gurgaon", "kolkata", "thane",
        "ahmedabad", "chandigarh", "kochi", "india", "jaipur", "surat",
        "nagpur", "indore", "coimbatore", "vizag", "mysore",
    }
    loc_lower = location.lower()
    # Hybrid is ok if India city
    has_india = any(kw in loc_lower for kw in india_keywords)
    if not has_india:
        return False, ""
    # Clean up "Hybrid - Gurugram" → "Gurugram (Hybrid)"
    clean = re.sub(r"^hybrid\s*[-–]\s*", "", location, flags=re.I)
    clean = re.sub(r"^remote\s*[-–]\s*", "", clean, flags=re.I)
    return True, clean


def company_to_slug(name: str) -> str:
    """Convert company name to URL-friendly slug."""
    slug = name.lower()
    slug = re.sub(r"[^a-z0-9]+", "-", slug)
    slug = slug.strip("-")
    return slug


async def resolve_url(company_name: str, client: httpx.AsyncClient) -> str | None:
    """Try to find company's careers/jobs page."""
    # Check our known map first
    cn_lower = company_name.lower()
    for known, url in KNOWN_COMPANY_URLS.items():
        if known in cn_lower:
            return url

    # Try ATS URLs with company slug
    slug = company_to_slug(company_name)
    # Remove common suffixes
    slug = re.sub(r"-(?:pvt|ltd|private|limited|inc|technologies|tech|solutions|services|india|private-limited|pvt-ltd)[-]?$", "", slug)
    slug = slug.strip("-")

    ats_candidates = [
        f"https://boards.greenhouse.io/{slug}",
        f"https://jobs.lever.co/{slug}",
        f"https://jobs.ashbyhq.com/{slug}",
    ]

    company_candidates = [
        f"https://{slug}.com/careers",
        f"https://www.{slug}.com/careers",
        f"https://{slug}.in/careers",
        f"https://www.{slug}.in/careers",
        f"https://{slug}.io/careers",
        f"https://{slug}.ai/careers",
        f"https://{slug}.co/careers",
    ]

    all_candidates = ats_candidates + company_candidates

    for url in all_candidates:
        try:
            resp = await client.head(url, timeout=4.0, follow_redirects=True)
            if resp.status_code < 400:
                return url
        except Exception:
            continue

    return None


async def main():
    if not DATA_FILE:
        print("Usage: python process_naukri_apify.py <data_file>")
        sys.exit(1)

    with open(DATA_FILE) as f:
        data = json.load(f)

    items = data.get("items", [])
    print(f"Loaded {len(items)} Naukri items\n")

    candidates = []
    for item in items:
        title = (item.get("title") or "").strip()
        company = (item.get("companyName") or "").strip()
        desc = (item.get("description") or "").strip()
        skills = item.get("skills") or []
        exp_min = item.get("minExperienceYears")
        exp_max = item.get("maxExperienceYears")
        salary_text = item.get("salaryText") or ""
        location = item.get("location") or ""

        # IT services block
        if is_it_services(company):
            print(f"  BLOCK IT:  {title} @ {company}")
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
        sal_max_inr = parse_salary_inr(salary_text)
        if sal_max_inr is not None and sal_max_inr < MIN_SALARY_INR:
            sal_lac = sal_max_inr / 100_000
            print(f"  SKIP sal:  {title} @ {company} (₹{sal_lac:.1f}L < 16L)")
            continue

        # Location check
        loc_ok, loc_str = location_ok(location)
        if not loc_ok:
            print(f"  SKIP loc:  {title} @ {company} ({location})")
            continue

        candidates.append({
            "title": title, "company": company, "desc": desc,
            "skills": skills, "location": loc_str, "salary_text": salary_text,
            "exp_min": exp_min, "exp_max": exp_max,
        })
        print(f"  PASS: {title} @ {company} ({loc_str})")

    print(f"\n{len(candidates)} candidates after filtering\n")

    # Resolve URLs
    headers = {"User-Agent": "Mozilla/5.0 (compatible; JobScraper/1.0)"}
    jobs = []

    async with httpx.AsyncClient(headers=headers, follow_redirects=True) as client:
        tasks = [(c, asyncio.ensure_future(resolve_url(c["company"], client))) for c in candidates]
        for c, fut in tasks:
            apply_url = await fut
            if not apply_url:
                print(f"  No URL: {c['title']} @ {c['company']} - SKIPPING")
                continue
            print(f"  URL OK: {c['title']} @ {c['company']} → {apply_url}")

            # Salary string
            sal_text = c["salary_text"]
            sal_str = None
            if sal_text and "not disclosed" not in sal_text.lower():
                sal_str = sal_text

            # Exp string
            exp_str = ""
            if c.get("exp_min") is not None and c.get("exp_max") is not None:
                exp_str = f"{c['exp_min']:.0f}–{c['exp_max']:.0f} yrs"

            job = {
                "title": c["title"],
                "company": c["company"],
                "apply_url": apply_url,
                "location": c["location"],
                "salary_range": sal_str,
                "experience_required": exp_str,
                "posted_at": None,
                "jd_text": c["desc"][:3000],
                "source": "naukri_apify",
                "source_category": "india_high_pay",
                "rejection_reason": None,
            }
            jobs.append(job)

    Path(OUTPUT_FILE).parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_FILE, "w") as f:
        json.dump(jobs, f, indent=2)

    print(f"\nWrote {len(jobs)} jobs → {OUTPUT_FILE}")


asyncio.run(main())
