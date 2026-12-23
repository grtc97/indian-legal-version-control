"""Daily limits, so a stranger or a bug cannot run up the Gemini bill.

Three limits, all reset at midnight India time (0 = no limit):
  LEXDIFF_DAILY_SCANS_PER_USER   documents one account may have read by Gemini
  LEXDIFF_DAILY_AI_CALLS         Gemini calls by the whole site, whoever asks (this also covers visitors who are not signed in)
  LEXDIFF_DAILY_TOKEN_BUDGET     input, output and thinking tokens. Checked by gemini_client.generate(), so command-line tools
                                 obey it too, but they count in the store folder of the computer they run on
The counts are kept in the store, so they survive a restart. The budget knows only this app: other projects on the same Gemini
balance are not counted.
If usage cannot be read, paid work stops: an outage is cheaper than an open tap. Everything rules-based keeps working.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime

from . import store
from .config import settings
from .export_docx import IST

log = logging.getLogger(__name__)
USAGE = "usage"
DAYS_KEPT = 60
SMALLEST_CALL = 3000  # tokens: instructions, a one-page document and its answer. Booked for every call until the real count is known
TOKEN_KINDS = ("tokens_input", "tokens_output", "tokens_thinking")


class LimitReached(Exception):
    """The message is safe to show."""


class BudgetReached(LimitReached):
    """Today's token budget has no room for this call."""


@dataclass
class Tokens:
    """What Gemini reported for one call, over all its turns."""
    input: int = 0
    output: int = 0
    thinking: int = 0

    @property
    def total(self) -> int:
        return self.input + self.output + self.thinking

    def add(self, other: Tokens) -> None:
        self.input += other.input
        self.output += other.output
        self.thinking += other.thinking


def _today(data: dict, day: str | None = None) -> dict:
    day = day or f"{datetime.now(IST):%Y-%m-%d}"
    for old in sorted(data)[:-DAYS_KEPT]:
        del data[old]
    today = data.setdefault(day, {"ai_calls": 0, "scans": {}})
    for kind in TOKEN_KINDS:
        today.setdefault(kind, 0)  # a day begun before tokens were counted has none
    return today


def claim_scan(username: str) -> None:
    """Count one document for this account, or refuse."""
    with store.change(USAGE) as data:
        today = _today(data)
        if settings.daily_ai_calls and today["ai_calls"] >= settings.daily_ai_calls:
            raise LimitReached("LexDiff has reached today's limit for reading documents. It resets at midnight. "
                               "The sample cases and law look-up still work.")
        used = today["scans"].get(username, 0)
        if settings.daily_scans_per_user and used >= settings.daily_scans_per_user:
            raise LimitReached(f"You have used today's {settings.daily_scans_per_user} documents. Your limit resets at midnight.")
        today["scans"][username] = used + 1


def claim_ai_call() -> None:
    """Called before every Gemini request (gemini_client.set_guard). Refusing makes that step use its rules-based fallback."""
    with store.change(USAGE) as data:
        today = _today(data)
        if settings.daily_ai_calls and today["ai_calls"] >= settings.daily_ai_calls:
            log.warning("Daily limit of %d Gemini calls reached", settings.daily_ai_calls)
            raise LimitReached("Today's AI limit is reached")
        today["ai_calls"] += 1


# ---------- the token budget ----------

_money = threading.Lock()    # one thread at a time checks and books, or 40 scans could all see the same room
_reserved = 0                # expected tokens of the calls running now
_unsaved = Tokens()          # spent, but the store could not be written: still counts, and is saved with the next call


def _tokens(today: dict) -> int:
    return sum(today[kind] for kind in TOKEN_KINDS)


def reserve(expected: int) -> None:
    """Book `expected` tokens for one Gemini call, or raise BudgetReached. Always follow with settle()."""
    global _reserved
    with _money:
        budget = settings.daily_token_budget
        if budget:
            taken = _tokens(_today(store.read(USAGE))) + _unsaved.total + _reserved
            if taken + expected > budget:
                log.warning("Daily AI budget: %d of %d tokens used or in use; this call needs about %d", taken, budget, expected)
                raise BudgetReached("Today's AI budget is reached")
        _reserved += expected


def settle(expected: int, spent: Tokens) -> None:
    """Replace the reservation with what was really used. A paid answer is never thrown away because counting it failed."""
    global _reserved, _unsaved
    with _money:
        _reserved -= expected
        _unsaved.add(spent)
        if not _unsaved.total:
            return
        try:
            with store.change(USAGE) as data:
                today = _today(data)
                for kind, used in zip(TOKEN_KINDS, (_unsaved.input, _unsaved.output, _unsaved.thinking), strict=True):
                    today[kind] += used
        except store.StoreError:
            log.error("Could not save %d used tokens; they are kept in memory for now", _unsaved.total)
        else:
            _unsaved = Tokens()


def ai_state() -> dict:
    """For /api/health. Never raises: a full budget or an unreadable count is a state to show, not a failed health check."""
    out = {"state": "on", "tokens_today": None, "daily_token_budget": settings.daily_token_budget, "resets": "midnight India time"}
    try:
        out["tokens_today"] = _tokens(_today(store.read(USAGE))) + _unsaved.total
    except store.StoreError:
        out["state"] = "paused: usage cannot be counted"
    if settings.daily_token_budget and (out["tokens_today"] or 0) + SMALLEST_CALL > settings.daily_token_budget:
        out["state"] = "paused: daily AI budget reached"
    if not settings.ai_enabled:
        out["state"] = "switched off"
    return out


def summary(username: str, whole_site: bool = False) -> dict:
    today = _today(store.read(USAGE))
    out = {"documents_today": today["scans"].get(username, 0), "documents_limit": settings.daily_scans_per_user}
    if whole_site:
        out |= {"ai_calls_today": today["ai_calls"], "ai_calls_limit": settings.daily_ai_calls,
                "tokens_today": _tokens(today), "tokens_limit": settings.daily_token_budget,
                "documents_by_account": dict(sorted(today["scans"].items()))}
    return out
