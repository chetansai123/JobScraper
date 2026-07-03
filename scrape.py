#!/usr/bin/env python3
from __future__ import annotations
import asyncio
import os
import sys

# Load env before any imports that might need it
from dotenv import load_dotenv
load_dotenv()

import typer
from rich.console import Console
from typing import List, Optional
from orchestrator.pipeline import run_pipeline
from utils.browser import close_browser

app = typer.Typer(help="JobScraper — scrape React/MERN/Node.js jobs from 35+ sources")
console = Console()

VALID_SOURCES = ["startup", "remote", "india", "linkedin"]


@app.command()
def main(
    sources: Optional[List[str]] = typer.Argument(
        None,
        help="Source categories: startup remote india linkedin (default: startup remote)"
    ),
    days: int = typer.Option(3, "--days", "-d", help="Look back N days for new jobs"),
    all_sources: bool = typer.Option(False, "--all", "-a", help="Run all source categories"),
):
    """Scrape jobs and save raw JSON to output/raw/"""

    if all_sources:
        sources = VALID_SOURCES
    elif not sources:
        sources = ["startup", "remote"]

    invalid = [s for s in sources if s not in VALID_SOURCES]
    if invalid:
        console.print(f"[red]Unknown sources: {invalid}. Valid: {VALID_SOURCES}[/red]")
        raise typer.Exit(1)

    console.print(f"\n[bold cyan]JobScraper[/bold cyan] — sources: {sources}, days: {days}\n")

    try:
        out_path = asyncio.run(_run(sources, days))
        console.print(f"\n[green bold]Done![/green bold] Raw jobs saved to: {out_path}")
        console.print("\nNext step: run [bold]/run-search[/bold] in Claude Code to process and generate reports.\n")
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted.[/yellow]")
        sys.exit(0)


async def _run(sources: List[str], days: int) -> str:
    try:
        return await run_pipeline(sources=sources, days=days)
    finally:
        await close_browser()


if __name__ == "__main__":
    app()
