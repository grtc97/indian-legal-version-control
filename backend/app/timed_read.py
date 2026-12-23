"""Reads one downloaded file inside a worker process, with a time limit.

Separate processes, because reading a PDF is pure Python work: threads take turns at it, processes do not. The limit uses an alarm
signal (Linux and macOS), so one damaged or enormous file cannot hold up the rest.
"""
from __future__ import annotations

import logging
import signal

from .extract import document_text


class _OutOfTime(BaseException):
    """Not an Exception, so a reader that swallows errors cannot swallow the limit."""


def start_worker() -> None:
    """Ctrl+C is handled by the main process, and a PDF library's warnings about a strange file help nobody."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    logging.disable(logging.CRITICAL)


def _ring(*_: object) -> None:
    raise _OutOfTime


def read_text(filename: str, data: bytes, limit_s: float) -> str:
    """The file's text. Raises TimeoutError after `limit_s` seconds."""
    if not hasattr(signal, "SIGALRM"):  # Windows: no limit
        return document_text(filename, data)
    before = signal.signal(signal.SIGALRM, _ring)
    signal.setitimer(signal.ITIMER_REAL, limit_s, 1)  # rings again each second, in case a bare `except` caught the first
    try:
        return document_text(filename, data)
    except _OutOfTime:
        raise TimeoutError(f"still reading after {limit_s:g} seconds") from None
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)
