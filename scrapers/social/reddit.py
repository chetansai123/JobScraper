from __future__ import annotations
import os
import re
from typing import List
from scrapers.base import BaseScraper
from models.job import Job

JS_KEYWORDS = ["react", "redux", "javascript", "node.js", "nodejs", "mern", "next.js", "express", "frontend", "fullstack", "full stack", "vue"]
URL_RE = re.compile(r'https?://[^\s\)\]\>\"]+')

SUBREDDITS = ["remotejobs", "cscareerquestions", "IndiaJobs"]


class RedditScraper(BaseScraper):
    name = "reddit"
    source_category = "remote"

    async def scrape(self, days: int = 3) -> List[Job]:
        client_id = os.getenv("REDDIT_CLIENT_ID", "")
        client_secret = os.getenv("REDDIT_CLIENT_SECRET", "")

        if not client_id or client_id.startswith("YOUR_"):
            from utils.logger import warn
            warn("Reddit credentials not set — skipping Reddit scraper")
            return []

        try:
            import praw
            reddit = praw.Reddit(
                client_id=client_id,
                client_secret=client_secret,
                user_agent=os.getenv("REDDIT_USER_AGENT", "JobScraper/1.0"),
            )
        except Exception as e:
            from utils.logger import warn
            warn(f"Reddit init failed: {e}")
            return []

        jobs: List[Job] = []

        for sub_name in SUBREDDITS:
            try:
                sub = reddit.subreddit(sub_name)
                for post in sub.new(limit=100):
                    title = (post.title or "").lower()
                    body = (post.selftext or "").lower()
                    combined = f"{title} {body}"

                    if not any(kw in combined for kw in JS_KEYWORDS):
                        continue
                    if not any(word in title for word in ["hiring", "job", "position", "role", "opportunity", "looking for"]):
                        continue

                    # Extract apply URL from post body
                    urls = URL_RE.findall(post.selftext or "")
                    apply_url = next((u for u in urls if "http" in u), None)
                    if not apply_url:
                        apply_url = f"https://reddit.com{post.permalink}"

                    try:
                        job = Job(
                            title=post.title[:120],
                            company=f"r/{sub_name}",
                            apply_url=apply_url,
                            location="Remote / Various",
                            jd_text=(post.selftext or "")[:3000],
                            source=self.name,
                            source_category=self.source_category,
                        )
                        jobs.append(job)
                    except Exception:
                        continue
            except Exception:
                continue

        return jobs
