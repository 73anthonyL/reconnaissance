## Decision 1: Composite scoring weights (similarity 50%, momentum 30%, recency 20%)

Every signal from HN, GitHub, and job postings is assigned a composite threat score defined as 100 times (0.5 times semantic_similarity + 0.3 times momentum + 0.2 times recency). The weights are load-bearing, so the alternatives deserve accounting for.

Equal weights (33/33/33) were rejected because momentum-heavy signals like viral but off-topic GitHub repos would dominate whenever the idea match was weak. A similarity-heavy split (0.6/0.25/0.15) would let high-similarity stale signals outrank recent lower-similarity ones with strong momentum, which is exactly the failure mode an early-warning system must avoid. A recency-heavy split punishes the signal type that matters most: a three-month-old repo with 0.9 similarity is still a real threat.

We chose 0.5/0.3/0.2 because similarity gates everything else (no relevance means no threat, regardless of velocity), momentum is the stealth detector that distinguishes unknown fast-movers from known slow incumbents, and recency is a modifier rather than a driver. Under these weights, a six-month-old perfect match scores roughly even with a two-week-old strong match riding high momentum, which is the right equivalence for a tool whose job is to surface emerging competition before it is obvious.

## Decision 2: JSON flat-file state at ~/.recon/state.json over SQLite

The tool diffs signals week-over-week so it surfaces only new and escalating threats rather than re-reporting known competitors, which requires persisting scan history somewhere on disk. The persistence layer is a load-bearing choice because it shapes both the dependency surface and the user's trust model.

SQLite is more robust and ACID-safe, but it adds a dependency, produces an opaque file founders cannot inspect or diff in git, and offers no real value since the query pattern is a trivial lookup by SHA256(source+url) with no joins. In-memory-only persistence destroys the core value proposition, since week-over-week diffing is what separates this from a plain search tool. Cloud sync via Supabase or similar would require an API key and kill the "no setup" demo experience.

We chose JSON flat-file because a solo founder running a weekly scan does not need transactions, and the state schema is a flat dict that JSON handles natively. Transparency is a feature here: founders can open the file, audit what the tool knows, hand-edit it, and sync it to iCloud without ceremony. Migrating to SQLite later is a one-function swap if scale ever demands it.

## Decision 3: Synthetic job postings instead of scraping a real job board

Hiring patterns are among the strongest pre-announcement competitive signals, since a company posting three ML engineers and a Head of Growth before any PR is an unambiguous tell. The problem is that real job board data requires auth, scraping, or paid APIs, all of which cut against the tool's constraints.

Scraping Greenhouse or Lever public endpoints requires a prior list of target companies to scrape, which assumes you already know your competitors and defeats the purpose of reconnaissance. LinkedIn's unofficial API is shut down and its official API is enterprise-only; aggregators like Adzuna or The Muse require API keys that break the no-setup constraint and return noise-heavy results. Skipping jobs entirely was the worst option, since it loses the strongest pre-announcement signal category.

We chose synthetic postings because the schema is production-shaped and the signal logic (hiring rate as jobs per week per company, role clustering as a stage indicator) works identically against real data. The mock feed ships five fictional competitors with realistic role mixes and staggered posting dates that generate meaningfully different similarity and momentum scores, so a reviewer sees the full signal chain operating end-to-end. Swapping in a real scraper is a one-file change behind an identical interface contract.
