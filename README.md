# Reconnaissance

**Detect stealth competitive signals before they go public.**

By the time a competitor announces, it's too late. Reconnaissance monitors GitHub
commit patterns, developer community discussions, and hiring velocity to surface
threats 3–6 months before a company goes public with their direction.

---

## Quickstart

```bash
git clone <repo>
cd reconnaissance
pip install -e .
recon scan --demo
```

Expected time to first output: **under 60 seconds.**

---

## Commands

```
recon scan --demo                                    # run against a built-in example
recon scan --idea "your startup idea" --save         # scan + save briefing to disk
recon scan                                           # interactive prompt
recon briefing --date 2026-04-17                     # load a saved briefing
```

---

## Example Output

```
────────────────── RECONNAISSANCE BRIEFING ──────────────────
  Idea: AI-powered competitive intelligence tool for founders
  Date: 2026-04-17

╭──────── ⏱  Window of Opportunity ────────╮
│ 1 months  ● CLOSING FAST                 │
│ 1 CRITICAL  15 ELEVATED signals detected │
╰──────────────────────────────────────────╯

Top Stealth Competitors

  1. Nexus Intelligence  (score: 134 | sources: JOBS)
     → JOBS: Nexus Intelligence — ML Research Engineer
     → JOBS: Nexus Intelligence — Founding Engineer

  2. Meridian AI  (score: 180 | sources: JOBS)
     → JOBS: Meridian AI — Founding ML Engineer
     → JOBS: Meridian AI — Head of Growth

  3. Helios Analytics  (score: 142 | sources: JOBS)
     → JOBS: Helios Analytics — Lead ML Engineer
     → JOBS: Helios Analytics — VP of Engineering

┌──────────┬────────┬──────────────────────────────────┬───────┬───────┐
│ Tier     │ Source │ Title                            │ Score │ Flags │
├──────────┼────────┼──────────────────────────────────┼───────┼───────┤
│ CRITICAL │ JOBS   │ Nexus Intelligence — ML Research │    70 │ NEW   │
│ ELEVATED │ JOBS   │ Cascade Systems — AI Product Mgr │    64 │ NEW   │
│ ELEVATED │ JOBS   │ Nexus Intelligence — Founding Eng│    64 │ NEW   │
│ ELEVATED │ JOBS   │ Meridian AI — Founding ML Eng    │    63 │ NEW   │
│ ELEVATED │ HN     │ Show HN: competitive intel for.. │    58 │ NEW   │
│ ELEVATED │ JOBS   │ Vanta Insights — NLP Engineer    │    54 │ NEW   │
│ MONITOR  │ HN     │ Ask HN: has anyone built stealth │    38 │ NEW   │
└──────────┴────────┴──────────────────────────────────┴───────┴───────┘

Strategic Recommendations

  ■ CRITICAL
     Move to launch NOW. Compress your timeline by cutting scope —
     a shipped MVP beats a perfect product 3 months from now.

  ▲ ELEVATED
     Increase scan frequency to weekly. Identify the 1-2 features
     that would make switching costs prohibitive for your customers.

─────────────────────────────────────────────────────────────
```

---

## How It Works

1. **Ingest** — three async scrapers query HN Algolia, GitHub Search, and a job posting feed in parallel
2. **Score** — `all-MiniLM-L6-v2` embeds each signal; composite score = 50% semantic similarity + 30% momentum + 20% recency
3. **Diff** — signals are compared against `~/.recon/state.json` to surface only NEW and ESCALATING threats
4. **Brief** — top 10 signals rendered as a Rich terminal table + optional Markdown file in `./briefings/`

Full architecture decisions (source selection rationale, weight choices, schema design) are in [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Data Sources

| Source | Signal | Momentum metric |
|--------|--------|-----------------|
| Hacker News (Algolia API) | Early founder discussions, Show HN posts | Comment velocity |
| GitHub Search API | Repos < 90 days old matching idea keywords | Stars/day since creation |
| Job postings | Hiring patterns before announcements | Jobs posted per week per company |

No API keys required. No paid services. Runs fully offline after model download.

---

## Requirements

- Python 3.11+
- ~90MB disk for `all-MiniLM-L6-v2` model (auto-downloaded on first run)
- Network access for HN + GitHub scrapers (demo uses cached synthetic jobs data)
