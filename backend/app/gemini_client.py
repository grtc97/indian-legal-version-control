"""Thin wrapper around the google-genai SDK: client setup, timeout, model fallback, tracing."""
from __future__ import annotations

import logging
import time
from functools import lru_cache
from typing import Any

from .audit import tool_calls_from_response
from .config import settings
from .models import TraceStep

log = logging.getLogger(__name__)


class GeminiUnavailable(RuntimeError):
    """Raised when every Gemini model failed for a request."""


class GeminiNotConfigured(GeminiUnavailable):
    """Raised when no Gemini credentials are configured (the app then runs its deterministic fallbacks)."""


class GeminiKeyError(GeminiUnavailable):
    """The key itself was refused (billing, permission or invalid key): every model would fail the same way."""


KEY_ERROR_CODES = {401, 402, 403}
KEY_BLOCK_SECONDS = 60
_key_blocked_until = 0.0  # while a key error is fresh, skip Gemini instead of failing slowly on every call


def is_key_error(err: Exception) -> bool:
    """Billing / auth errors are about the key, not the model, so trying fallback models is pointless."""
    code = getattr(err, "code", None)
    text = str(err).lower()
    return code in KEY_ERROR_CODES or (code == 400 and "api key" in text)


def is_configured() -> bool:
    """True when Gemini credentials are present (API key or Vertex AI). Used by /api/health."""
    return bool(settings.gemini_api_key) or (settings.use_vertex and bool(settings.gcp_project))


@lru_cache(maxsize=1)
def get_client():
    """One shared client with a request timeout, so a slow model can never hang a request."""
    if not is_configured():
        raise GeminiNotConfigured("Set GEMINI_API_KEY, or GOOGLE_GENAI_USE_VERTEXAI=true with GOOGLE_CLOUD_PROJECT")
    from google import genai  # lazy import keeps unit tests free of the SDK
    from google.genai import types

    # Short SDK retries (default is 5 attempts with up to 60 s waits): we prefer moving on to the next
    # model in the fallback chain over waiting on an overloaded one.
    http_options = types.HttpOptions(
        timeout=settings.request_timeout_s * 1000,  # milliseconds
        retry_options=types.HttpRetryOptions(attempts=settings.sdk_retry_attempts, initial_delay=1.0, max_delay=4.0),
    )
    if settings.use_vertex:
        return genai.Client(vertexai=True, project=settings.gcp_project, location=settings.gcp_location,
                            http_options=http_options)
    return genai.Client(api_key=settings.gemini_api_key, http_options=http_options)


def fallback_reason(err: Exception) -> str:
    """Short, honest reason for the Pipeline Trace when a Gemini step falls back to deterministic code."""
    if isinstance(err, GeminiNotConfigured):
        return "Gemini not configured"
    if isinstance(err, GeminiKeyError):
        return "Gemini API key refused (billing or access)"
    return f"Gemini step failed ({type(err).__name__})"


def _usage(resp: Any) -> tuple[int | None, int | None]:
    """(prompt tokens, output tokens incl. thinking) from a response; (None, None) if absent."""
    meta = getattr(resp, "usage_metadata", None)
    if meta is None:
        return None, None
    out = (getattr(meta, "candidates_token_count", None) or 0) + (getattr(meta, "thoughts_token_count", None) or 0)
    return getattr(meta, "prompt_token_count", None), out or None


def _record(step: TraceStep, requested: str, used: str, resp: Any) -> None:
    step.model = used
    step.tool_calls = tool_calls_from_response(resp)
    step.tokens_in, step.tokens_out = _usage(resp)
    if used != requested:
        step.status = "fallback"
        step.detail = (step.detail + f" · {requested} failed, answered by fallback {used}").strip(" ·")


def drafting_thinking():
    """ThinkingConfig for drafting calls, or None to use the model default."""
    from google.genai import types

    level = settings.drafting_thinking.strip().lower()
    return None if level in ("", "default") else types.ThinkingConfig(thinking_level=level)


def model_chain(model: str) -> list[str]:
    """The requested model followed by the configured fallbacks, without duplicates."""
    return list(dict.fromkeys([model, *settings.fallback_models]))


def generate(model: str, contents: Any, config: Any, trace: list[str] | None = None,
             step: TraceStep | None = None):
    """Call Gemini with the requested model, then each fallback model, within a time budget.

    If `step` is given, records the model that answered, the function calls it made,
    token usage, and whether a fallback model was used.
    """
    global _key_blocked_until
    if time.monotonic() < _key_blocked_until:
        raise GeminiKeyError("Gemini API key was refused moments ago; skipping Gemini for now")
    client = get_client()
    deadline = time.monotonic() + settings.call_budget_s
    last_err: Exception | None = None
    for m in model_chain(model):
        if time.monotonic() >= deadline:
            log.warning("Gemini time budget (%ss) used up before trying %s", settings.call_budget_s, m)
            break
        try:
            resp = client.models.generate_content(model=m, contents=contents, config=config)
        except Exception as err:  # noqa: BLE001 - try the fallback model unless the key itself was refused
            if is_key_error(err):
                _key_blocked_until = time.monotonic() + KEY_BLOCK_SECONDS
                log.error("Gemini key refused on %s (%s); skipping Gemini for %ss", m, err, KEY_BLOCK_SECONDS)
                raise GeminiKeyError(str(err)) from err
            log.warning("Gemini call failed on %s: %s", m, err)
            last_err = err
            continue
        _key_blocked_until = 0.0
        if trace is not None:
            trace.append(m)
        if step is not None:
            _record(step, model, m, resp)
        return resp
    raise GeminiUnavailable(f"All Gemini models failed: {last_err}")
