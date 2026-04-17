"""
Keyword expansion from a natural-language idea string.

We extract 3-5 keyword phrases from the idea to use as search queries across
scrapers. Simple heuristic extraction (no LLM required) — we split on common
stop words and take noun phrases.

Design: kept intentionally simple because the embedding model handles semantic
similarity. Keywords are just used to seed the search APIs — broad is better
than precise here. The scoring engine, not the search API, does the filtering.
"""

from __future__ import annotations

_STOP_WORDS = {
    "a", "an", "the", "for", "and", "or", "but", "in", "on", "at",
    "to", "of", "with", "that", "this", "is", "are", "was", "be",
    "as", "by", "it", "we", "our", "your", "their", "which", "who",
    "can", "will", "help", "using", "use", "like", "make", "build",
    "platform", "tool", "app", "software", "system", "solution",
}


def extract_keywords(idea: str) -> list[str]:
    """
    Extract 3-5 search keyword phrases from a startup idea string.

    Returns the full idea string as the first query (catches exact matches),
    then adds 2-4 shorter keyword phrases extracted from it.

    The full idea as query #1 is the most semantically precise search.
    Extracted fragments cast a wider net for related discussions that don't
    use the exact same terminology.
    """
    # Full idea is query #1 — best semantic match for HN search
    queries = [idea]

    # Extract individual meaningful words (2+ chars, not stop words)
    words = [
        w.strip(".,!?;:\"'()[]").lower()
        for w in idea.split()
        if len(w) >= 3 and w.lower().strip(".,!?;:\"'()[]") not in _STOP_WORDS
    ]

    # Add bigrams (two-word phrases) — these often match technical jargon better
    # than individual words. "vector search" beats "vector" and "search" separately.
    bigrams = [f"{words[i]} {words[i+1]}" for i in range(len(words) - 1)]

    # Prefer bigrams over unigrams; fall back to unigrams if too few bigrams
    keyword_candidates = bigrams + words
    seen: set[str] = {idea.lower()}

    for candidate in keyword_candidates:
        if candidate not in seen and len(queries) < 5:
            queries.append(candidate)
            seen.add(candidate)

    return queries[:5]
