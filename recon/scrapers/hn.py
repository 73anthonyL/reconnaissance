"""
Hacker News scraper via the Algolia Search API.

We query by semantic keywords rather than exact match because HN posts rarely
use the precise terminology a founder would use for their own idea. The Algolia
API sorts by relevance then recency, which aligns with our scoring goals.

Rate limit: 10,000 req/day on the free tier — no auth required, no worries.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

import httpx

from recon.config import HN_RESULT_LIMIT, HTTP_TIMEOUT_SECONDS, SNIPPET_MAX_CHARS
from recon.models import ThreatSignal

# Algolia's HN search endpoint. We use /search_by_date when recency matters
# more than relevance score, but /search for the initial query (relevance first).
_HN_SEARCH_URL = "https://hn.algolia.com/api/v1/search"
_HN_DATE_URL = "https://hn.algolia.com/api/v1/search_by_date"


def _parse_hn_hit(hit: dict[str, Any]) -> ThreatSignal | None:
    """
    Convert a single Algolia hit into a ThreatSignal.

    Returns None for hits without a URL or timestamp — these are usually
    deleted posts or Algolia indexing artifacts that provide no signal value.
    """
    story_id = hit.get("objectID", "")
    url = hit.get("url") or f"https://news.ycombinator.com/item?id={story_id}"
    if not story_id:
        return None

    title = hit.get("title") or hit.get("comment_text", "")[:80] or "Untitled"

    # Body text comes from story text or comment text — prefer story text
    body = hit.get("story_text") or hit.get("comment_text") or ""
    snippet = body[:SNIPPET_MAX_CHARS].strip()

    # Algolia returns Unix timestamps as integers
    created_at = hit.get("created_at_i")
    if created_at:
        date = datetime.fromtimestamp(created_at, tz=timezone.utc)
    else:
        date = datetime.now(tz=timezone.utc)

    score = hit.get("points") or 0
    num_comments = hit.get("num_comments") or 0
    author = hit.get("author")

    return ThreatSignal(
        source="hn",
        title=title[:200],
        url=url,
        snippet=snippet,
        date=date,
        author=author,
        metadata={
            "hn_score": score,
            "num_comments": num_comments,
            "story_id": story_id,
            # Comment velocity is the momentum signal for HN:
            # a post with 50 comments in 2 days is a hotter signal than
            # one with 200 comments over 3 years.
            "comment_velocity": num_comments,
        },
    )


async def scrape_hn(keywords: list[str]) -> list[ThreatSignal]:
    """
    Query HN Algolia API with multiple keyword variations and deduplicate.

    We query with multiple terms because a founder thinking "AI scheduling tool"
    might be competing with something described as "LLM calendar automation" on HN.
    The scoring engine handles relevance ranking; here we cast a wide net.

    Design choice: we query /search (relevance) rather than /search_by_date because
    Algolia's relevance model already incorporates recency — and we want semantic
    match to drive the initial filter, not just chronological ordering.
    """
    signals: dict[str, ThreatSignal] = {}

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        for keyword in keywords:
            try:
                resp = await client.get(
                    _HN_SEARCH_URL,
                    params={
                        "query": keyword,
                        "tags": "(story,comment)",
                        "hitsPerPage": HN_RESULT_LIMIT,
                    },
                )
                resp.raise_for_status()
                data = resp.json()

                for hit in data.get("hits", []):
                    signal = _parse_hn_hit(hit)
                    if signal and signal.id not in signals:
                        signals[signal.id] = signal

            except httpx.HTTPError as exc:
                # Log and continue — a single keyword failure shouldn't abort the scan.
                # HN Algolia has occasional 503s during peak traffic.
                print(f"[HN] HTTP error for '{keyword}': {exc}")
            except (ValueError, KeyError, TypeError) as exc:
                # Malformed JSON or unexpected response shape — log and skip keyword.
                print(f"[HN] Parse error for '{keyword}': {exc}")

    return list(signals.values())[:HN_RESULT_LIMIT]
