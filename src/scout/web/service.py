"""Runs the existing graph in background threads and reads its checkpoints (stdlib only)."""
from __future__ import annotations

import logging
import sqlite3
import threading
import uuid
from typing import Any, Callable, Dict, List, Optional

from scout.memory import DEFAULT_USER, forget_preferences, load_preferences

log = logging.getLogger(__name__)


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


# Runs that ended badly and can safely be cleared. "rejected" is a deliberate user choice and stays.
CLEARABLE = ("failed", "error", "interrupted")


class RunService:
    def __init__(self, graph: Any, checkpointer: Any, command: Callable[..., Any],
                 spawn: Optional[Callable[[Callable[[], None]], None]] = None, store: Any = None) -> None:
        self.graph, self.checkpointer, self.command, self.store = graph, checkpointer, command, store
        self.spawn = spawn or (lambda fn: threading.Thread(target=fn, daemon=True).start())
        self._lock = threading.RLock()
        self._running: Dict[str, Dict[str, Any]] = {}  # thread_id -> request
        self._errors: Dict[str, str] = {}
        # thread_id -> ((latest checkpoint id, running, errored), summary row). The run list is polled
        # by the browser, so a run is only re-read when its checkpoint has actually changed.
        self._summaries: Dict[str, Any] = {}

    @staticmethod
    def _config(tid: str) -> Dict[str, Any]:
        return {"configurable": {"thread_id": tid, "user_id": DEFAULT_USER}}

    def _launch(self, tid: str, value: Any, request: Dict[str, Any]) -> None:
        """Caller holds the lock."""
        self._running[tid] = request
        self._errors.pop(tid, None)

        def work() -> None:
            try:
                self.graph.invoke(value, self._config(tid))
            except Exception as exc:  # noqa: BLE001 - details go to the redacted log only
                log.exception("Run %s failed", tid)
                self._errors[tid] = f"The run stopped unexpectedly ({type(exc).__name__})."
            finally:
                with self._lock:
                    self._running.pop(tid, None)
                self._compact(tid)

        self.spawn(work)

    def start(self, request: Dict[str, Any]) -> str:
        tid = str(uuid.uuid4())
        with self._lock:
            self._launch(tid, {"request": request}, request)
        return tid

    def get(self, tid: str) -> Dict[str, Any]:
        running = tid in self._running
        snap = self.graph.get_state(self._config(tid))
        values = snap.values or {}
        if not values and not running and tid not in self._errors:
            raise NotFound("No run with that id.")
        pause = next((i.value for t in snap.tasks for i in t.interrupts), None)
        if running:
            status, pause = "running", None
        elif tid in self._errors:
            status, pause = "error", None
        elif pause:
            status = pause["type"]  # clarification | plan_approval
        elif values.get("status") in ("rejected", "failed"):
            status = values["status"]
        elif snap.next:
            status = "interrupted"  # e.g. server restarted mid-run
        elif values.get("brief"):
            status = "completed"
        else:
            status = "failed"
        return {
            "id": tid, "status": status, "pause": pause, "error": self._errors.get(tid),
            "step": (snap.next or [None])[0],
            "updated_at": getattr(snap, "created_at", None),
            "request": values.get("request") or self._running.get(tid, {}),
            "plan": values.get("search_plan"), "stats": values.get("stats") or None,
            "brief": values.get("brief"), "notes": values.get("run_notes", []),
            "clarifications": values.get("clarifications", []),
        }

    # --- cheap run listing -------------------------------------------------------------------
    def _sql(self):
        """The saver's connection and lock when it is a SqliteSaver, else (None, None)."""
        return getattr(self.checkpointer, "conn", None), getattr(self.checkpointer, "lock", None)

    def _heads(self) -> Dict[str, str]:
        """thread_id -> newest checkpoint id. One small SQL query; nothing is deserialised.

        (Iterating ``checkpointer.list()`` instead decodes EVERY checkpoint of EVERY run just to
        learn the thread ids, which got slower with each run ever made and held the database lock.)
        """
        conn, lock = self._sql()
        if conn is not None and lock is not None:
            try:
                with lock:
                    rows = conn.execute("SELECT thread_id, MAX(checkpoint_id) FROM checkpoints "
                                        "WHERE checkpoint_ns = '' GROUP BY thread_id").fetchall()
                return {tid: cid for tid, cid in rows}
            except sqlite3.Error:  # e.g. tables not created yet: the generic path below sets them up
                log.info("Fast run listing unavailable; using the generic path.")
        heads: Dict[str, str] = {}
        for item in self.checkpointer.list(None):
            cfg = item.config["configurable"]
            heads[cfg["thread_id"]] = cfg.get("checkpoint_id", "")
        return heads

    def list(self) -> List[Dict[str, Any]]:
        heads = self._heads()
        ids = dict.fromkeys(list(self._running))
        ids.update(dict.fromkeys(heads))
        for gone in set(self._summaries) - set(ids):
            self._summaries.pop(gone, None)
        rows = []
        for tid in ids:
            key = (heads.get(tid), tid in self._running, tid in self._errors)
            cached = self._summaries.get(tid)
            if cached and cached[0] == key:
                rows.append(cached[1])
                continue
            try:
                run = self.get(tid)
            except Exception:  # noqa: BLE001 - one bad checkpoint must not hide the rest
                log.warning("Could not read run %s", tid)
                continue
            stats, brief = run["stats"] or {}, run["brief"] or {}
            row = {
                **{k: run[k] for k in ("id", "status", "updated_at", "request")},
                "postings": (stats.get("overview") or {}).get("total_relevant"),
                "outlook": (brief.get("hiring_outlook") or {}).get("label"),
            }
            self._summaries[tid] = (key, row)
            rows.append(row)
        return sorted(rows, key=lambda r: r["updated_at"] or "9999", reverse=True)

    # --- keeping the database small ----------------------------------------------------------
    def _compact(self, tid: str) -> int:
        """Keep only the newest checkpoint (and its pending writes) of one run; return rows removed.

        Every step of a run stores a full copy of its state (about 100 KB each), and nothing here reads
        history: status, resume and retry all use the newest checkpoint. Safe to call whenever the
        run is not executing (finished, paused or failed).
        """
        conn, lock = self._sql()
        if conn is None or lock is None:
            return 0
        try:
            with lock:
                row = conn.execute("SELECT MAX(checkpoint_id) FROM checkpoints WHERE thread_id=? AND checkpoint_ns=''",
                                   (tid,)).fetchone()
                keep = row[0] if row else None
                if not keep:
                    return 0
                removed = conn.execute("DELETE FROM writes WHERE thread_id=? AND checkpoint_ns='' AND checkpoint_id<>?",
                                       (tid, keep)).rowcount
                removed += conn.execute("DELETE FROM checkpoints WHERE thread_id=? AND checkpoint_ns='' AND checkpoint_id<>?",
                                        (tid, keep)).rowcount
                conn.commit()
            return removed
        except sqlite3.Error:
            log.warning("Could not compact run %s", tid)
            return 0

    def compact_all(self) -> int:
        """One-time tidy-up of runs made before compaction existed. Call at start-up, before serving."""
        removed = 0
        for tid in self._heads():
            if tid not in self._running:
                removed += self._compact(tid)
        conn, lock = self._sql()
        if removed and conn is not None and lock is not None:
            try:
                with lock:
                    conn.commit()
                    conn.execute("VACUUM")  # give the freed space back to the operating system
            except sqlite3.Error:
                log.info("Skipped VACUUM.")
        return removed

    def resume(self, tid: str, kind: str, number: int, value: Any) -> None:
        """Answer the pending pause; reject stale or double submissions."""
        with self._lock:
            if tid in self._running:
                raise Conflict("This run is already working.")
            run = self.get(tid)
            pause = run["pause"] or {}
            current = pause.get("round" if kind == "clarification" else "attempt")
            if pause.get("type") != kind or current != number:
                raise Conflict("This step has already moved on. Reload the run.")
            self._launch(tid, self.command(resume=value), run["request"])

    def retry(self, tid: str) -> None:
        with self._lock:
            run = self.get(tid)
            if run["status"] not in ("error", "interrupted"):
                raise Conflict("This run does not need a retry.")
            self._launch(tid, None, run["request"])

    def markdown(self, tid: str) -> str:
        text = (self.graph.get_state(self._config(tid)).values or {}).get("brief_markdown")
        if not text:
            raise NotFound("This run has no report.")
        return text

    # housekeeping
    def delete(self, tid: str) -> None:
        """Remove one run and its checkpoints. A run that is working right now cannot be removed."""
        with self._lock:
            if tid in self._running:
                raise Conflict("This run is still working. Wait for it to stop first.")
            self.get(tid)  # NotFound if there is no such run
            self.checkpointer.delete_thread(tid)
            self._errors.pop(tid, None)
            self._summaries.pop(tid, None)

    def clear_failed(self) -> int:
        """Delete every run that failed, errored or was interrupted. Returns how many were removed."""
        removed = 0
        for row in self.list():
            if row["status"] in CLEARABLE:
                try:
                    self.delete(row["id"])
                    removed += 1
                except (Conflict, NotFound):
                    continue
        return removed

    # long-term memory
    def preferences(self) -> Dict[str, str]:
        return load_preferences(self.store, DEFAULT_USER)

    def forget(self) -> None:
        forget_preferences(self.store, DEFAULT_USER)
