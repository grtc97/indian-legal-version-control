"""Audit trace: time each pipeline step and record model, tool calls and data source.

The trace is returned in the API response so the UI can show a live Pipeline
Trace: which Gemini model answered, which lookup_section calls it made, whether
law data came from BigQuery or the CSV fallback, and how long each step took.
"""
from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from time import perf_counter
from typing import Any

from .models import TraceStep

log = logging.getLogger(__name__)


@contextmanager
def timed_step(steps: list[TraceStep], name: str, **fields: Any) -> Iterator[TraceStep]:
    """Append a TraceStep to `steps`, timing the block. Exceptions mark it failed and re-raise."""
    rec = TraceStep(step=name, **fields)
    start = perf_counter()
    try:
        yield rec
    except Exception:
        rec.status = "failed"
        raise
    finally:
        rec.latency_ms = int((perf_counter() - start) * 1000)
        steps.append(rec)
        log.info("trace step=%s status=%s model=%s tools=%d latency_ms=%d",
                 rec.step, rec.status, rec.model, len(rec.tool_calls), rec.latency_ms)


def _fmt_args(args: Any) -> str:
    if not isinstance(args, dict):
        return ""
    return ", ".join(str(v) for v in args.values())


def tool_calls_from_response(resp: Any) -> list[str]:
    """Read the function calls Gemini made during automatic function calling.

    The google-genai SDK keeps them in `automatic_function_calling_history`.
    Defensive: returns [] if the SDK shape differs, so the trace never breaks a request.
    """
    calls: list[str] = []
    try:
        for content in getattr(resp, "automatic_function_calling_history", None) or []:
            for part in getattr(content, "parts", None) or []:
                fc = getattr(part, "function_call", None)
                if fc is not None and getattr(fc, "name", None):
                    calls.append(f"{fc.name}({_fmt_args(getattr(fc, 'args', None))})")
    except Exception:  # noqa: BLE001 - tracing must never fail the request
        log.debug("Could not read function-call history", exc_info=True)
    return calls
