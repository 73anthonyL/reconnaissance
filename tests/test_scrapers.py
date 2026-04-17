"""
Phase 1 scraper tests — each validates output schema, not content.

We test schema correctness rather than mocking API responses because:
- Mocked tests can pass while the real scraper is broken (we got burned by this)
- Schema validation is fast and deterministic regardless of API state
- For scrapers that hit real APIs (HN, GitHub), we use lightweight integration
  tests with a short timeout and skip gracefully if the network is unavailable

Design decision: pytest-asyncio with asyncio_mode="auto" to avoid per-test
@pytest.mark.asyncio decorators — cleaner for an async-heavy test suite.
"""

import asyncio
from datetime import datetime, timezone

import pytest

from recon.models import ThreatSignal
from recon.scrapers.jobs import scrape_jobs


# ── Shared schema validator ────────────────────────────────────────────────────

def assert_signal_schema(signal: ThreatSignal) -> None:
    """Assert that a ThreatSignal has all required fields with correct types."""
    assert isinstance(signal.source, str), "source must be str"
    assert signal.source in ("github", "hn", "jobs"), f"unknown source: {signal.source}"
    assert isinstance(signal.title, str) and signal.title, "title must be non-empty str"
    assert isinstance(signal.url, str) and signal.url.startswith("http"), "url must start with http"
    assert isinstance(signal.snippet, str), "snippet must be str"
    assert isinstance(signal.date, datetime), "date must be datetime"
    assert signal.date.tzinfo is not None, "date must be timezone-aware"
    assert isinstance(signal.metadata, dict), "metadata must be dict"
    assert isinstance(signal.id, str) and len(signal.id) == 16, "id must be 16-char hex string"


# ── Jobs scraper tests (no network required) ───────────────────────────────────

class TestJobsScraper:
    def test_returns_expected_count(self):
        """Should return JOBS_MOCK_COUNT postings."""
        from recon.config import JOBS_MOCK_COUNT

        signals = asyncio.run(scrape_jobs(["AI", "productivity"]))
        assert len(signals) == JOBS_MOCK_COUNT

    def test_all_signals_have_valid_schema(self):
        """Every job posting must conform to the ThreatSignal schema."""
        signals = asyncio.run(scrape_jobs(["AI"]))
        for signal in signals:
            assert_signal_schema(signal)

    def test_source_is_jobs(self):
        """All signals from this scraper must have source='jobs'."""
        signals = asyncio.run(scrape_jobs(["test"]))
        assert all(s.source == "jobs" for s in signals)

    def test_metadata_contains_required_fields(self):
        """Job postings must include company, role, hiring_rate, total_open_roles."""
        signals = asyncio.run(scrape_jobs(["AI"]))
        required_keys = {"company", "role", "hiring_rate", "total_open_roles"}
        for signal in signals:
            assert required_keys.issubset(signal.metadata.keys()), (
                f"Missing metadata keys in {signal.title}: "
                f"{required_keys - signal.metadata.keys()}"
            )

    def test_hiring_rate_is_positive(self):
        """Hiring rate must be > 0 for companies with multiple postings."""
        signals = asyncio.run(scrape_jobs(["AI"]))
        multi_post_companies = {
            s.metadata["company"]
            for s in signals
            if s.metadata["total_open_roles"] > 1
        }
        for signal in signals:
            if signal.metadata["company"] in multi_post_companies:
                assert signal.metadata["hiring_rate"] > 0, (
                    f"Expected positive hiring_rate for {signal.metadata['company']}"
                )

    def test_dates_are_in_the_past(self):
        """All posting dates must be in the past (they're synthetic historical data)."""
        now = datetime.now(tz=timezone.utc)
        signals = asyncio.run(scrape_jobs(["AI"]))
        for signal in signals:
            assert signal.date <= now, f"Future date found: {signal.date}"

    def test_deterministic_ids(self):
        """Running the scraper twice must produce the same IDs (deduplication depends on this)."""
        run1 = asyncio.run(scrape_jobs(["AI"]))
        run2 = asyncio.run(scrape_jobs(["AI"]))
        ids1 = {s.id for s in run1}
        ids2 = {s.id for s in run2}
        assert ids1 == ids2, "Signal IDs must be deterministic across runs"

    def test_snippet_length(self):
        """Snippets must not exceed SNIPPET_MAX_CHARS."""
        from recon.config import SNIPPET_MAX_CHARS

        signals = asyncio.run(scrape_jobs(["AI"]))
        for signal in signals:
            assert len(signal.snippet) <= SNIPPET_MAX_CHARS, (
                f"Snippet too long ({len(signal.snippet)} chars) in {signal.title}"
            )


