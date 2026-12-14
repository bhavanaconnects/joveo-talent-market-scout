"""The run list and run history must stay cheap no matter how many runs have been made."""
import sqlite3

from langgraph.types import Command

from scout.checkpoint import make_sqlite_checkpointer
from scout.web.service import RunService
from tests.test_graph_flow import cfg, default_llm, start
from tests.test_report_graph import GOOD, make_app

REQUEST = {"role": "Data Analyst", "location": "Bangalore"}


def rows(path, table="checkpoints", tid=None):
    conn = sqlite3.connect(path)
    q = f"select count(*) from {table}" + (" where thread_id=?" if tid else "")
    n = conn.execute(q, (tid,) if tid else ()).fetchone()[0]
    conn.close()
    return n


def build(monkeypatch, tmp_path, **kw):
    path = str(tmp_path / "c.sqlite")
    saver = make_sqlite_checkpointer(path)
    app = make_app(default_llm(structured={"BriefNarrative": [GOOD]}), monkeypatch, checkpointer=saver, **kw)
    return path, saver, app, RunService(app, saver, Command, spawn=lambda fn: fn())


def test_checkpointer_uses_wal_mode(tmp_path):
    saver = make_sqlite_checkpointer(str(tmp_path / "x.sqlite"))
    assert saver.conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"


def test_listing_never_decodes_checkpoint_history(monkeypatch, tmp_path):
    path, saver, app, svc = build(monkeypatch, tmp_path)
    start(app, cfg("a")), start(app, cfg("b"))

    def forbidden(*a, **k):
        raise AssertionError("list() must not iterate every checkpoint")
    monkeypatch.setattr(saver, "list", forbidden)
    listed = svc.list()
    assert {r["id"] for r in listed} == {"a", "b"} and all(r["status"] == "completed" for r in listed)


def test_unchanged_runs_are_not_re_read(monkeypatch, tmp_path):
    _, _, app, svc = build(monkeypatch, tmp_path)
    start(app, cfg("a")), start(app, cfg("b"))
    reads = []
    original = svc.get
    monkeypatch.setattr(svc, "get", lambda tid: (reads.append(tid), original(tid))[1])
    svc.list()
    assert sorted(reads) == ["a", "b"]
    reads.clear()
    svc.list(), svc.list()
    assert reads == []  # polling the list again costs no reads

    start(app, cfg("c"))  # a new run appears: only it is read
    svc.list()
    assert reads == ["c"]


def test_finished_run_keeps_one_checkpoint_and_still_resumes(monkeypatch, tmp_path):
    path, _, _, svc = build(monkeypatch, tmp_path, require_plan_approval=True)
    tid = svc.start(REQUEST)
    run = svc.get(tid)
    assert run["status"] == "plan_approval" and run["plan"]
    assert rows(path, tid=tid) == 1  # compacted while paused

    svc.resume(tid, "plan_approval", run["pause"]["attempt"], {"action": "approve"})
    done = svc.get(tid)
    assert done["status"] == "completed" and done["brief"] and svc.markdown(tid).startswith("# Talent market brief")
    assert rows(path, tid=tid) == 1  # and again after finishing


def test_compact_all_shrinks_history_left_by_older_runs(monkeypatch, tmp_path):
    path, _, app, svc = build(monkeypatch, tmp_path)
    for name in ("a", "b", "c"):
        start(app, cfg(name))  # started outside the service, so nothing compacted them
    before = rows(path)
    assert before > 3
    before_state = {t: svc.get(t)["brief"] for t in "abc"}

    assert svc.compact_all() > 0
    assert rows(path) == 3 and rows(path, "writes") < 30
    assert {t: svc.get(t)["brief"] for t in "abc"} == before_state  # nothing a user can see changed
    assert svc.compact_all() == 0  # idempotent


def test_deleted_run_disappears_from_the_cached_list(monkeypatch, tmp_path):
    _, _, app, svc = build(monkeypatch, tmp_path)
    start(app, cfg("a")), start(app, cfg("b"))
    svc.list()
    svc.delete("a")
    assert [r["id"] for r in svc.list()] == ["b"]
