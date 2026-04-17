"""
Reconnaissance CLI — Phase 4.

Two commands:
  recon scan  --idea "your startup idea" [--save] [--demo]
  recon briefing --date YYYY-MM-DD

Design choices:
- First-run experience: if --idea is not passed, we prompt interactively
  rather than erroring. This removes friction for new users.
- --demo flag: uses a hardcoded example idea so reviewers can see output
  without any setup. The demo bypasses GitHub scraping to keep it fast.
- Progress indicators via Rich so the user knows why we're slow
  (model loading ~2s, API calls ~3-5s).
- All async scrapers are run with asyncio.gather() for parallelism —
  total wall-clock time ≈ slowest scraper, not sum of all scrapers.
"""

from __future__ import annotations

import asyncio
import sys
from typing import Optional

import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

from recon import __version__

app = typer.Typer(
    name="recon",
    help="Reconnaissance — founder competitive intelligence CLI. "
         "Detect stealth competitive signals before they go public.",
    add_completion=False,
    rich_markup_mode="markdown",
)

console = Console()

# Hardcoded demo idea — should produce interesting results across all sources
# since it describes a real and active space in tech.
_DEMO_IDEA = (
    "AI-powered competitive intelligence tool for early-stage startup founders "
    "that detects stealth competitors from GitHub activity, job postings, and "
    "developer community discussions before they announce publicly"
)


async def _run_scan(idea: str, save: bool, demo_mode: bool) -> None:
    """
    Core scan orchestration: scrape → score → diff → brief.

    Runs scrapers in parallel with asyncio.gather. GitHub scraper is skipped
    in demo mode to avoid the 7s-per-result rate limiting delay — the demo
    needs to complete in under 60 seconds.
    """
    from recon.scrapers.hn import scrape_hn
    from recon.scrapers.github import scrape_github
    from recon.scrapers.jobs import scrape_jobs
    from recon.scoring import score_signals
    from recon.state import diff_and_annotate
    from recon.briefing import generate_briefing
    from recon.keywords import extract_keywords

    keywords = extract_keywords(idea)

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        transient=True,
        console=console,
    ) as progress:

        task = progress.add_task("Gathering intelligence from data sources...", total=None)

        if demo_mode:
            # In demo mode, skip GitHub to avoid rate-limit delays.
            # This is documented behavior, not silent degradation.
            console.print("[dim]  Demo mode: using HN + jobs sources (GitHub skipped for speed)[/dim]")
            hn_signals, jobs_signals = await asyncio.gather(
                scrape_hn(keywords),
                scrape_jobs(keywords),
            )
            github_signals = []
        else:
            hn_signals, github_signals, jobs_signals = await asyncio.gather(
                scrape_hn(keywords),
                scrape_github(keywords),
                scrape_jobs(keywords),
            )

        all_signals = hn_signals + github_signals + jobs_signals
        progress.update(task, description=f"Collected {len(all_signals)} raw signals")

        progress.update(task, description="Loading embedding model and scoring signals...")
        scored = score_signals(idea, all_signals)

        progress.update(task, description="Comparing against previous scan state...")
        annotated = diff_and_annotate(idea, scored)

    source_counts = {
        "HN": len(hn_signals),
        "GitHub": len(github_signals),
        "Jobs": len(jobs_signals),
    }
    console.print(
        f"  [dim]Sources: HN={source_counts['HN']} "
        f"GitHub={source_counts['GitHub']} "
        f"Jobs={source_counts['Jobs']}[/dim]"
    )

    generate_briefing(idea, annotated, save=save)


@app.command()
def scan(
    idea: Optional[str] = typer.Option(
        None,
        "--idea", "-i",
        help="Your startup idea in one sentence.",
    ),
    save: bool = typer.Option(
        False,
        "--save", "-s",
        help="Save briefing to ./briefings/YYYY-MM-DD.md",
    ),
    demo: bool = typer.Option(
        False,
        "--demo",
        help="Run against a hardcoded demo idea. No setup required.",
    ),
) -> None:
    """
    Scan for competitive signals matching your startup idea.

    **Examples:**

        recon scan --demo

        recon scan --idea "AI scheduling assistant for remote teams" --save

        recon scan  # will prompt for idea interactively
    """
    if demo:
        idea = _DEMO_IDEA
        console.print(f"\n[bold]Demo mode[/bold] — scanning for:\n  [italic]{idea}[/italic]\n")
    elif not idea:
        console.print()
        idea = typer.prompt("  What is your startup idea? (one sentence)")
        console.print()

    if not idea or not idea.strip():
        console.print("[red]Error:[/red] Idea cannot be empty.")
        raise typer.Exit(1)

    asyncio.run(_run_scan(idea.strip(), save, demo_mode=demo))


@app.command()
def briefing(
    date: str = typer.Option(
        ...,
        "--date", "-d",
        help="Date of the briefing to load (YYYY-MM-DD).",
    ),
) -> None:
    """
    Display a previously saved briefing by date.

    **Example:**

        recon briefing --date 2024-01-15
    """
    from recon.briefing import load_briefing

    content = load_briefing(date)
    if content is None:
        console.print(f"[red]No briefing found for {date}.[/red]")
        console.print(f"[dim]Run 'recon scan --save' to generate and save a briefing.[/dim]")
        raise typer.Exit(1)

    console.print(content)


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: bool = typer.Option(False, "--version", "-v", help="Show version."),
) -> None:
    """Reconnaissance — detect stealth competitive signals before they go public."""
    if version:
        console.print(f"reconnaissance {__version__}")
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        console.print(ctx.get_help())
