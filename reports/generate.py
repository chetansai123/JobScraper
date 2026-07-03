from __future__ import annotations
import html as _html
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional

# Ensure project root is importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from jinja2 import Environment, FileSystemLoader


def _strip_html_filter(text: str) -> str:
    """Jinja2 filter: unescape HTML entities then strip tags."""
    if not text:
        return ""
    text = _html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = _html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()

BASE = Path(__file__).parent.parent
TEMPLATES_DIR = BASE / "templates"
ACTIVE_OUT = BASE / "output" / "active"
REJECTED_OUT = BASE / "output" / "rejected"


def load_jobs(json_path: str) -> tuple[List[dict], List[dict]]:
    with open(json_path) as f:
        raw = json.load(f)

    active, rejected = [], []
    for item in raw:
        if item.get("rejection_reason"):
            rejected.append(item)
        else:
            active.append(item)

    # Sort active by relevance_score descending
    active.sort(key=lambda j: j.get("relevance_score", 0), reverse=True)

    return active, rejected


def generate_reports(json_path: str, source_summary: Optional[dict] = None) -> tuple[str, str]:
    ACTIVE_OUT.mkdir(parents=True, exist_ok=True)
    REJECTED_OUT.mkdir(parents=True, exist_ok=True)

    active, rejected = load_jobs(json_path)

    env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), autoescape=True)
    env.filters["strip_html"] = _strip_html_filter
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M")

    # Group active by source (job board name) — within each source, sorted by score desc
    grouped_active: dict[str, List[dict]] = {}
    for job in active:
        src = job.get("source") or job.get("source_category") or "unknown"
        grouped_active.setdefault(src, []).append(job)
    # Sort sources by job count descending so most productive boards appear first
    grouped_active = dict(sorted(grouped_active.items(), key=lambda kv: len(kv[1]), reverse=True))

    # Group rejected by rejection_reason
    grouped_rejected: dict[str, List[dict]] = {}
    for job in rejected:
        reason = job.get("rejection_reason", "other")
        grouped_rejected.setdefault(reason, []).append(job)

    # Render active report
    active_tmpl = env.get_template("active_report.html.j2")
    active_html = active_tmpl.render(
        grouped=grouped_active,
        total=len(active),
        timestamp=timestamp,
        source_summary=source_summary or {},
    )
    active_path = str(ACTIVE_OUT / f"report_{timestamp}.html")
    with open(active_path, "w") as f:
        f.write(active_html)

    # Render rejected report
    rejected_tmpl = env.get_template("rejected_report.html.j2")
    rejected_html = rejected_tmpl.render(
        grouped=grouped_rejected,
        total=len(rejected),
        timestamp=timestamp,
        source_summary=source_summary or {},
    )
    rejected_path = str(REJECTED_OUT / f"rejected_{timestamp}.html")
    with open(rejected_path, "w") as f:
        f.write(rejected_html)

    return active_path, rejected_path


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="Path to processed JSON file")
    parser.add_argument("--open", action="store_true", help="Open reports in browser after generating")
    args = parser.parse_args()

    active_path, rejected_path = generate_reports(args.input)
    print(f"Active report:   {active_path}")
    print(f"Rejected report: {rejected_path}")

    if args.open or True:  # always open
        if sys.platform == "darwin":
            subprocess.run(["open", active_path])
            subprocess.run(["open", rejected_path])
