from __future__ import annotations
import hashlib
from datetime import date
from typing import List, Literal, Optional
from pydantic import BaseModel, Field, HttpUrl


class Job(BaseModel):
    id: str = ""  # sha256(company_slug + title_slug + source), set by dedup util
    title: str
    company: str
    role_type: Literal["frontend", "fullstack", "backend", "general-sde"] = "general-sde"
    apply_url: HttpUrl              # REQUIRED — Pydantic drops job if missing or invalid
    location: str = ""
    salary_range: Optional[str] = None
    experience_required: str = ""  # e.g. "0-2 yrs", "1-3 yrs"
    posted_at: Optional[date] = None
    jd_text: str = ""              # full JD body — what agents read
    jd_summary: str = ""           # 2-sentence summary added by filter agent
    relevance_score: int = Field(default=0, ge=0, le=10)
    source: str = ""               # "wellfound", "remoteok", "greenhouse", etc.
    source_category: Literal["startup", "remote", "india_high_pay", "linkedin_posts"] = "startup"
    rejection_reason: Optional[str] = None
    inclusion_reason: str = ""     # why role agent included it
    contacts: List["Contact"] = []

    def compute_id(self) -> str:
        slug = f"{self.company.lower().replace(' ', '-')}:{self.title.lower().replace(' ', '-')}:{self.source}"
        return hashlib.sha256(slug.encode()).hexdigest()[:16]

    def model_post_init(self, __context) -> None:
        if not self.id:
            self.id = self.compute_id()


from .contact import Contact
Job.model_rebuild()
