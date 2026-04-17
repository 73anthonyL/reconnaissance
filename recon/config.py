"""
Named constants for all weights, thresholds, and limits.
Every value here has an inline comment explaining the reasoning.
Changing a number here changes behavior everywhere — no magic numbers in the codebase.
"""

# ── Embedding model ────────────────────────────────────────────────────────────
# all-MiniLM-L6-v2: 384-dim, 22M params, CPU-friendly (~50ms/sentence).
# Chosen over all-mpnet-base-v2 (better accuracy but 4x slower) because CLI
# latency matters more than marginal accuracy gains for this use case.
EMBEDDING_MODEL = "all-MiniLM-L6-v2"

# Snippet length fed into the embedding model. Quality plateaus around 200
# tokens for MiniLM; longer text adds latency with diminishing returns.
SNIPPET_MAX_CHARS = 200

# ── Scoring weights (must sum to 1.0) ─────────────────────────────────────────
# Semantic similarity is the primary gate — without it, high-momentum but
# irrelevant signals (viral GitHub repos, trending HN posts) dominate.
WEIGHT_SIMILARITY = 0.50

# Momentum (velocity) is the stealth signal: a slow-growing 2-year-old project
# is known competition; a fast-growing 2-week-old project is the threat.
WEIGHT_MOMENTUM = 0.30

# Recency matters but a 3-month-old signal with 0.9 similarity is still relevant.
# Lower weight than momentum because momentum already encodes "recent and fast".
WEIGHT_RECENCY = 0.20

_WEIGHT_SUM = WEIGHT_SIMILARITY + WEIGHT_MOMENTUM + WEIGHT_RECENCY
assert abs(_WEIGHT_SUM - 1.0) < 1e-9, f"Weights must sum to 1.0, got {_WEIGHT_SUM}"

# ── Recency decay ──────────────────────────────────────────────────────────────
# Half-life of 30 days means a signal from 30 days ago has recency_score = 0.5.
# 60 days = 0.25, 90 days = 0.125. Signals older than ~120 days are near-zero.
# 30 days chosen because competitive landscape shifts at roughly monthly cadence.
RECENCY_HALF_LIFE_DAYS = 30

# ── Threat tiers ───────────────────────────────────────────────────────────────
# CRITICAL: composite ≥ 70 → this is a direct, fast-moving threat. Act now.
# ELEVATED: composite ≥ 40 → worth tracking weekly, not necessarily actionable yet.
# MONITOR:  composite < 40 → ambient awareness; don't lose sleep.
TIER_CRITICAL_THRESHOLD = 70
TIER_ELEVATED_THRESHOLD = 40

# ── State management ──────────────────────────────────────────────────────────
# Score increase above this threshold flags a known signal as "escalating".
# 10 points is ~14% of the 0-100 range — meaningful movement, not noise.
ESCALATION_THRESHOLD = 10.0

# ── Scraper limits ────────────────────────────────────────────────────────────
# HN Algolia returns up to 1000 results; we take 20 for scoring performance.
# More results → diminishing returns on signal quality, growing embedding cost.
HN_RESULT_LIMIT = 20

# GitHub repos created in the last N days. 90 days captures early prototypes
# while excluding repos too immature to have any momentum signal.
GITHUB_REPO_AGE_DAYS = 90
GITHUB_RESULT_LIMIT = 20

# Synthetic job postings per mock feed. 15 gives enough variety to demonstrate
# clustering behavior (multiple roles at the same company → higher hiring rate).
JOBS_MOCK_COUNT = 15

# ── Briefing ──────────────────────────────────────────────────────────────────
# Top N signals to include in the briefing. 10 keeps the briefing scannable;
# a founder reading on their phone can absorb 10 signals but not 50.
BRIEFING_TOP_N = 10

# "Stealth competitors" section shows the top N companies/actors with multiple
# corroborating signals. 3 is the right number for actionable focus.
BRIEFING_TOP_COMPETITORS = 3

# Window of opportunity is estimated in months. Cap at 24 — beyond that,
# the signal density is too low to be meaningful.
WINDOW_MAX_MONTHS = 24

# ── HTTP ──────────────────────────────────────────────────────────────────────
# Timeout for all external HTTP requests. 10s is generous; HN/GitHub APIs
# respond in <2s under normal conditions.
HTTP_TIMEOUT_SECONDS = 10

# Delay between GitHub API requests to stay within 10 req/min unauthenticated.
# 7 seconds per request = ~8.5 req/min, safely under the limit.
GITHUB_REQUEST_DELAY_SECONDS = 7
