"""Long-term memory (stretch goal): a LangGraph ``Store`` that remembers the user's optional
preferences between runs.

What is remembered: ``currency``, ``work_mode`` and ``experience_level``, but only values the user
actually typed. They are filled in on a later request that leaves them empty, and always announced
in the run notes. Nothing else (roles, locations, postings, results) is stored here.

Memory is best-effort: a store failure is logged and the run continues without it.
"""
from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from scout.models import HiringRequest

logger = logging.getLogger(__name__)

DEFAULT_USER = "default"  # the web app has no login, so everything is stored for one local user
PREFERENCE_FIELDS: Tuple[str, ...] = ("currency", "work_mode", "experience_level")
_KEY = "defaults"


def namespace(user_id: str) -> Tuple[str, str]:
    return ("preferences", user_id or DEFAULT_USER)


def make_sqlite_store(path: str):
    """A SQLite-backed Store so preferences survive a restart (separate file from the checkpoints)."""
    from langgraph.store.sqlite import SqliteStore

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    store = SqliteStore(conn)
    store.setup()
    return store


def load_preferences(store: Any, user_id: str) -> Dict[str, str]:
    if store is None:
        return {}
    try:
        item = store.get(namespace(user_id), _KEY)
    except Exception:  # noqa: BLE001 - memory must never break a run
        logger.warning("Could not read saved preferences.", exc_info=True)
        return {}
    value = getattr(item, "value", None) or {}
    return {k: str(v) for k, v in value.items() if k in PREFERENCE_FIELDS and v}


def save_preferences(store: Any, user_id: str, prefs: Dict[str, str]) -> None:
    if store is None:
        return
    clean = {k: v for k, v in prefs.items() if k in PREFERENCE_FIELDS and v}
    try:
        store.put(namespace(user_id), _KEY, clean)
    except Exception:  # noqa: BLE001
        logger.warning("Could not save preferences.", exc_info=True)


def forget_preferences(store: Any, user_id: str) -> None:
    if store is None:
        return
    try:
        store.delete(namespace(user_id), _KEY)
    except Exception:  # noqa: BLE001
        logger.warning("Could not delete saved preferences.", exc_info=True)


def apply_preferences(request: HiringRequest, saved: Dict[str, str]) -> Tuple[HiringRequest, Dict[str, str], Dict[str, str]]:
    """Fill empty optional fields from ``saved``.

    Returns (request, applied, explicit): ``applied`` came from memory, ``explicit`` was typed by the user.
    """
    data = request.model_dump()
    explicit = {f: str(data[f]) for f in PREFERENCE_FIELDS if data.get(f)}
    applied = {f: v for f, v in saved.items() if f not in explicit}
    for field, value in applied.items():
        data[field] = value
    try:
        return HiringRequest.model_validate(data), applied, explicit
    except Exception:  # noqa: BLE001 - a corrupt saved value must not break the request
        logger.warning("Ignored invalid saved preferences: %s", applied)
        return request, {}, explicit
