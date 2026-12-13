"""Long-term memory: a LangGraph Store remembers optional preferences across runs."""
from langgraph.checkpoint.memory import MemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from scout import memory
from scout.graph import build_graph
from scout.models import HiringRequest
from scout.nodes import Deps
from tests.fakes import fake_adzuna_client
from tests.test_graph_flow import cfg, default_llm, settings
from scout.tools import adzuna


def app_with(store, monkeypatch, **kw):
    monkeypatch.setattr(adzuna, "build_client", lambda: fake_adzuna_client(lambda d: 40))
    deps = Deps(llm=default_llm(), settings=settings(**kw), sleep=lambda s: None)
    return build_graph(deps, MemorySaver(), store=store)


def run(app, thread, user="u1", **request):
    config = {"configurable": {"thread_id": thread, "user_id": user}}
    app.invoke({"request": {"role": "Data Analyst", "location": "Bangalore", **request}}, config)
    return app.get_state(config).values


def test_typed_preferences_are_saved_and_reused_on_the_next_run(monkeypatch):
    store = InMemoryStore()
    app = app_with(store, monkeypatch)
    first = run(app, "a", currency="inr", work_mode="remote")
    assert first["request"]["currency"] == "INR"
    assert memory.load_preferences(store, "u1") == {"currency": "INR", "work_mode": "remote"}

    second = run(app, "b")  # nothing typed this time
    assert second["request"]["currency"] == "INR" and second["request"]["work_mode"] == "remote"
    assert any("saved preference" in n and "currency = INR" in n for n in second["run_notes"])


def test_explicit_values_beat_memory_and_update_it(monkeypatch):
    store = InMemoryStore()
    app = app_with(store, monkeypatch)
    run(app, "a", currency="INR")
    second = run(app, "b", currency="USD")
    assert second["request"]["currency"] == "USD"
    assert not any("saved preference" in n for n in second["run_notes"])
    assert memory.load_preferences(store, "u1")["currency"] == "USD"


def test_preferences_are_per_user_and_can_be_forgotten(monkeypatch):
    store = InMemoryStore()
    app = app_with(store, monkeypatch)
    run(app, "a", user="alice", currency="INR")
    assert memory.load_preferences(store, "alice") == {"currency": "INR"}
    assert run(app, "b", user="bob")["request"]["currency"] is None  # not shared between users
    memory.forget_preferences(store, "alice")
    assert memory.load_preferences(store, "alice") == {}
    assert run(app, "c", user="alice")["request"]["currency"] is None


def test_runs_without_a_store_or_with_memory_off_still_work(monkeypatch):
    assert run(app_with(None, monkeypatch), "a", currency="INR")["status"] == "fetched"
    store = InMemoryStore()
    off = app_with(store, monkeypatch, long_term_memory=False)
    run(off, "b", currency="INR")
    assert memory.load_preferences(store, "u1") == {}


def test_a_broken_store_never_breaks_a_run(monkeypatch):
    class Broken(InMemoryStore):
        def get(self, *a, **k): raise RuntimeError("disk gone")
        def put(self, *a, **k): raise RuntimeError("disk gone")

    values = run(app_with(Broken(), monkeypatch), "a", currency="INR")
    assert values["status"] == "fetched" and values["request"]["currency"] == "INR"


def test_sqlite_store_survives_a_restart(tmp_path):
    path = str(tmp_path / "mem.sqlite")
    memory.save_preferences(memory.make_sqlite_store(path), "u1", {"currency": "GBP", "junk": "x"})
    assert memory.load_preferences(memory.make_sqlite_store(path), "u1") == {"currency": "GBP"}


def test_invalid_saved_value_is_ignored_not_fatal():
    req, applied, explicit = memory.apply_preferences(HiringRequest(role="x", location="y"), {"work_mode": "nonsense"})
    assert applied == {} and req.work_mode is None
