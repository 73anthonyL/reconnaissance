"""
Threat briefing generator — Phase 3.

Takes scored + annotated signals and produces:
  a) Rich terminal output (tables, color-coded tiers)
  b) Markdown file saved to ./briefings/YYYY-MM-DD.md

Design choices:
- "Window of Opportunity" is computed from signal density and momentum, not
  from a trained model. This is intentional: a formula is transparent and
  explainable to a skeptical founder. A black-box prediction would erode trust.
- "Stealth Competitors" are identified by clustering signals by author/company.
  A single entity appearing across multiple sources is a much stronger signal
  than multiple single-source signals from different actors.
- Strategic recommendations are rule-based rather than LLM-generated. This
  keeps the tool usable without any API key and keeps recommendations
  consistent and auditable.
"""

from __future__ import annotations

import os
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich import box

from recon.config import (
    BRIEFING_TOP_COMPETITORS,
    BRIEFING_TOP_N,
    TIER_CRITICAL_THRESHOLD,
    TIER_ELEVATED_THRESHOLD,
    WINDOW_MAX_MONTHS,
    WINDOW_PENALTY_CRITICAL_MONTHS,
    WINDOW_PENALTY_ELEVATED_MONTHS,
)
from recon.models import ThreatSignal

_BRIEFINGS_DIR = Path("briefings")

# Tier colors for Rich rendering
_TIER_COLOR = {
    "CRITICAL": "bold red",
    "ELEVATED": "bold yellow",
    "MONITOR": "dim cyan",
}

_TIER_EMOJI = {
    "CRITICAL": "[red]■[/red]",
    "ELEVATED": "[yellow]▲[/yellow]",
    "MONITOR": "[cyan]●[/cyan]",
}


def _compute_window_of_opportunity(signals: list[ThreatSignal]) -> dict[str, Any]:
    """
    Estimate months before this market becomes crowded.

    Formula:
      base = WINDOW_MAX_MONTHS
      penalty_per_critical = 4 months (direct, fast-moving threat)
      penalty_per_elevated = 2 months (emerging but not immediate)
      momentum_multiplier = average composite score of top 5 signals / 100

    Rationale: we're not predicting the future, we're giving the founder a
    calibrated gut-check. A market with 3 CRITICAL signals + high momentum
    signals the window is closing fast. The formula is intentionally simple
    so founders can understand and argue with it.
    """
    critical = [s for s in signals if s.threat_tier == "CRITICAL"]
    elevated = [s for s in signals if s.threat_tier == "ELEVATED"]

    base = float(WINDOW_MAX_MONTHS)
    penalty = len(critical) * WINDOW_PENALTY_CRITICAL_MONTHS + len(elevated) * WINDOW_PENALTY_ELEVATED_MONTHS

    top5 = signals[:5] if len(signals) >= 5 else signals
    avg_momentum = sum(s.momentum_score for s in top5) / len(top5) if top5 else 0.0

    # High momentum compresses the window further
    momentum_compression = 1.0 - (avg_momentum * 0.3)
    months = max(1, (base - penalty) * momentum_compression)

    urgency = "CLOSING FAST" if months <= 6 else "MODERATE" if months <= 12 else "OPEN"

    return {
        "months": round(months, 1),
        "urgency": urgency,
        "critical_count": len(critical),
        "elevated_count": len(elevated),
    }


def _identify_stealth_competitors(signals: list[ThreatSignal]) -> list[dict[str, Any]]:
    """
    Cluster signals by author/company to find actors appearing across multiple sources.

    An actor appearing in GitHub + HN + jobs is a 3x stronger signal than
    three separate actors each appearing once. We score competitors by:
    - Sum of composite scores across all their signals
    - Number of distinct sources they appear in (cross-source corroboration)
    """
    by_actor: dict[str, list[ThreatSignal]] = defaultdict(list)

    for signal in signals:
        actor = signal.author or "Unknown"
        # Normalize company names from job postings
        if signal.source == "jobs":
            actor = signal.metadata.get("company", actor)
        by_actor[actor].append(signal)

    competitors = []
    for actor, actor_signals in by_actor.items():
        if actor == "Unknown":
            continue

        sources = {s.source for s in actor_signals}
        total_score = sum(s.composite_score for s in actor_signals)
        top_signal = max(actor_signals, key=lambda s: s.composite_score)
        evidence = [
            f"{s.source.upper()}: {s.title[:60]}"
            for s in sorted(actor_signals, key=lambda s: s.composite_score, reverse=True)[:3]
        ]

        competitors.append({
            "actor": actor,
            "total_score": round(total_score, 1),
            "source_count": len(sources),
            "sources": sources,
            "top_signal": top_signal,
            "evidence": evidence,
            "signals": actor_signals,
        })

    return sorted(competitors, key=lambda c: (c["source_count"], c["total_score"]), reverse=True)[
        :BRIEFING_TOP_COMPETITORS
    ]


