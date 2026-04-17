"""
GitHub repository scraper using the unauthenticated Search API.

Key design choices:
1. We filter on repos created in the last GITHUB_REPO_AGE_DAYS (90) days —
   older repos are known competition or irrelevant, not stealth signals.
2. Star velocity (stars / days_since_creation) is the momentum signal.
   A 2-week-old repo with 200 stars has velocity = 14.3 stars/day.
   A 2-year-old repo with 5000 stars has velocity = 6.8 stars/day.
   The first is the stealth threat; the second is the known competitor.
3. We fetch README excerpts to give the embedding model richer text than
   just the repo name. README quality varies wildly, so we truncate safely.

Rate limiting: unauthenticated API = 10 req/min = 1 req/6 seconds.
We use GITHUB_REQUEST_DELAY_SECONDS = 7 to stay safely under this limit.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

import httpx

from recon.config import (
    GITHUB_REPO_AGE_DAYS,
    GITHUB_REQUEST_DELAY_SECONDS,
    GITHUB_RESULT_LIMIT,
    HTTP_TIMEOUT_SECONDS,
    SNIPPET_MAX_CHARS,
)
from recon.models import ThreatSignal

_GITHUB_SEARCH_URL = "https://api.github.com/search/repositories"
_GITHUB_README_URL = "https://api.github.com/repos/{owner}/{repo}/readme"

_HEADERS = {
    "Accept": "application/vnd.github.v3+json",
    # Identifying ourselves as a legitimate client reduces chance of
    # preemptive rate-limiting from GitHub's abuse detection.
    "User-Agent": "reconnaissance-founder-tool/0.1",
}

_README_HEADERS = {
    **_HEADERS,
    # Request README as plain text rather than base64-encoded JSON.
    "Accept": "application/vnd.github.raw",
}


def _compute_star_velocity(stars: int, created_at: str) -> float:
    """
    Stars per day since repo creation.

    This is the core momentum signal for GitHub. A minimum of 1 day is
    used to avoid division-by-zero on same-day creations, and to prevent
    a repo created today with 0 stars from appearing as high-velocity.
    """
    try:
        created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        days_old = max(1, (datetime.now(tz=timezone.utc) - created).days)
        return round(stars / days_old, 2)
    except (ValueError, TypeError):
        return 0.0


def _parse_repo(repo: dict[str, Any], readme_excerpt: str = "") -> ThreatSignal:
    """Convert a GitHub API repo object into a ThreatSignal."""
    name = repo.get("full_name", "unknown/unknown")
    description = repo.get("description") or ""
    stars = repo.get("stargazers_count", 0)
    created_at = repo.get("created_at", "")
    language = repo.get("language") or "unknown"

    # Prefer README over description for embedding — READMEs reveal intent
    # in prose form that descriptions (limited to 350 chars by GitHub) don't.
    raw_snippet = readme_excerpt if readme_excerpt else description
    snippet = raw_snippet[:SNIPPET_MAX_CHARS].strip()

    date = datetime.now(tz=timezone.utc)
    if created_at:
        try:
            date = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        except ValueError:
            pass

    velocity = _compute_star_velocity(stars, created_at)

    return ThreatSignal(
        source="github",
        title=f"{name}: {description[:100]}" if description else name,
        url=repo.get("html_url", f"https://github.com/{name}"),
        snippet=snippet,
        date=date,
        author=repo.get("owner", {}).get("login"),
        metadata={
            "stars": stars,
            "star_velocity": velocity,
            "language": language,
            "forks": repo.get("forks_count", 0),
            "open_issues": repo.get("open_issues_count", 0),
        },
    )


async def _fetch_readme(client: httpx.AsyncClient, full_name: str) -> str:
    """
    Fetch raw README text for a repository.

    Returns empty string on any failure — README is enhancement, not requirement.
    The unauthenticated API rate limit applies here too, so callers must throttle.
    """
    owner, repo = full_name.split("/", 1)
    try:
        url = _GITHUB_README_URL.format(owner=owner, repo=repo)
        resp = await client.get(url, headers=_README_HEADERS, timeout=HTTP_TIMEOUT_SECONDS)
        if resp.status_code == 200:
            return resp.text[:800]  # Enough for embedding context
        return ""
    except httpx.HTTPError as exc:
        print(f"[GitHub] README fetch failed for {full_name}: {exc}")
        return ""


def _build_search_query(keywords: list[str], days: int) -> str:
    """
    Build a GitHub search query string.

    Date filtering uses GitHub's `created:` qualifier. We join keywords with OR
    to cast a wider net — the scoring engine handles relevance ranking.
    GitHub search doesn't support complex boolean expressions, so we keep it simple.
    """
    from datetime import timedelta
    cutoff = (datetime.now(tz=timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    keyword_part = " OR ".join(keywords[:3])  # GitHub limits query complexity
    return f"({keyword_part}) created:>{cutoff}"


async def scrape_github(keywords: list[str]) -> list[ThreatSignal]:
    """
    Search GitHub for recently-created repositories matching the keyword set.

    We fetch READMEs for the top results to give the embedding model richer text.
    The delay between requests is mandatory to avoid 429 errors on the
    unauthenticated API (10 req/min). We handle 403/429 gracefully and return
    whatever we've collected so far rather than crashing the scan.
    """
    signals: list[ThreatSignal] = []
    query = _build_search_query(keywords, GITHUB_REPO_AGE_DAYS)

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        try:
            resp = await client.get(
                _GITHUB_SEARCH_URL,
                headers=_HEADERS,
                params={
                    "q": query,
                    "sort": "stars",
                    "order": "desc",
                    "per_page": GITHUB_RESULT_LIMIT,
                },
            )

            if resp.status_code == 403:
                # Rate limited — return empty list with a clear message.
                # The scan will still work with HN + jobs data.
                print("[GitHub] Rate limited (403). Returning empty results.")
                print("[GitHub] Run with auth token for higher limits: set GITHUB_TOKEN env var")
                return []

            resp.raise_for_status()
            repos = resp.json().get("items", [])

        except httpx.HTTPError as exc:
            print(f"[GitHub] HTTP error during search: {exc}")
            return []

        # Fetch READMEs for top repos — throttled to respect rate limits
        for repo in repos[:GITHUB_RESULT_LIMIT]:
            readme = ""
            full_name = repo.get("full_name", "")
            if full_name:
                await asyncio.sleep(GITHUB_REQUEST_DELAY_SECONDS)
                readme = await _fetch_readme(client, full_name)

            signal = _parse_repo(repo, readme)
            signals.append(signal)

    return signals
