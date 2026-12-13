"""Step 0 hardening: reject / invalid replies must never be treated as approval."""
from langgraph.types import Command

from tests.test_graph_flow import cfg, default_llm, make_app, pending, start


def run_to_plan(monkeypatch, thread, seen=None):
    app = make_app(default_llm(), monkeypatch, seen=seen, require_plan_approval=True)
    start(app, cfg(thread))
    assert app.get_state(cfg(thread)).next == ("approve_plan",)
    return app


def test_reject_stops_the_run_before_any_fetch(monkeypatch):
    seen = []
    app = run_to_plan(monkeypatch, "rej", seen)
    app.invoke(Command(resume={"action": "reject"}), cfg("rej"))
    snap = app.get_state(cfg("rej"))
    assert snap.next == () and snap.values["status"] == "rejected"
    assert seen == [] and not snap.values.get("postings")
    assert any("rejected" in n for n in snap.values["run_notes"])


def test_reject_as_plain_string(monkeypatch):
    app = run_to_plan(monkeypatch, "rej2")
    app.invoke(Command(resume="reject"), cfg("rej2"))
    assert app.get_state(cfg("rej2")).values["status"] == "rejected"


def test_garbage_reply_is_not_approval_and_asks_again_on_same_thread(monkeypatch):
    seen = []
    app = run_to_plan(monkeypatch, "bad", seen)
    app.invoke(Command(resume={"nonsense": 1}), cfg("bad"))
    assert app.get_state(cfg("bad")).next == ("approve_plan",) and seen == []
    payload = pending(app, cfg("bad"))[0]
    assert payload["type"] == "plan_approval" and "error" in payload and payload["attempt"] == 2

    app.invoke(Command(resume={"action": "approve"}), cfg("bad"))
    v = app.get_state(cfg("bad")).values
    assert v["status"] == "fetched" and len(seen) > 0


def test_invalid_edit_keeps_plan_and_explains(monkeypatch):
    app = run_to_plan(monkeypatch, "inv")
    original = app.get_state(cfg("inv")).values["search_plan"]
    app.invoke(Command(resume={"action": "edit", "plan": {"country": "zz"}}), cfg("inv"))
    assert app.get_state(cfg("inv")).next == ("approve_plan",)
    assert "not supported" in pending(app, cfg("inv"))[0]["error"]
    assert app.get_state(cfg("inv")).values["search_plan"] == original

    app.invoke(Command(resume={"action": "edit", "plan": {"max_days_old": 999}}), cfg("inv"))  # out of range
    assert "max_days_old" in pending(app, cfg("inv"))[0]["error"]


def test_three_invalid_replies_stop_the_run(monkeypatch):
    app = run_to_plan(monkeypatch, "three")
    for _ in range(3):
        app.invoke(Command(resume="maybe"), cfg("three"))
    snap = app.get_state(cfg("three"))
    assert snap.next == () and snap.values["status"] == "rejected"


def test_edit_accepts_comma_separated_titles_and_cleans_them(monkeypatch):
    seen = []
    app = run_to_plan(monkeypatch, "csv", seen)
    app.invoke(Command(resume={"action": "edit", "plan": {"title_variants": " Data Analyst, data analyst ,, BI Analyst "}}),
               cfg("csv"))
    plan = app.get_state(cfg("csv")).values["search_plan"]
    assert plan["title_variants"] == ["Data Analyst", "BI Analyst"]
