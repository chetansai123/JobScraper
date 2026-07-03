from __future__ import annotations
from typing import List
from scrapers.base import BaseScraper
from models.job import Job


class RemoteCo(BaseScraper):
    name = "remote_co"
    source_category = "remote"

    async def scrape(self, days: int = 3) -> List[Job]:
        # remote.co has aggressive connection-hanging anti-bot protection.
        # HTTP requests hang indefinitely; Playwright gets HTTP2 protocol error.
        # Returning empty until a proxy/stealth bypass is implemented.
        return []
