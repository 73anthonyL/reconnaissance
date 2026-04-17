# Reconnaissance — Architecture Decision Record

*Written before any code. These decisions constrain all subsequent implementation.*

---

## 1. Data Sources

### Selected Sources (ranked by signal-to-noise)

**Source 1: Hacker News via Algolia Search API**
- **Why high signal:** HN is where technical founders discuss problems *before* they have a product. "Ask HN: has anyone solved X?" posts and "Show HN: early prototype" appear 6–18 months before a company announces. Discussion volume around a topic is a leading indicator of market formation — not a lagging one.
- **Why low noise:** HN's karma system filters spam. The Algolia API returns relevance-ranked results with timestamps, enabling recency weighting.
- **Practical:** Free, no auth, rate limits are generous (10k req/day). Returns structured JSON with score, comment count, and author.
- **Rejected alternatives:** Reddit — too broad, requires auth for search; Twitter/X — API now prohibitively paid; Substack — post-publication, signal arrives too late.

**Source 2: GitHub Search API (unauthenticated)**
- **Why high signal:** Founders prototype in public before announcing. A repo created 30 days ago with a climbing star velocity (stars/day since creation) that matches your idea is an existential signal — someone is already building it, with traction, without a press release yet. README text reveals intent more honestly than marketing copy.
- **Why low noise:** Filtering on repos < 90 days old removes established competitors. Star velocity normalizes for age, surfacing momentum rather than absolute size.
- **Practical:** Unauthenticated API gives 10 req/min — workable with async + a small delay. No API key required for the demo.
- **Rejected alternatives:** npm/PyPI package search — too late in development lifecycle; LinkedIn repos — private by default.

**Source 3: Job Postings (synthetic mock feed)**
- **Why high signal:** Hiring is a capital commitment. A company posting 3 ML engineer roles + "Head of Growth" + "founding engineer" in a specific domain before any public announcement is the clearest pre-launch signal available. Job posting patterns reveal roadmap, team structure, and funding stage simultaneously.
- **Why synthetic for now:** Real job boards (Greenhouse, Lever, LinkedIn) require auth or aggressive scraping. The mock feed uses realistic company names, role titles, and descriptions that match actual startup hiring patterns. The schema is production-ready — swapping in a real scraper is a one-file change.
- **Design decision:** Generate 15 postings across 5 fictional competitors with varied posting dates and role clusters. Posting *rate* (jobs/week at a company) is the momentum signal.

### Rejected Sources
- ProductHunt: post-launch signal, arrives too late for early warning
- Crunchbase/PitchBook: funding is public by definition, not a stealth signal
- LinkedIn: requires auth, ToS-sensitive scraping

---

## 2. Similarity Engine

### Decision: sentence-transformers `all-MiniLM-L6-v2` with cosine similarity

**The core problem:** "AI-powered personalization for e-commerce" and "recommendation engine for online retail" are near-identical competitive threats, but share almost no keywords. BM25/TF-IDF keyword matching would miss this. We need semantic similarity.

**Why all-MiniLM-L6-v2 specifically:**
- 384-dimensional dense embeddings — fast on CPU (~50ms per sentence), no GPU required
- Trained on 1B+ sentence pairs across diverse domains — handles code READMEs, job descriptions, and forum comments in a single embedding space without domain-specific fine-tuning
- 22M parameters — fits in memory easily, no model loading overhead after first run
- Cosine similarity in 384-dim space gives clean [0, 1] scores without calibration

**Strategy:**
1. Embed the startup idea once at scan time → `idea_vector`
2. Embed each signal's title + snippet → `signal_vector`
3. Score = cosine_similarity(idea_vector, signal_vector)
4. This score becomes one component of the composite threat score

**Considered and rejected:**
- OpenAI/Anthropic embeddings: requires paid API key, violates the "no API keys" constraint
- `all-mpnet-base-v2`: better accuracy, but 4x slower — meaningful for a CLI tool where founders wait
- Keyword matching (TF-IDF): fast but misses semantic synonyms that are the whole point of stealth detection
- `paraphrase-multilingual-MiniLM-L12-v2`: multilingual support unnecessary for MVP scope

---

## 3. Threat Signal Schema

Every signal from every source gets normalized into this object before scoring. Uniformity is what enables cross-source ranking.

