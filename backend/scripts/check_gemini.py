"""Check the Gemini setup: is a key configured, which models can it use, do the configured ones answer?

Usage (from backend/):
    python -m scripts.check_gemini            # list models (free) and mark the configured ones
    python -m scripts.check_gemini --ping     # also send a 5-token prompt to each configured model (tiny cost)
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.gemini_client import GeminiNotConfigured, get_client, model_chain  # noqa: E402


def available_models(client) -> list[str]:
    """Gemini models this key can call with generateContent."""
    names = []
    for m in client.models.list():
        if "gemini" in m.name and "generateContent" in (getattr(m, "supported_actions", None) or []):
            names.append(m.name.removeprefix("models/"))
    return sorted(names)


def ping(client, model: str) -> str:
    start = time.perf_counter()
    try:
        resp = client.models.generate_content(model=model, contents="Reply with the single word OK.")
        return f"OK in {time.perf_counter() - start:.1f}s ({(resp.text or '').strip()[:10]!r})"
    except Exception as err:  # noqa: BLE001 - report, don't crash
        return f"FAILED {getattr(err, 'code', '')}: {(getattr(err, 'message', None) or str(err))[:120]}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Gemini key and model IDs")
    parser.add_argument("--ping", action="store_true", help="send a tiny prompt to each configured model")
    args = parser.parse_args()
    try:
        client = get_client()
    except GeminiNotConfigured as err:
        print(f"Not configured: {err}")
        return 2
    names = available_models(client)
    print(f"{len(names)} Gemini models available to this key:")
    for n in names:
        print("  ", n)
    configured = {"extract": settings.model_extract, "reason": settings.model_reason}
    print("\nConfigured models:")
    for role, model in configured.items():
        print(f"  {role:8} {model:28} {'listed' if model in names else 'NOT LISTED'}")
    print(f"  fallback {', '.join(settings.fallback_models)}")
    if args.ping:
        print("\nPing:")
        for model in dict.fromkeys([*model_chain(settings.model_reason), settings.model_extract]):
            print(f"  {model:28} {ping(client, model)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
