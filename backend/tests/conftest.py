"""Shared test setup.

Every test runs with Gemini stubbed out (no network, no paid calls, deterministic
fallbacks) and with both cache layers pointed at a temporary directory, so tests
never read seeded live results or write into the repo.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import auth, cache, config, data_store, gemini_client, law_diff, ratelimit, usage  # noqa: E402


@pytest.fixture(autouse=True)
def no_gemini(monkeypatch):
    def not_configured():
        raise gemini_client.GeminiNotConfigured("stubbed in tests")

    monkeypatch.setattr(gemini_client, "get_client", not_configured)
    law_diff._EXPLAIN_CACHE.clear()


@pytest.fixture(autouse=True)
def isolated_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(cache, "SEED_CACHE_DIR", tmp_path / "seed")


@pytest.fixture(autouse=True)
def isolated_store(monkeypatch, tmp_path):
    """Accounts, usage, sign-offs and watched cases live in a temporary folder; password hashing is made fast."""
    monkeypatch.setattr(config, "STORE_DIR", tmp_path / "store")
    monkeypatch.setattr(auth, "HASH_ITERATIONS", 10)
    auth._secret.cache_clear()
    auth._attempts.clear()
    ratelimit.visitors.clear()
    monkeypatch.setattr(usage, "_reserved", 0)
    monkeypatch.setattr(usage, "_unsaved", usage.Tokens())
    data_store.refresh_signoffs()
    yield
    data_store.refresh_signoffs()


@pytest.fixture
def signed_in():
    """For tests about documents, not accounts: every request comes from a signed-in advocate."""
    from app.main import app

    app.dependency_overrides[auth.optional_user] = lambda: auth.User("advocate", "Test Advocate", auth.USER)
    yield
    app.dependency_overrides.pop(auth.optional_user, None)
