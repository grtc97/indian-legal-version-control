"""File-hash cache so sample cases load instantly and give the same answer every time.

Two layers, checked in order:
1. Runtime cache (LEXDIFF_CACHE_DIR, default .cache/): written after every live, non-degraded run.
   Local disk, so it is per Cloud Run instance and empty after each deploy.
2. Seed cache (LEXDIFF_SEED_CACHE_DIR, default data/seed_cache/): read-only results for the sample
   cases, generated with live Gemini by `backend/scripts/warm_cache.py` and shipped in the image,
   so the demo is instant from the first click after a deploy.

The key covers the file bytes, CACHE_VERSION and the configured model IDs, so changing a model
or bumping the version never serves a stale answer. For production, swap layer 1 for Firestore/GCS.
"""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from .config import CACHE_DIR, SEED_CACHE_DIR, settings
from .models import AnalysisResult

log = logging.getLogger(__name__)
CACHE_VERSION = "v6"  # bump when prompts, law data or the result schema change


def key_for(data: bytes) -> str:
    models = "|".join((settings.model_extract, settings.model_reason, settings.model_fallback))
    return hashlib.sha256(f"{CACHE_VERSION}|{models}|".encode() + data).hexdigest()


def _read(path: Path) -> AnalysisResult | None:
    if not path.exists():
        return None
    try:
        return AnalysisResult.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - a corrupt cache entry must not break analysis
        log.warning("Ignoring unreadable cache entry %s", path)
        return None


def get(key: str) -> AnalysisResult | None:
    """Runtime cache first, then the bundled seed cache."""
    for directory in (CACHE_DIR, SEED_CACHE_DIR):
        if (hit := _read(directory / f"{key}.json")) is not None:
            return hit.model_copy(update={"cached": True})
    return None


def put(key: str, result: AnalysisResult, directory: Path | None = None) -> Path | None:
    """Write a result; returns the path, or None if the disk is not writable (never raises)."""
    directory = directory or CACHE_DIR
    try:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{key}.json"
        path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
        return path
    except OSError:
        log.warning("Could not write cache entry %s in %s", key, directory)
        return None
