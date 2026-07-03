from __future__ import annotations
import hashlib
from typing import List
from models.job import Job


def fingerprint(company: str, title: str, src: str) -> str:
    slug = f"{company.lower().strip()}:{title.lower().strip()}:{src.lower().strip()}"
    return hashlib.sha256(slug.encode()).hexdigest()[:16]


def deduplicate(jobs: List[Job]) -> List[Job]:
    """Remove duplicates keeping the one with the most complete jd_text."""
    seen: dict[str, Job] = {}
    for job in jobs:
        key = fingerprint(job.company, job.title, job.source)
        if key not in seen:
            seen[key] = job
        else:
            existing = seen[key]
            if len(job.jd_text) > len(existing.jd_text):
                seen[key] = job
    return list(seen.values())