```python
@dataclass
class ThreatSignal:
    id: str                    # SHA256(source + url) — deterministic for deduplication
    source: str                # "github" | "hn" | "jobs"
    title: str                 # Display title
    url: str                   # Canonical link
    snippet: str               # 200-char excerpt (README, post body, job description)
    date: datetime             # Publication/creation date
    author: Optional[str]      # GitHub user, HN username, company name
    
    # Computed scores (all normalized 0–1 before weighting)
    similarity_score: float    # Cosine similarity to idea embedding
    recency_score: float       # Exponential decay, half-life = 30 days
    momentum_score: float      # Source-specific velocity, normalized
    
    # Composite
    composite_score: float     # 0–100 weighted combination
    threat_tier: str           # "CRITICAL" | "ELEVATED" | "MONITOR"
    
    # Source-specific metadata (not used in scoring, but shown in briefing)
    metadata: Dict[str, Any]   # {stars, star_velocity, comments, jobs_count, etc.}
```

**Why `id` as a hash:** Enables idempotent state management — scanning the same URL twice produces the same ID, so we can diff week-over-week without a database.

**Why `snippet` capped at 200 chars:** Embedding quality doesn't improve significantly with longer text for this model. Keeps memory footprint predictable. The snippet is what gets embedded alongside the title.

**Threat tier thresholds** (defined as named constants in config.py, not magic numbers):
- CRITICAL: composite_score ≥ 70 — act immediately
- ELEVATED: composite_score ≥ 40 — monitor weekly
- MONITOR: composite_score < 40 — awareness only

---

## 4. State Management & Week-over-Week Diffing

### Decision: JSON flat-file store at `~/.recon/state.json`

**The problem:** If we re-scan weekly, we don't want to re-alert on competitors we already know about. We want to surface *new* signals and *escalating* signals (known signals that have gained momentum).

**Schema:**
```json
{
  "last_scan": "2024-01-15T10:30:00",
  "idea_hash": "sha256_of_idea_string",
  "signals": {
    "<signal_id>": {
      "first_seen": "2024-01-15T10:30:00",
      "last_score": 67.3,
      "last_seen": "2024-01-15T10:30:00"
    }
  }
}
```

**Diff logic:**
1. **New signal:** `signal_id` not in previous state → flag as NEW
2. **Escalating signal:** `composite_score - last_score > ESCALATION_THRESHOLD (10 points)` → flag as ESCALATING
3. **Stable signal:** known, score unchanged → show in briefing but don't highlight
4. **Gone signal:** was in state, not returned this scan → log as DISAPPEARED (could mean stealth mode engaged)

**Why JSON flat-file over SQLite:**
- A solo founder running a weekly CLI scan doesn't need ACID transactions
- JSON is transparent — founders can inspect, edit, and version-control their state
- Portable across machines (can sync via Dropbox/iCloud)
- Migration to SQLite is a one-function change when scale demands it

**Why `~/.recon/` not `./`:**
- State should persist across project directories
- Idea hash in state means different ideas don't collide

---

## Composite Score Formula

```
composite_score = 100 × (
    WEIGHT_SIMILARITY × similarity_score +
    WEIGHT_RECENCY    × recency_score    +
    WEIGHT_MOMENTUM   × momentum_score
)
```

Weights (defined in config.py with rationale):
- `WEIGHT_SIMILARITY = 0.5` — semantic match is the primary filter; without it, high-momentum unrelated signals dominate
- `WEIGHT_RECENCY = 0.2` — recent signals matter more, but a 3-month-old signal with high similarity is still a threat
- `WEIGHT_MOMENTUM = 0.3` — velocity is the "stealth" detector: a slow-growing old project is known competition; a fast-growing new one is the threat

---

## Technology Stack Rationale

| Component | Choice | Why |
|-----------|--------|-----|
| HTTP client | `httpx` | Async-native, replaces requests+aiohttp, clean API |
| Embeddings | `sentence-transformers` | Local, no API key, production-quality |
| Terminal UI | `rich` | Tables, colors, progress bars — best-in-class for CLI |
| CLI framework | `typer` | Type-annotated, auto-generates help, FastAPI-familiar |
| Data classes | Python `dataclasses` | No pydantic overhead needed for local tool |
| State | JSON + stdlib | No database dependency for MVP |

---

*This document was written before implementation began. Deviations require updating this file with the reason.*
