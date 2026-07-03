from __future__ import annotations
from pydantic import BaseModel
from typing import Literal, Optional


class Contact(BaseModel):
    type: Literal["founder", "cofounder", "referral", "hr"]
    name: str
    linkedin_url: Optional[str] = None  # must be linkedin.com/in/slug or None
    role: str
    note: Optional[str] = None
