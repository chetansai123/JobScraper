#!/usr/bin/env python3
"""
Merge Wellfound and CutShort Apify-processed jobs into the main scraped JSON.
Converts our minimal job dicts to the full Job model schema with defaults,
then appends to the target scraped file.
"""
from __future__ import annotations
import hashlib
import json
import sys
from pathlib import Path

# Source files from Apify conversion scripts
WELLFOUND_FILE = "output/raw/wellfound_apify.json"
CUTSHORT_FILE = "output/raw/cutshort_apify.json"

# Target file to merge into
TARGET_FILE = "output/raw/scraped_2026-06-25.json"


def make_id(company: str, title: str, source: str) -> str:
    slug = f"{company.lower().replace(' ', '-')}:{title.lower().replace(' ', '-')}:{source}"
    return hashlib.sha256(slug.encode()).hexdigest()[:16]


def normalize_job(job: dict) -> dict:
    """Fill in all fields required by the Job schema with defaults."""
    company = job.get("company", "")
    title = job.get("title", "")
    source = job.get("source", "unknown")
    return {
        "id": make_id(company, title, source),
        "title": title,
        "company": company,
        "role_type": "general-sde",
        "apply_url": job.get("apply_url", ""),
        "location": job.get("location", ""),
        "salary_range": job.get("salary_range"),
        "experience_required": job.get("experience_required", ""),
        "posted_at": job.get("posted_at"),
        "jd_text": job.get("jd_text", ""),
        "jd_summary": "",
        "relevance_score": 0,
        "source": source,
        "source_category": job.get("source_category", "startup"),
        "rejection_reason": job.get("rejection_reason"),
        "inclusion_reason": "",
        "contacts": [],
    }


def main():
    # Load existing scraped jobs
    target = Path(TARGET_FILE)
    with open(target) as f:
        existing = json.load(f)

    existing_ids = {j["id"] for j in existing if j.get("id")}
    print(f"Existing jobs in {target.name}: {len(existing)}")

    new_jobs = []

    for source_file in [WELLFOUND_FILE, CUTSHORT_FILE]:
        p = Path(source_file)
        if not p.exists():
            print(f"  {source_file}: not found, skipping")
            continue
        with open(p) as f:
            jobs = json.load(f)
        print(f"  {source_file}: {len(jobs)} jobs")
        for job in jobs:
            normalized = normalize_job(job)
            if normalized["id"] in existing_ids:
                print(f"    DEDUP: {normalized['title']} @ {normalized['company']}")
                continue
            existing_ids.add(normalized["id"])
            new_jobs.append(normalized)
            print(f"    ADD:   {normalized['title']} @ {normalized['company']} → {normalized['apply_url']}")

    if not new_jobs:
        print("\nNo new jobs to add.")
        return

    merged = existing + new_jobs
    with open(target, "w") as f:
        json.dump(merged, f, indent=2, default=str)

    print(f"\nMerged: {len(existing)} + {len(new_jobs)} = {len(merged)} total → {target}")


if __name__ == "__main__":
    main()