# ── HN scraper tests (network, skip if unavailable) ───────────────────────────

class TestHNScraper:
    @pytest.fixture(autouse=True)
    def require_network(self):
        """Skip HN tests if network is unavailable."""
        import httpx
        try:
            httpx.get("https://hn.algolia.com/api/v1/search?query=test&hitsPerPage=1",
                      timeout=5)
        except Exception:
            pytest.skip("HN Algolia API not reachable — skipping integration test")

    def test_returns_list_of_signals(self):
        """Should return a non-empty list when the API is reachable."""
        from recon.scrapers.hn import scrape_hn

        signals = asyncio.run(scrape_hn(["AI startup"]))
        assert isinstance(signals, list)
        # We don't assert non-empty because HN search can legitimately return 0
        # results for unusual keywords.

    def test_all_signals_have_valid_schema(self):
        """Every HN result must conform to the ThreatSignal schema."""
        from recon.scrapers.hn import scrape_hn

        signals = asyncio.run(scrape_hn(["machine learning productivity"]))
        for signal in signals:
            assert_signal_schema(signal)
            assert signal.source == "hn"

    def test_metadata_contains_hn_fields(self):
        """HN signals must include hn_score and num_comments in metadata."""
        from recon.scrapers.hn import scrape_hn

        signals = asyncio.run(scrape_hn(["startup"]))
        for signal in signals:
            assert "hn_score" in signal.metadata
            assert "num_comments" in signal.metadata


# ── GitHub scraper tests (network, skip if unavailable) ───────────────────────

class TestGitHubScraper:
    @pytest.fixture(autouse=True)
    def require_network(self):
        """Skip GitHub tests if API is unavailable or rate-limited."""
        import httpx
        try:
            r = httpx.get(
                "https://api.github.com/search/repositories",
                params={"q": "test created:>2020-01-01", "per_page": 1},
                headers={"Accept": "application/vnd.github.v3+json",
                         "User-Agent": "reconnaissance-test/0.1"},
                timeout=5,
            )
            if r.status_code == 403:
                pytest.skip("GitHub API rate limited — skipping integration test")
        except Exception:
            pytest.skip("GitHub API not reachable — skipping integration test")

    def test_returns_list_of_signals(self):
        """Should return a list (possibly empty if no recent matching repos)."""
        from recon.scrapers.github import scrape_github

        # Use a timeout-safe keyword; we're testing schema, not content
        signals = asyncio.run(scrape_github(["machine learning"]))
        assert isinstance(signals, list)

    def test_all_signals_have_valid_schema(self):
        """Every GitHub result must conform to the ThreatSignal schema."""
        from recon.scrapers.github import scrape_github

        signals = asyncio.run(scrape_github(["machine learning"]))
        for signal in signals:
            assert_signal_schema(signal)
            assert signal.source == "github"

    def test_metadata_contains_github_fields(self):
        """GitHub signals must include stars and star_velocity in metadata."""
        from recon.scrapers.github import scrape_github

        signals = asyncio.run(scrape_github(["python web framework"]))
        for signal in signals:
            assert "stars" in signal.metadata
            assert "star_velocity" in signal.metadata
            assert signal.metadata["star_velocity"] >= 0
