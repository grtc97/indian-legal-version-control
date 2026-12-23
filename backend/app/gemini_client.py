"""Thin wrapper around the google-genai SDK: client setup, timeout, model fallback, tracing."""
from __future__ import annotations

import contextvars
import io
import logging
import time
from collections.abc import Callable
from functools import lru_cache
from typing import Any

from . import usage
from .audit import tool_calls_from_response
from .config import settings
from .models import TraceStep

log = logging.getLogger(__name__)


class GeminiUnavailable(RuntimeError):
    """Raised when every Gemini model failed for a request."""


class DailyLimit(GeminiUnavailable):
    """The site's daily limit is used up, or usage cannot be counted (usage.py)."""


class DailyBudget(DailyLimit):
    """The daily token budget has no room for this call (LEXDIFF_DAILY_TOKEN_BUDGET)."""


class AISwitchedOff(GeminiUnavailable):
    """The owner switched Gemini off (LEXDIFF_AI_ENABLED=false)."""


class GeminiNotConfigured(GeminiUnavailable):
    """Raised when no Gemini credentials are configured (the app then runs its deterministic fallbacks)."""


class GeminiKeyError(GeminiUnavailable):
    """The key itself was refused (billing, permission or invalid key): every model would fail the same way."""


KEY_ERROR_CODES = {401, 402, 403}
KEY_BLOCK_SECONDS = 60
_key_blocked_until = 0.0  # while a key error is fresh, skip Gemini instead of failing slowly on every call


_guard: Callable[[], None] | None = None


def set_guard(guard: Callable[[], None] | None) -> None:
    """The web app sets the daily limit here (usage.py). Command-line tools run by the owner have none."""
    global _guard
    _guard = guard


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
        client_args={"event_hooks": {"response": [_count_reply]}},
    )
    if settings.use_vertex:
        return genai.Client(vertexai=True, project=settings.gcp_project, location=settings.gcp_location,
                            http_options=http_options)
    return genai.Client(api_key=settings.gemini_api_key, http_options=http_options)


def fallback_reason(err: Exception) -> str:
    """Short, honest reason for the Pipeline Trace when a Gemini step falls back to deterministic code."""
    if isinstance(err, GeminiNotConfigured):
        return "Gemini not configured"
    if isinstance(err, AISwitchedOff):
        return "AI is switched off"
    if isinstance(err, DailyBudget):
        return "Daily AI budget reached"
    if isinstance(err, DailyLimit):
        return "Daily AI limit reached"
    if isinstance(err, GeminiKeyError):
        return "Gemini API key refused (billing or access)"
    return f"Gemini step failed ({type(err).__name__})"


# ---------- counting tokens ----------
# When Gemini calls our look-up functions, one generate_content() is several paid requests, and the SDK reports the tokens of the last
# one only. So every reply is counted as it arrives.

_counting: contextvars.ContextVar[usage.Tokens | None] = contextvars.ContextVar("counting", default=None)
TOKENS_PER_PAGE = 600  # a PDF page, on the high side


def _count_reply(response: Any) -> None:
    """HTTP hook: add one reply's tokens to the call running in this thread. Must never break the call itself."""
    spent = _counting.get()
    if spent is None:
        return
    try:
        response.read()  # the hook runs before the body is read; the SDK reads the same copy afterwards
        meta = response.json().get("usageMetadata") or {}
        spent.add(usage.Tokens((meta.get("promptTokenCount") or 0) + (meta.get("toolUsePromptTokenCount") or 0),
                               meta.get("candidatesTokenCount") or 0, meta.get("thoughtsTokenCount") or 0))
    except Exception as err:  # noqa: BLE001 - an error page is not JSON; the SDK reports it
        log.debug("No token count in a reply: %s", type(err).__name__)


def _reported(resp: Any) -> usage.Tokens:
    """The SDK's own count (last reply only), used if the replies could not be counted."""
    meta = getattr(resp, "usage_metadata", None)
    return usage.Tokens(*(getattr(meta, f"{kind}_token_count", None) or 0 for kind in ("prompt", "candidates", "thoughts")))


def _expected_tokens(contents: Any) -> int:
    """A rough, high guess for the budget check, so one very long document cannot run far over it. The real count replaces it."""
    total = usage.SMALLEST_CALL
    for part in contents if isinstance(contents, list | tuple) else [contents]:
        text = part if isinstance(part, str) else getattr(part, "text", None)
        data = getattr(getattr(part, "inline_data", None), "data", None)
        if text:
            total += len(text) // 4
        elif data:
            total += _pdf_pages(data) * TOKENS_PER_PAGE
    return total


def _pdf_pages(data: bytes) -> int:
    try:
        from pypdf import PdfReader

        return len(PdfReader(io.BytesIO(data)).pages)
    except Exception:  # noqa: BLE001 - damaged or locked: Gemini may still read it, so guess from the size
        return max(1, len(data) // 50_000)


def _may_be_billed(err: Exception) -> bool:
    """We stopped waiting, but Gemini may have finished the work and charged for it."""
    return "timeout" in type(err).__name__.lower() or getattr(err, "code", None) == 504


def _book(expected: int) -> None:
    """Room in today's budget and in the site's call limit, or an error before anything is spent."""
    try:
        usage.reserve(expected)
    except usage.BudgetReached as err:
        raise DailyBudget(str(err)) from err
    except Exception as err:  # noqa: BLE001 - usage cannot be counted: do not spend
        raise DailyLimit(str(err)) from err
    try:
        if _guard is not None:
            _guard()
    except Exception as err:  # noqa: BLE001 - limit reached, or usage cannot be counted: do not spend
        usage.settle(expected, usage.Tokens())
        raise DailyLimit(str(err)) from err


def _call(client: Any, model: str, contents: Any, config: Any, expected: int) -> tuple[Any, usage.Tokens]:
    """Ask one model. Whatever it used is counted, even if it fails half way."""
    _book(expected)
    spent = usage.Tokens()
    mark = _counting.set(spent)
    try:
        resp = client.models.generate_content(model=model, contents=contents, config=config)
        if not spent.total:
            spent.add(_reported(resp))
        return resp, spent
    except Exception as err:
        if _may_be_billed(err):
            spent.add(usage.Tokens(input=expected))
        raise
    finally:
        _counting.reset(mark)
        usage.settle(expected, spent)


def _record(step: TraceStep, requested: str, used: str, resp: Any, spent: usage.Tokens) -> None:
    step.model = used
    step.tool_calls = tool_calls_from_response(resp)
    step.tokens_in, step.tokens_out = spent.input or None, (spent.output + spent.thinking) or None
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
    Raises AISwitchedOff or DailyBudget before spending anything; every caller then uses its rules-based fallback.
    """
    global _key_blocked_until
    if not settings.ai_enabled:
        raise AISwitchedOff("LEXDIFF_AI_ENABLED is false")
    if time.monotonic() < _key_blocked_until:
        raise GeminiKeyError("Gemini API key was refused moments ago; skipping Gemini for now")
    client = get_client()
    deadline = time.monotonic() + settings.call_budget_s
    expected = _expected_tokens(contents)
    last_err: Exception | None = None
    for m in model_chain(model):
        if time.monotonic() >= deadline:
            log.warning("Gemini time budget (%ss) used up before trying %s", settings.call_budget_s, m)
            break
        try:
            resp, spent = _call(client, m, contents, config, expected)
        except DailyLimit:
            raise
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
            _record(step, model, m, resp, spent)
        return resp
    raise GeminiUnavailable(f"All Gemini models failed: {last_err}")
