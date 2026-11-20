"""Pre-compute sample results with live Gemini and save them as the bundled seed cache.

The seed cache (data/seed_cache/) ships in the container, so the sample buttons are
instant and deterministic from the first click after every deploy. Only results where
no Gemini step fell back to deterministic code are saved. Re-run after changing
prompts, models, law data or CACHE_VERSION, then commit data/seed_cache/.

Usage (from backend/, costs a few cents):
    python -m scripts.warm_cache
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import cache  # noqa: E402
from app.config import SAMPLES_DIR, SEED_CACHE_DIR  # noqa: E402
from app.gemini_client import is_configured  # noqa: E402
from app.main import SAMPLES  # noqa: E402
from app.pipeline import analyze  # noqa: E402


def warm(sample_id: str, filename: str) -> str:
    path = SAMPLES_DIR / filename
    result = analyze(path.name, path.read_bytes(), use_cache=False)
    degraded = [s.step for s in result.audit_trace if s.status == "fallback" and s.model is None
                and s.step != "Law data"]
    if degraded:
        return f"SKIPPED (Gemini fell back in: {', '.join(degraded)})"
    saved = cache.put(cache.key_for(path.read_bytes()), result, directory=SEED_CACHE_DIR)
    return f"saved {saved.name if saved else '(write failed)'} in {result.total_latency_ms} ms"


def main() -> int:
    if not is_configured():
        print("Needs GEMINI_API_KEY (in .env or the environment).")
        return 2
    for sample_id, (filename, _) in SAMPLES.items():
        print(f"{sample_id:8} {warm(sample_id, filename)}", flush=True)
    print(f"\nSeed cache: {SEED_CACHE_DIR} - commit it so the deployed demo is instant.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
