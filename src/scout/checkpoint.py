"""SQLite checkpointer so a paused run survives an API/server restart."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver


def make_sqlite_checkpointer(path: str) -> SqliteSaver:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=15)
    try:
        # WAL: readers no longer block the writer, and each commit needs far fewer disk syncs
        # (fsync is slow on Windows). NORMAL is the recommended safe setting with WAL.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
    except sqlite3.DatabaseError:  # e.g. a filesystem that cannot do WAL: keep the defaults
        pass
    return SqliteSaver(conn)
