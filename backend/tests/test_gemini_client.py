"""Model fallback chain and tracing in gemini_client, with a fake client (no network)."""
from types import SimpleNamespace

import pytest

from app import gemini_client
from app.config import settings
from app.models import TraceStep


class FakeModels:
    def __init__(self, fail: set[str]):
        self.fail, self.calls = fail, []

    def generate_content(self, model, contents, config):
        self.calls.append(model)
        if model in self.fail:
            raise RuntimeError(f"503 {model} overloaded")
        usage = SimpleNamespace(prompt_token_count=12, candidates_token_count=3, thoughts_token_count=5)
        return SimpleNamespace(text="ok", usage_metadata=usage, automatic_function_calling_history=[])


def _use(monkeypatch, fake: FakeModels) -> None:
    monkeypatch.setattr(gemini_client, "get_client", lambda: SimpleNamespace(models=fake))


def test_model_chain_has_no_duplicates():
    chain = gemini_client.model_chain(settings.fallback_models[0])
    assert len(chain) == len(set(chain)) and chain[0] == settings.fallback_models[0]


def test_falls_through_chain_and_records_step(monkeypatch):
    chain = gemini_client.model_chain("primary-model")
    fake = FakeModels(fail=set(chain[:-1]))  # every model but the last one fails
    _use(monkeypatch, fake)
    step = TraceStep(step="test")
    gemini_client.generate("primary-model", "hi", None, step=step)
    assert fake.calls == chain
    assert step.model == chain[-1] and step.status == "fallback"
    assert (step.tokens_in, step.tokens_out) == (12, 8)


def test_all_models_failing_raises_unavailable(monkeypatch):
    _use(monkeypatch, FakeModels(fail=set(gemini_client.model_chain("primary-model"))))
    with pytest.raises(gemini_client.GeminiUnavailable):
        gemini_client.generate("primary-model", "hi", None)


def test_fallback_reason_is_honest():
    assert gemini_client.fallback_reason(gemini_client.GeminiNotConfigured()) == "Gemini not configured"
    assert "RuntimeError" in gemini_client.fallback_reason(RuntimeError("x"))


class KeyRefused(Exception):
    code = 402


class RefusingModels(FakeModels):
    def generate_content(self, model, contents, config):
        self.calls.append(model)
        raise KeyRefused("402 RESOURCE_EXHAUSTED: Your prepayment credits are depleted")


def test_key_error_stops_chain_and_skips_gemini_briefly(monkeypatch):
    fake = RefusingModels(fail=set())
    _use(monkeypatch, fake)
    monkeypatch.setattr(gemini_client, "_key_blocked_until", 0.0)
    with pytest.raises(gemini_client.GeminiKeyError):
        gemini_client.generate("primary-model", "hi", None)
    assert fake.calls == ["primary-model"]  # no pointless fallback attempts
    with pytest.raises(gemini_client.GeminiKeyError):
        gemini_client.generate("primary-model", "hi", None)
    assert fake.calls == ["primary-model"]  # skipped while the key error is fresh
    assert gemini_client.fallback_reason(gemini_client.GeminiKeyError("x")) == "Gemini API key refused (billing or access)"


def test_overload_still_uses_fallback_models(monkeypatch):
    monkeypatch.setattr(gemini_client, "_key_blocked_until", 0.0)
    chain = gemini_client.model_chain("primary-model")
    fake = FakeModels(fail={chain[0]})  # RuntimeError has no key-error code, like a 503
    _use(monkeypatch, fake)
    gemini_client.generate("primary-model", "hi", None)
    assert fake.calls == chain[:2]
