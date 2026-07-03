from __future__ import annotations
import aiosqlite
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "jobs.db")


async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS seen_jobs (
                id TEXT PRIMARY KEY,
                company TEXT,
                title TEXT,
                source TEXT,
                seen_at TEXT DEFAULT (datetime('now'))
            )
        """)
        await db.commit()


async def is_seen(job_id: str) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT 1 FROM seen_jobs WHERE id = ?", (job_id,)) as cur:
            return await cur.fetchone() is not None


async def mark_seen(job_id: str, company: str, title: str, source: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO seen_jobs (id, company, title, source) VALUES (?, ?, ?, ?)",
            (job_id, company, title, source),
        )
        await db.commit()


async def filter_new(jobs: list) -> list:
    """Return only jobs not seen in previous runs."""
    new_jobs = []
    for job in jobs:
        if not await is_seen(job.id):
            new_jobs.append(job)
    return new_jobs
