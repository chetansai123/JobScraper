from __future__ import annotations
import httpx
from utils.logger import warn

DEAD_PATTERNS = [
    "no longer accepting applications",
    "position has been filled",
    "job has been closed",
    "this job is no longer available",
    "this position is closed",
    "role has been filled",
    "job closed",
    "posting has expired",
    "application period has ended",
]

TIMEOUT = httpx.Timeout(10.0)


async def verify_url(url: str) -> tuple[bool, str | None]:
    """
    Returns (is_live, rejection_reason).
    is_live=True means the job link appears active.
    """
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=TIMEOUT) as client:
            resp = await client.head(str(url))
            if resp.status_code in (404, 410):
                return False, f"dead URL — HTTP {resp.status_code}"
            if resp.status_code >= 400:
                return False, f"dead URL — HTTP {resp.status_code}"

            # Follow up with GET to check content for "job closed" patterns
            get_resp = await client.get(str(url))
            text = get_resp.text.lower()
            for pattern in DEAD_PATTERNS:
                if pattern in text:
                    return False, f"expired — '{pattern}' found on page"

    except httpx.TimeoutException:
        warn(f"link check timeout: {url}")
        return True, None  # benefit of the doubt on timeout
    except Exception as e:
        warn(f"link check error for {url}: {e}")
        return True, None  # benefit of the doubt on error

    return True, None
