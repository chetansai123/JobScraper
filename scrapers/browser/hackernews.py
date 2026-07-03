from __future__ import annotations
import html
import re
from typing import List
from selectolax.parser import HTMLParser
from scrapers.base import BaseScraper
from models.job import Job

JS_KEYWORDS = [
    "react", "redux", "javascript", "node.js", "nodejs", "mern", "next.js",
    "nextjs", "express", "nestjs", "frontend", "fullstack", "full stack", "vue",
]
AGGREGATOR_DOMAINS = {"remoteok.com", "weworkremotely.com", "remotive.io", "arc.dev", "himalayas.app", "wellfound.com"}
ATS_DOMAINS = ["greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "smartrecruiters.com", "boards.greenhouse", "jobs.lever"]

# Pattern for URLs in text
URL_RE = re.compile(r'https?://[^\s\)<>\'"]+')


def _strip_html(text: str) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _extract_best_url(comment_text: str, comment_html: str) -> str | None:
    """Extract the best apply URL from HN comment — prefer ATS/company URLs."""
    urls: list[str] = []

    # Parse HTML for links
    if comment_html:
        try:
            tree = HTMLParser(comment_html)
            for a in tree.css("a[href]"):
                href = a.attributes.get("href", "") or ""
                if href.startswith("http"):
                    urls.append(href)
        except Exception:
            pass

    # Also scan plain text for URLs
    for m in URL_RE.finditer(comment_text):
        u = m.group(0).rstrip(".,;)")
        if u not in urls:
            urls.append(u)

    if not urls:
        return None

    # Priority 1: ATS URL
    for u in urls:
        if any(ats in u for ats in ATS_DOMAINS):
            return u

    # Priority 2: /careers/ or /jobs/ page on a company domain
    for u in urls:
        if any(d in u for d in AGGREGATOR_DOMAINS):
            continue
        if any(path in u for path in ["/careers", "/jobs/", "/apply", "/openings"]):
            return u

    # Priority 3: non-aggregator URL that has a job-specific path
    JOB_PATH_HINTS = ["/careers", "/jobs", "/job/", "/apply", "/openings", "/positions", "/work", "/join", "/hiring"]
    SHORT_URL_DOMAINS = {"bit.ly", "tinyurl.com", "t.co", "goo.gl", "short.io", "ow.ly"}
    for u in urls:
        if any(d in u for d in AGGREGATOR_DOMAINS):
            continue
        if any(skip in u for skip in ["twitter.com", "linkedin.com/company", "github.com/", "youtube.com", "medium.com"]):
            continue
        # Allow short URLs (we can't tell where they go, include as-is)
        if any(short in u for short in SHORT_URL_DOMAINS):
            return u
        # Require a job-specific path hint for company domains
        if any(hint in u.lower() for hint in JOB_PATH_HINTS):
            return u

    return None


def _extract_company_name(raw_comment: str) -> str:
    """Extract company name from HN "Who's Hiring" comment format."""
    clean = _strip_html(raw_comment).strip()
    # Remove URLs from the text before extraction
    clean = re.sub(r'https?://\S+', '', clean).strip()
    clean = re.sub(r'\s{2,}', ' ', clean)

    # Try pipe-separated format: "Company | Title | Location"
    if "|" in clean:
        first_part = clean.split("|")[0].strip()
        if first_part and 2 < len(first_part) < 80:
            return first_part

    # Try colon format: "Company: We are hiring..."
    if ":" in clean[:100]:
        first_part = clean[:clean.index(":")].strip()
        if first_part and len(first_part) < 60:
            return first_part

    # First non-empty line
    for line in clean.split("\n"):
        line = line.strip()
        if line and len(line) < 80:
            return line

    return clean[:60]


class HackerNewsScraper(BaseScraper):
    name = "hackernews"
    source_category = "startup"

    async def scrape(self, days: int = 3) -> List[Job]:
        # Get latest "Ask HN: Who is Hiring?" thread
        search_resp = await self.get(
            "https://hn.algolia.com/api/v1/search?query=Ask+HN+Who+is+Hiring&tags=story,author_whoishiring&hitsPerPage=1"
        )
        if search_resp.status_code != 200:
            return []

        hits = search_resp.json().get("hits", [])
        if not hits:
            return []

        thread_id = hits[0]["objectID"]

        # Get ALL comments (up to 500) — more jobs
        comments_resp = await self.get(
            f"https://hn.algolia.com/api/v1/search?tags=comment,story_{thread_id}&hitsPerPage=500"
        )
        if comments_resp.status_code != 200:
            return []

        comments = comments_resp.json().get("hits", [])
        jobs: List[Job] = []

        for comment in comments:
            raw_html = comment.get("comment_text") or ""
            plain_text = _strip_html(raw_html)
            plain_lower = plain_text.lower()

            # Must mention JS/React keywords
            if not any(kw in plain_lower for kw in JS_KEYWORDS):
                continue

            # Extract company name from comment structure
            company = _extract_company_name(raw_html)
            if not company or len(company) < 3:
                continue

            # Extract apply URL — prefer ATS, avoid aggregators
            apply_url = _extract_best_url(plain_text, raw_html)
            if not apply_url:
                # Fallback: link directly to the HN comment so user can find the apply info
                comment_id = comment.get("objectID")
                if comment_id:
                    apply_url = f"https://news.ycombinator.com/item?id={comment_id}"
                else:
                    continue

            # Extract a meaningful title from the comment
            title = "Software Engineer"
            title_patterns = [
                r"((?:React|Node|MERN|JavaScript|Full.?Stack|Frontend|Backend)\s+(?:Developer|Engineer))",
                r"((?:Senior|Junior|Mid)[-\s]+(?:Frontend|Backend|Full.?Stack|React|Node)[^\n,|]{0,40})",
                r"hiring\s+(?:a\s+)?([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+){0,3})",
                r"looking\s+for\s+(?:a\s+)?([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+){0,3})",
            ]
            for pat in title_patterns:
                m = re.search(pat, plain_text, re.IGNORECASE)
                if m:
                    candidate = m.group(1).strip()
                    # Strip any embedded URLs from the matched title
                    candidate = re.sub(r'https?://\S+', '', candidate).strip()
                    candidate = re.sub(r'\s{2,}', ' ', candidate).strip()
                    if candidate and len(candidate) >= 4:
                        title = candidate[:100]
                        break

            # Location from "| Remote |" or "| India |" patterns
            location = "Remote / Various"
            loc_m = re.search(r'\|\s*([A-Z][a-z]+(?:,\s*[A-Z][a-z]+)?)\s*\|', plain_text)
            if loc_m:
                loc_candidate = loc_m.group(1).strip()
                if len(loc_candidate) < 30:
                    location = loc_candidate

            try:
                job = Job(
                    title=title[:100],
                    company=company[:100],
                    apply_url=apply_url,
                    location=location,
                    jd_text=plain_text[:2000],
                    source=self.name,
                    source_category=self.source_category,
                )
                jobs.append(job)
            except Exception:
                continue

        return jobs
