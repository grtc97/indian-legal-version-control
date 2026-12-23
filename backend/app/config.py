"""Central configuration, read from environment variables.

Model IDs change often: confirm the current ones in Google AI Studio and set
them through the environment rather than editing code.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]


def load_dotenv(path: Path) -> int:
    """Load KEY=VALUE lines from a local .env (no dependency). Tolerates quotes and stray spaces.

    Never overrides variables already set, so Cloud Run / Secret Manager values always win.
    Returns the number of variables set.
    """
    if not path.is_file():
        return 0
    count = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        value = value.strip("'\"").strip()
        if key and value and key not in os.environ:
            os.environ[key] = value
            count += 1
    return count


if os.getenv("LEXDIFF_SKIP_DOTENV", "false").lower() != "true":
    load_dotenv(ROOT_DIR / ".env")
DATA_DIR = Path(os.getenv("LEXDIFF_DATA_DIR", ROOT_DIR / "data"))
SAMPLES_DIR = Path(os.getenv("LEXDIFF_SAMPLES_DIR", ROOT_DIR / "samples"))
FRONTEND_DIST = Path(os.getenv("LEXDIFF_FRONTEND_DIST", ROOT_DIR / "frontend" / "dist"))
CACHE_DIR = Path(os.getenv("LEXDIFF_CACHE_DIR", ROOT_DIR / ".cache"))
STORE_DIR = Path(os.getenv("LEXDIFF_STORE_DIR", ROOT_DIR / ".store"))  # accounts, usage, sign-offs, watched cases
SEED_CACHE_DIR = Path(os.getenv("LEXDIFF_SEED_CACHE_DIR", DATA_DIR / "seed_cache"))


def _is_on(name: str, default: str) -> bool:
    """An on/off setting. Anything that is not clearly "on" counts as off, so a typo in the kill switch cannot spend money."""
    return os.getenv(name, default).strip().lower() in ("true", "1", "yes", "on")


@dataclass(frozen=True)
class Settings:
    # Gemini access: either an API key (Gemini API) or Vertex AI (project + location).
    gemini_api_key: str | None = os.getenv("GEMINI_API_KEY")
    use_vertex: bool = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "false").lower() == "true"
    gcp_project: str | None = os.getenv("GOOGLE_CLOUD_PROJECT")
    gcp_location: str = os.getenv("GOOGLE_CLOUD_LOCATION", "global")

    # Model routing. Check which IDs your key can use with `python -m scripts.check_gemini`.
    # A free-tier AI Studio key (checked 20 Nov 2026) has no Pro model, so drafting defaults to Flash;
    # with billing enabled, set LEXDIFF_MODEL_REASON to a Pro model for better drafting.
    model_extract: str = os.getenv("LEXDIFF_MODEL_EXTRACT", "gemini-3.8-flash")
    model_reason: str = os.getenv("LEXDIFF_MODEL_REASON", "gemini-3.8-flash")
    # Comma-separated chain tried in order when the requested model fails (503 overload, 404, quota).
    model_fallback: str = os.getenv("LEXDIFF_MODEL_FALLBACK", "gemini-3.6-flash,gemini-3.5-flash")
    # Per HTTP request to Gemini, and the total time one generate() may spend across the fallback chain.
    # Two Gemini steps per scan x 50 s stays under Cloud Run's 120 s request timeout.
    request_timeout_s: int = int(os.getenv("LEXDIFF_GEMINI_TIMEOUT_S", "40"))
    call_budget_s: int = int(os.getenv("LEXDIFF_GEMINI_BUDGET_S", "50"))
    # Thinking effort for drafting steps (redlines, precedent brief, explanations): "low" | "medium" |
    # "high" | "default". Measured 20 Nov on case2: default thinking 125 s and a 504; "low" 11.5 s with all 9
    # lookup_section calls in one parallel turn. Drafting is grounded on tool results and verified, so "low" is enough.
    drafting_thinking: str = os.getenv("LEXDIFF_DRAFTING_THINKING", "low")
    sdk_retry_attempts: int = int(os.getenv("LEXDIFF_GEMINI_RETRIES", "2"))  # incl. the first try

    @property
    def fallback_models(self) -> tuple[str, ...]:
        return tuple(m.strip() for m in self.model_fallback.split(",") if m.strip())

    # BigQuery: the law events table. Falls back to data/law_events.csv if unreachable.
    bq_table: str | None = os.getenv("LEXDIFF_BQ_TABLE")  # e.g. my-project.lexdiff.law_events

    # Sign-in and daily limits (usage.py). 0 = no limit.
    auth_secret: str | None = os.getenv("LEXDIFF_AUTH_SECRET")
    daily_scans_per_user: int = int(os.getenv("LEXDIFF_DAILY_SCANS_PER_USER", "20"))
    daily_ai_calls: int = int(os.getenv("LEXDIFF_DAILY_AI_CALLS", "300"))
    daily_token_budget: int = int(os.getenv("LEXDIFF_DAILY_TOKEN_BUDGET", "60000"))
    ai_enabled: bool = _is_on("LEXDIFF_AI_ENABLED", "true")  # kill switch: false = rules only, no Gemini call at all

    # Requests per minute per visitor to each endpoint that can call Gemini (ratelimit.py). 0 = no limit.
    rate_limit_per_minute: int = int(os.getenv("LEXDIFF_RATE_LIMIT_PER_MINUTE", "10"))
    trusted_hops: int = int(os.getenv("LEXDIFF_TRUSTED_HOPS", "2"))  # the visitor's place in X-Forwarded-For, from the end

    log_level: str = os.getenv("LOG_LEVEL", "INFO")


settings = Settings()


def setup_logging() -> None:
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )
