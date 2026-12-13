"""The analyze_market node inside the real graph (fake LLM + fake Adzuna, no network)."""
import json

from scout import nodes
from scout.analysis.schemas import MarketStats
from scout.checkpoint import make_sqlite_checkpointer
from tests.test_graph_flow import cfg, default_llm, make_app, start


def test_stats_are_produced_after_fetch(monkeypatch):
    app = make_app(default_llm(), monkeypatch)
    start(app, cfg("an"))
    v = app.get_state(cfg("an")).values
    stats = MarketStats.model_validate(v["stats"])
    assert stats.overview.total_relevant == len(v["postings"]) == 40
    assert stats.salary.disclosed_count == 0 and stats.salary.median is None  # fake API has no salaries
    assert stats.currency == "INR" and stats.skills.technical[0].name in {"SQL", "Excel"}
    assert v["status"] == "fetched"  # status contract of earlier phases unchanged


def test_stats_survive_sqlite_checkpoint(monkeypatch, tmp_path):
    db = str(tmp_path / "c.sqlite")
    app = make_app(default_llm(), monkeypatch, checkpointer=make_sqlite_checkpointer(db))
    start(app, cfg("sq"))
    app2 = make_app(default_llm(), monkeypatch, checkpointer=make_sqlite_checkpointer(db))
    json.dumps(app2.get_state(cfg("sq")).values["stats"])
    assert app2.get_state(cfg("sq")).values["stats"]["overview"]["total_relevant"] == 40


def test_analysis_failure_is_contained(monkeypatch):
    app = make_app(default_llm(), monkeypatch)
    monkeypatch.setattr(nodes, "analyze_postings", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    start(app, cfg("fail"))
    v = app.get_state(cfg("fail")).values
    assert v["status"] == "fetched" and v["stats"] == {} and len(v["postings"]) == 40
    assert any("Market analysis failed" in n for n in v["run_notes"])


def test_empty_fetch_still_produces_honest_stats(monkeypatch):
    app = make_app(default_llm(), monkeypatch, count_for_days=lambda d: 0)
    start(app, cfg("none"))
    stats = MarketStats.model_validate(app.get_state(cfg("none")).values["stats"])
    assert stats.overview.total_relevant == 0 and stats.outlook.insufficient_evidence