def _tier_recommendation(tier: str, window: dict) -> str:
    """
    Rule-based strategic recommendation per threat tier.

    We use rules rather than LLM generation to keep the tool offline-capable
    and to make recommendations auditable. A founder can disagree with a rule
    and that's healthy; disagreeing with an opaque model output is frustrating.
    """
    months = window["months"]

    if tier == "CRITICAL":
        if months <= 3:
            return (
                "Move to launch NOW. Compress your timeline by cutting scope — "
                "a shipped MVP beats a perfect product 3 months from now. "
                "Focus on your single strongest differentiator."
            )
        return (
            "Accelerate your roadmap. Start customer conversations this week to "
            "lock in early adopters before competitors reach them. "
            "Consider a closed beta or waitlist to stake your position."
        )
    elif tier == "ELEVATED":
        return (
            "Increase scan frequency to weekly. Identify the 1-2 features that "
            "would make switching costs prohibitive for your target customers. "
            "Consider publishing a thought leadership piece to own the narrative."
        )
    else:
        return (
            "Maintain awareness but don't panic. Use this window to nail "
            "distribution before the space heats up. Talk to 10 target customers "
            "this month to validate your differentiation hypothesis."
        )


def generate_briefing(
    idea: str,
    signals: list[ThreatSignal],
    save: bool = False,
) -> str:
    """
    Generate terminal output and optionally save a markdown briefing.

    Returns the markdown content as a string (used both for file saving
    and for the --save flag path).
    """
    console = Console()
    top_signals = signals[:BRIEFING_TOP_N]
    window = _compute_window_of_opportunity(signals)
    competitors = _identify_stealth_competitors(signals)
    today = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")

    # ── Terminal output ────────────────────────────────────────────────────────

    console.print()
    console.rule("[bold]RECONNAISSANCE BRIEFING[/bold]")
    console.print(f"  [dim]Idea:[/dim] {idea}")
    console.print(f"  [dim]Date:[/dim] {today}")
    console.print()

    # Window of Opportunity panel
    urgency_color = {
        "CLOSING FAST": "red",
        "MODERATE": "yellow",
        "OPEN": "green",
    }.get(window["urgency"], "white")

    console.print(
        Panel(
            f"[bold]{window['months']} months[/bold]  "
            f"[{urgency_color}]● {window['urgency']}[/{urgency_color}]\n"
            f"{window['critical_count']} CRITICAL  {window['elevated_count']} ELEVATED signals detected",
            title="[bold]⏱  Window of Opportunity[/bold]",
            border_style=urgency_color,
            expand=False,
        )
    )
    console.print()

    # Stealth Competitors section
    if competitors:
        console.print("[bold]Top Stealth Competitors[/bold]")
        console.print()
        for i, comp in enumerate(competitors, 1):
            sources_str = " + ".join(sorted(comp["sources"])).upper()
            console.print(
                f"  [bold]{i}. {comp['actor']}[/bold]  "
                f"[dim](score: {comp['total_score']:.0f} | sources: {sources_str})[/dim]"
            )
            for ev in comp["evidence"]:
                console.print(f"     [dim]→[/dim] {ev}")
            console.print()

    # Main signals table
    table = Table(
        title="Threat Signals",
        box=box.ROUNDED,
        show_header=True,
        header_style="bold",
        expand=True,
    )
    table.add_column("Tier", min_width=10, no_wrap=True)
    table.add_column("Src", min_width=6, no_wrap=True)
    table.add_column("Title", ratio=1, no_wrap=True, overflow="ellipsis")
    table.add_column("Score", min_width=6, justify="right", no_wrap=True)
    table.add_column("Flags", min_width=12, no_wrap=True)

    for signal in top_signals:
        tier_display = Text(signal.threat_tier, style=_TIER_COLOR[signal.threat_tier])
        flags = []
        if signal.is_new:
            flags.append("[green]NEW[/green]")
        if signal.is_escalating:
            flags.append("[yellow]↑RISE[/yellow]")

        table.add_row(
            tier_display,
            signal.source.upper(),
            signal.title[:40],
            f"{signal.composite_score:.0f}",
            " ".join(flags) if flags else "[dim]—[/dim]",
        )

    console.print(table)
    console.print()

    # Strategic Recommendations
    console.print("[bold]Strategic Recommendations[/bold]")
    console.print()
    for tier in ["CRITICAL", "ELEVATED", "MONITOR"]:
        tier_signals = [s for s in top_signals if s.threat_tier == tier]
        if tier_signals:
            rec = _tier_recommendation(tier, window)
            console.print(f"  {_TIER_EMOJI[tier]} [bold]{tier}[/bold]")
            console.print(f"     {rec}")
            console.print()

    console.rule()
    console.print()

    # ── Markdown output ───────────────────────────────────────────────────────

    md_lines = [
        f"# Reconnaissance Briefing — {today}",
        f"",
        f"**Idea monitored:** {idea}",
        f"",
        f"---",
        f"",
        f"## Window of Opportunity",
        f"",
        f"**{window['months']} months** — {window['urgency']}",
        f"",
        f"- {window['critical_count']} CRITICAL signals",
        f"- {window['elevated_count']} ELEVATED signals",
        f"",
        f"---",
        f"",
        f"## Top Stealth Competitors",
        f"",
    ]

    for i, comp in enumerate(competitors, 1):
        sources_str = " + ".join(sorted(comp["sources"])).upper()
        md_lines.append(f"### {i}. {comp['actor']}")
        md_lines.append(f"")
        md_lines.append(f"**Score:** {comp['total_score']:.0f} | **Sources:** {sources_str}")
        md_lines.append(f"")
        md_lines.append(f"**Evidence chain:**")
        for ev in comp["evidence"]:
            md_lines.append(f"- {ev}")
        md_lines.append(f"")

    md_lines += [
        f"---",
        f"",
        f"## Threat Signals",
        f"",
        f"| Tier | Source | Title | Score | Flags |",
        f"|------|--------|-------|-------|-------|",
    ]

    for signal in top_signals:
        flags = []
        if signal.is_new:
            flags.append("NEW")
        if signal.is_escalating:
            flags.append("ESCALATING")
        flags_str = ", ".join(flags) if flags else "—"
        md_lines.append(
            f"| {signal.threat_tier} | {signal.source.upper()} "
            f"| [{signal.title[:60]}]({signal.url}) "
            f"| {signal.composite_score:.0f} | {flags_str} |"
        )

    md_lines += [
        f"",
        f"---",
        f"",
        f"## Strategic Recommendations",
        f"",
    ]

    for tier in ["CRITICAL", "ELEVATED", "MONITOR"]:
        tier_signals = [s for s in top_signals if s.threat_tier == tier]
        if tier_signals:
            rec = _tier_recommendation(tier, window)
            md_lines.append(f"### {tier}")
            md_lines.append(f"")
            md_lines.append(rec)
            md_lines.append(f"")

    md_content = "\n".join(md_lines)

    if save:
        _BRIEFINGS_DIR.mkdir(exist_ok=True)
        output_path = _BRIEFINGS_DIR / f"{today}.md"
        output_path.write_text(md_content)
        console.print(f"[dim]Briefing saved to {output_path}[/dim]")
        console.print()

    return md_content


def load_briefing(date_str: str) -> str | None:
    """Load a previously saved briefing by date string (YYYY-MM-DD)."""
    path = _BRIEFINGS_DIR / f"{date_str}.md"
    if path.exists():
        return path.read_text()
    return None
