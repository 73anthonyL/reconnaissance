"""
Synthetic job posting feed for competitive intelligence.

Why synthetic instead of scraping a real job board:
- Greenhouse/Lever/Ashby require auth tokens or aggressive scraping (ToS risk)
- LinkedIn's unofficial API was shut down; official API is enterprise-only
- The synthetic approach lets us demonstrate the full signal chain without
  API keys while keeping the schema production-ready — swapping in a real
  scraper is a one-function change (replace `generate_mock_jobs` with a real
  HTTP client, same return type).

Design of the synthetic data:
- 5 fictional competitor companies with distinct product angles on the same space
- Each company has a realistic funding stage implied by role mix
  (seed: 2-3 engineers; series-A: growth + sales + ML infra)
- Posting dates spread over 60 days to create varied recency scores
- Role descriptions are dense with domain keywords so the embedding model
  can compute meaningful similarity scores

"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any

from recon.config import JOBS_MOCK_COUNT, SNIPPET_MAX_CHARS
from recon.models import ThreatSignal


def _days_ago(n: int) -> datetime:
    return datetime.now(tz=timezone.utc) - timedelta(days=n)


# Realistic synthetic job postings. Each tuple: (company, role, days_ago, description)
# Companies cluster around "AI-native productivity" space as an example domain.
_MOCK_POSTINGS: list[tuple[str, str, int, str]] = [
    (
        "Meridian AI",
        "Founding ML Engineer",
        3,
        "Build the core recommendation engine for our AI-native project management platform. "
        "We use LLMs to automatically prioritize tasks and predict project delays. "
        "Experience with fine-tuning transformer models required.",
    ),
    (
        "Meridian AI",
        "Senior Backend Engineer",
        3,
        "Own the data pipeline that feeds real-time signals into our ML models. "
        "We're processing 10M user events/day across enterprise teams. "
        "Strong Python, Kafka, and vector database experience needed.",
    ),
    (
        "Meridian AI",
        "Head of Growth",
        5,
        "Drive PLG motion for our AI project intelligence platform. "
        "We've hit $200K ARR with no marketing — looking for someone to build "
        "the engine. Ideal: prior experience at Linear, Notion, or similar.",
    ),
    (
        "Cascade Systems",
        "AI Product Manager",
        8,
        "Define the roadmap for our intelligent workflow automation product. "
        "We're building AI agents that can autonomously manage engineering sprints "
        "and surface risks before they become blockers. 0→1 PM experience required.",
    ),
    (
        "Cascade Systems",
        "Staff Software Engineer",
        8,
        "Lead technical architecture for our agent orchestration layer. "
        "We're building multi-agent systems that coordinate across Jira, GitHub, "
        "and Slack to give engineering leads real-time situational awareness.",
    ),
    (
        "Nexus Intelligence",
        "ML Research Engineer",
        14,
        "Research and deploy novel approaches to competitive intelligence extraction "
        "from unstructured data. We analyze job postings, GitHub activity, and public "
        "signals to give founders an early-warning system. PhD in NLP preferred.",
    ),
    (
        "Nexus Intelligence",
        "Founding Engineer",
        14,
        "First engineering hire at a stealth YC company building competitive intelligence "
        "tooling for B2B SaaS founders. We use embeddings, graph analysis, and LLMs "
        "to surface signals before they're public knowledge.",
    ),
    (
        "Parallax Labs",
        "Senior Data Engineer",
        21,
        "Build the data infrastructure for our market intelligence platform. "
        "We aggregate signals from 50+ data sources and need someone who can "
        "scale our ingestion pipeline from 1M to 1B events/day.",
    ),
    (
        "Parallax Labs",
        "Enterprise Sales Lead",
        21,
        "Own the enterprise sales motion for our B2B intelligence platform. "
        "Current customers are Fortune 500 strategy teams and VC firms. "
        "We're expanding into the founder and early-stage startup segment.",
    ),
    (
        "Parallax Labs",
        "Product Designer",
        25,
        "Design the intelligence briefing experience for our competitive monitoring product. "
        "We surface early market signals to founders — the UI must make complex "
        "signal data feel actionable, not overwhelming.",
    ),
    (
        "Vanta Insights",
        "NLP Engineer",
        31,
        "Join our team building LLM-powered market analysis tools. "
        "We help VCs and founders identify emerging technology trends by analyzing "
        "GitHub commit patterns, patent filings, and academic paper velocity.",
    ),
    (
        "Vanta Insights",
        "Growth Marketing Manager",
        35,
        "Lead demand generation for our AI market intelligence platform. "
        "Target audience: seed-stage founders, solo GPs, and corporate strategy teams. "
        "Content marketing + SEO focus, with some paid experiments.",
    ),
    (
        "Helios Analytics",
        "Founding Engineer (Infra)",
        42,
        "Build the core data platform for a stealth analytics startup. "
        "We're using real-time public data signals to predict market movements "
        "before they're reflected in traditional data sources.",
    ),
    (
        "Helios Analytics",
        "Lead ML Engineer",
        45,
        "Own our prediction models that identify early-stage market trends. "
        "We process GitHub activity, developer forum discussions, and hiring signals "
        "to give our customers a 3-6 month visibility advantage.",
    ),
    (
        "Helios Analytics",
        "VP of Engineering",
        50,
        "Scale our engineering team from 4 to 12 in the next 12 months. "
        "We're post-seed, growing 40% month-over-month, and need a technical leader "
        "who can build a world-class ML infrastructure team.",
    ),
]


def _compute_hiring_rate(company: str, postings: list[tuple]) -> float:
    """
    Jobs posted per week for this company, using the date spread of postings.

    This is the momentum signal for job postings: a company posting 3 roles
    in 5 days is in a very different mode than one posting 3 roles over 6 weeks.
    We use the range between earliest and latest posting date as the denominator.
    """
    company_posts = [p for p in postings if p[0] == company]
    if len(company_posts) <= 1:
        return float(len(company_posts))

    dates = sorted(p[2] for p in company_posts)
    date_range_days = max(1, dates[-1] - dates[0])
    weeks = date_range_days / 7
    return round(len(company_posts) / weeks, 2)


async def scrape_jobs(keywords: list[str]) -> list[ThreatSignal]:
    """
    Return the synthetic job posting feed as ThreatSignals.

    The function is async to match the interface of the other scrapers,
    even though it doesn't make HTTP requests. This allows it to be called
    with asyncio.gather() alongside the real scrapers without special-casing.

    In production, this function would be replaced with an HTTP client that
    queries Greenhouse/Lever APIs or a job aggregator. The return type and
    ThreatSignal schema remain identical.

    NOTE: We return all postings regardless of keyword filtering — the
    scoring engine handles relevance ranking via semantic similarity.
    Filtering here would discard signals that are semantically related
    but don't share keywords with the idea string.
    """
    # Precompute hiring rates for all companies
    company_rates: dict[str, float] = {}
    for company in {p[0] for p in _MOCK_POSTINGS}:
        company_rates[company] = _compute_hiring_rate(company, _MOCK_POSTINGS)

    signals: list[ThreatSignal] = []
    for company, role, days_ago, description in _MOCK_POSTINGS[:JOBS_MOCK_COUNT]:
        post_date = _days_ago(days_ago)
        url = (
            f"https://jobs.example.com/{company.lower().replace(' ', '-')}"
            f"/{role.lower().replace(' ', '-')}-{days_ago}"
        )
        snippet = description[:SNIPPET_MAX_CHARS]

        signal = ThreatSignal(
            source="jobs",
            title=f"{company} — {role}",
            url=url,
            snippet=snippet,
            date=post_date,
            author=company,
            metadata={
                "company": company,
                "role": role,
                "hiring_rate": company_rates[company],
                # Total open roles is a proxy for company stage/momentum
                "total_open_roles": len([p for p in _MOCK_POSTINGS if p[0] == company]),
            },
        )
        signals.append(signal)

    return signals
