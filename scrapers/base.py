from __future__ import annotations
import asyncio
from abc import ABC, abstractmethod
from typing import List
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
import httpx
from utils.logger import warn, source as log_source
from models.job import Job


class BaseScraper(ABC):
    name: str = "base"
    source_category: str = "startup"
    rate_limit_rps: float = 2.0  # requests per second

    def __init__(self) -> None:
        self._semaphore = asyncio.Semaphore(int(self.rate_limit_rps * 5))

    @abstractmethod
    async def scrape(self, days: int = 3) -> List[Job]:
        ...

    async def run(self, days: int = 3) -> List[Job]:
        try:
            jobs = await asyncio.wait_for(self.scrape(days=days), timeout=60.0)
            log_source(self.name, len(jobs))
            if len(jobs) < 5:
                warn(f"{self.name}: only {len(jobs)} jobs — source may be underperforming")
            return jobs
        except asyncio.TimeoutError:
            warn(f"{self.name}: timed out after 60s — skipping")
            return []
        except Exception as e:
            warn(f"{self.name}: failed — {e}")
            return []

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.ConnectError)),
        reraise=True,
    )
    async def get(self, url: str, **kwargs) -> httpx.Response:
        async with self._semaphore:
            extra_headers = kwargs.pop("headers", {})
            merged_headers = {**self._headers(), **extra_headers}
            async with httpx.AsyncClient(follow_redirects=True, timeout=httpx.Timeout(15.0)) as client:
                return await client.get(url, headers=merged_headers, **kwargs)

    def _headers(self) -> dict:
        return {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/html, */*",
            "Accept-Language": "en-US,en;q=0.9",
        }
