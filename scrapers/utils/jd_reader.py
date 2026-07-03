from __future__ import annotations
import httpx
from selectolax.parser import HTMLParser
from utils.logger import warn

APPLY_SELECTORS = [
    'a[href*="greenhouse.io"]',
    'a[href*="lever.co"]',
    'a[href*="ashby.com"]',
    'a[href*="workable.com"]',
    'a[href*="smartrecruiters.com"]',
    'a[href*="apply"]',
    'a[href*="jobs"]',
]

APPLY_TEXT_HINTS = ["apply now", "apply on company", "apply here", "apply for this job"]

TIMEOUT = httpx.Timeout(15.0)


async def fetch_jd(url: str) -> tuple[str, str | None]:
    """
    Returns (jd_text, original_apply_url).
    Fetches page at url, extracts text content and chases the apply button
    to find the original employer URL.
    """
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=TIMEOUT) as client:
            resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
            html = resp.text
    except Exception as e:
        warn(f"JD fetch failed for {url}: {e}")
        return "", None

    tree = HTMLParser(html)

    # Extract text
    for tag in tree.css("script, style, nav, header, footer"):
        tag.decompose()
    jd_text = tree.body.text(separator="\n").strip() if tree.body else ""

    # Chase apply button → original employer URL
    apply_url = _find_apply_url(tree, url)

    return jd_text, apply_url


def _find_apply_url(tree: HTMLParser, page_url: str) -> str | None:
    # Try href-based selectors first
    for sel in APPLY_SELECTORS:
        nodes = tree.css(sel)
        for node in nodes:
            href = node.attributes.get("href", "")
            if href and href.startswith("http") and href != page_url:
                return href

    # Try text-based detection
    for a in tree.css("a"):
        text = (a.text() or "").lower().strip()
        href = a.attributes.get("href", "")
        if any(hint in text for hint in APPLY_TEXT_HINTS):
            if href and href.startswith("http"):
                return href

    return None
