"""
Signal scoring engine — Phase 2.

Takes raw ThreatSignals and computes a composite threat score (0-100) for each.

Architecture note: we load the embedding model once at module level rather than
per-call to avoid the ~2s model loading overhead on every score call. The model
is ~90MB and fits comfortably in memory for a CLI tool.

Weight rationale (see also config.py):
  - Similarity (0.5): semantic match is the primary filter. Without it, a viral
    GitHub repo about something completely unrelated would score high on momentum
    alone. Similarity gates the other signals.
  - Momentum (0.3): velocity is the "stealth" detector. A 2-week-old repo with
    high star velocity is more threatening than a 2-year-old repo with 10x the
    total stars. Same logic for HN comment rate and hiring pace.
  - Recency (0.2): recent signals matter more, but similarity already captures
    "is this in my space?" — recency is a modifier, not the primary signal.

Decision fork: considered weighting similarity higher (0.6/0.25/0.15) but this
would cause high-similarity old signals to outrank recent lower-similarity ones.
The current weights mean a 6-month-old perfect-match (sim=1.0) gets roughly the
same composite as a 2-week-old good-match (sim=0.7) with strong momentum. That
feels right for an early-warning system.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Optional

from recon.config import (
    EMBEDDING_MODEL,
    RECENCY_HALF_LIFE_DAYS,
    TIER_CRITICAL_THRESHOLD,
    TIER_ELEVATED_THRESHOLD,
    WEIGHT_MOMENTUM,
    WEIGHT_RECENCY,
    WEIGHT_SIMILARITY,
)
from recon.models import ThreatSignal

# Lazy import so the module loads fast; model is loaded on first score call.
_model = None


def _get_model():
    """
    Load the sentence-transformer model, caching it in the module-level variable.

    We use lazy loading so `import recon.scoring` doesn't trigger a 2-second
    model load when the CLI starts up — only when we actually need to score.
    """
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(EMBEDDING_MODEL)
    return _model


def compute_similarity_scores(
    idea: str,
    signals: list[ThreatSignal],
) -> list[float]:
    """
    Compute cosine similarity between the startup idea and each signal.

    Batch-encodes all signals in a single model call for efficiency — encoding
    one at a time would be N times slower with the same total compute.

    Returns scores in the same order as the input signals list.
    """
    if not signals:
        return []

    model = _get_model()
    texts = [s.embed_text() for s in signals]
    all_texts = [idea] + texts

    # encode() returns a numpy array of shape (N, embedding_dim)
    embeddings = model.encode(all_texts, convert_to_numpy=True, show_progress_bar=False)

    idea_vec = embeddings[0]
    signal_vecs = embeddings[1:]

    # Cosine similarity: dot(a, b) / (|a| * |b|)
    # sentence-transformers normalizes embeddings by default, so |a| = |b| = 1
    # and cosine_sim = dot(a, b). We clip to [0, 1] to handle floating point edge cases.
    idea_norm = idea_vec / (math.sqrt(sum(x * x for x in idea_vec)) + 1e-9)

    scores = []
    for vec in signal_vecs:
        vec_norm = vec / (math.sqrt(sum(x * x for x in vec)) + 1e-9)
        dot = float(sum(a * b for a, b in zip(idea_norm, vec_norm)))
        scores.append(max(0.0, min(1.0, dot)))

    return scores


def compute_recency_score(signal_date: datetime) -> float:
    """
    Exponential decay score based on signal age.

    Formula: score = 2^(-age_days / half_life)

    At age=0:               score = 1.0 (brand new signal)
    At age=half_life (30d): score = 0.5
    At age=60d:             score = 0.25
    At age=90d:             score = 0.125
    At age=120d:            score ≈ 0.06

    We use 2^(-t/T) rather than e^(-λt) because the half-life parameter is
    more intuitive to reason about and tune than a decay constant λ.
    """
    now = datetime.now(tz=timezone.utc)
    if signal_date.tzinfo is None:
        signal_date = signal_date.replace(tzinfo=timezone.utc)

    age_days = max(0, (now - signal_date).days)
    score = 2 ** (-age_days / RECENCY_HALF_LIFE_DAYS)
    return min(1.0, score)


def compute_momentum_score(signal: ThreatSignal) -> float:
    """
    Normalized momentum score based on source-specific velocity metric.

    Each source has a different velocity unit:
    - GitHub: stars/day (star velocity)
    - HN: comments (raw count as proxy for engagement velocity)
    - Jobs: hiring rate (jobs/week at the same company)

    Normalization: we use a sigmoid-like function (x / (x + k)) that maps
    [0, ∞) → [0, 1), where k is a "saturation constant" chosen per source.
    This is better than max-normalization because:
    1. We don't know the maximum velocity in advance
    2. Extreme outliers don't compress all other scores toward zero
    3. k can be tuned per source based on domain knowledge of "what's fast"

    Saturation constants (k values) explained in config comments.
    """
    metadata = signal.metadata

    if signal.source == "github":
        # k=5: a repo with 5 stars/day saturates at 0.5. At 20 stars/day → 0.8.
        # GitHub repos rarely sustain >50 stars/day without going viral.
        velocity = metadata.get("star_velocity", 0.0)
        k = 5.0
        return velocity / (velocity + k)

    elif signal.source == "hn":
        # k=30: a post with 30 comments saturates at 0.5.
        # Most HN discussion threads plateau under 200 comments.
        comments = metadata.get("num_comments", 0)
        k = 30.0
        return comments / (comments + k)

    elif signal.source == "jobs":
        # k=1.5: a company posting 1.5 jobs/week saturates at 0.5.
        # A seed-stage company posting 3+ jobs/week is in serious hiring mode.
        rate = metadata.get("hiring_rate", 0.0)
        k = 1.5
        return rate / (rate + k)

    return 0.0


def assign_threat_tier(composite_score: float) -> str:
    """Map composite score to threat tier string."""
    if composite_score >= TIER_CRITICAL_THRESHOLD:
        return "CRITICAL"
    elif composite_score >= TIER_ELEVATED_THRESHOLD:
        return "ELEVATED"
    return "MONITOR"


def score_signals(idea: str, signals: list[ThreatSignal]) -> list[ThreatSignal]:
    """
    Score all signals against the startup idea and return them sorted by threat.

    This is the main entry point for Phase 2. It mutates the composite_score,
    similarity_score, recency_score, momentum_score, and threat_tier fields
    on each signal in-place, then returns the list sorted by composite_score
    descending.

    We mutate in-place rather than creating new objects because these fields
    are explicitly "computed by scoring engine, not scrapers" — the dataclass
    models this with defaults of 0.0.
    """
    if not signals:
        return []

    # Batch compute similarity scores (one model forward pass for all signals)
    similarity_scores = compute_similarity_scores(idea, signals)

    for signal, sim_score in zip(signals, similarity_scores):
        recency = compute_recency_score(signal.date)
        momentum = compute_momentum_score(signal)

        signal.similarity_score = round(sim_score, 4)
        signal.recency_score = round(recency, 4)
        signal.momentum_score = round(momentum, 4)

        composite = 100 * (
            WEIGHT_SIMILARITY * sim_score
            + WEIGHT_RECENCY * recency
            + WEIGHT_MOMENTUM * momentum
        )
        signal.composite_score = round(composite, 2)
        signal.threat_tier = assign_threat_tier(signal.composite_score)

    return sorted(signals, key=lambda s: s.composite_score, reverse=True)
