"""
Core data models shared across all phases.
Using dataclasses over Pydantic to avoid an extra dependency — we don't
need runtime validation since all data originates from our own scrapers.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional


@dataclass
class ThreatSignal:
    """
    Normalized competitive signal from any data source.

    The id is a deterministic SHA256 hash of (source + url), enabling
    idempotent state management across scans — same URL always maps to same
    signal, so we can diff week-over-week without a database.

    All score fields are normalized to [0, 1] before the composite is computed,
    which allows weights to be interpreted as plain percentages.
    """

    source: str                    # "github" | "hn" | "jobs"
    title: str
    url: str
    snippet: str                   # Truncated to SNIPPET_MAX_CHARS before embedding
    date: datetime
    author: Optional[str] = None

    # Computed scores — set by the scoring engine, not the scrapers
    similarity_score: float = 0.0
    recency_score: float = 0.0
    momentum_score: float = 0.0
    composite_score: float = 0.0
    threat_tier: str = "MONITOR"

    # Source-specific extras shown in the briefing but not used in scoring
    metadata: dict[str, Any] = field(default_factory=dict)

    # Diff flags set by state manager
    is_new: bool = False
    is_escalating: bool = False

    @property
    def id(self) -> str:
        """Deterministic identifier — stable across scans for the same URL."""
        raw = f"{self.source}:{self.url}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def embed_text(self) -> str:
        """
        Text fed into the embedding model.
        Title is prepended because it carries the highest signal density;
        the snippet provides semantic context but titles dominate for short texts.
        """
        return f"{self.title}. {self.snippet}"
