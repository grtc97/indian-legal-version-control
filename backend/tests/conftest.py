"""Shared test setup.

Every test runs with Gemini stubbed out (no network, no paid calls, deterministic
fallbacks) and with both cache layers pointed at a temporary directory, so tests
never read seeded live results or write into the repo.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import cache, comparator, gemini_client, law_diff  # noqa: E402


@pytest.fixture(autouse=True)
def no_gemini(monkeypatch):
    def not_configured():
        raise gemini_client.GeminiNotConfigured("stubbed in tests")

    monkeypatch.setattr(gemini_client, "get_client", not_configured)
    comparator._cached_summary.cache_clear()
    law_diff._EXPLAIN_CACHE.clear()


@pytest.fixture(autouse=True)
def isolated_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(cache, "SEED_CACHE_DIR", tmp_path / "seed")
