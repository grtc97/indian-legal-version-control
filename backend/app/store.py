"""Small JSON files the app writes: accounts, daily usage, lawyer sign-offs, watched cases.

On Cloud Run the folder is a private Cloud Storage bucket mounted at LEXDIFF_STORE_DIR, so it survives deploys. The service runs
as ONE instance (deploy.sh), because two instances writing the same file could lose each other's changes.
A damaged file raises instead of reading as empty: treating it as empty would let the next write erase everyone's data.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import config

log = logging.getLogger(__name__)
_locks: dict[str, threading.RLock] = defaultdict(threading.RLock)


class StoreError(RuntimeError):
    """A data file could not be read or written."""


def path_of(name: str) -> Path:
    return config.STORE_DIR / f"{name}.json"


def read(name: str) -> dict:
    """The file's content; empty if it was never written."""
    try:
        return json.loads(path_of(name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as err:
        log.exception("Cannot read the %s file", name)
        raise StoreError(f"The {name} file cannot be read") from err


def _write(name: str, data: dict) -> None:
    path = path_of(name)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, path)
    except OSError as err:
        log.exception("Cannot write the %s file", name)
        raise StoreError(f"The {name} file cannot be saved") from err


@contextmanager
def change(name: str) -> Iterator[dict]:
    """Read, let the caller edit, and save, with no other thread in between. An exception inside saves nothing."""
    with _locks[name]:
        data = read(name)
        yield data
        _write(name, data)
