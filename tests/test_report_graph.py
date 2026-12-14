"""The brief step inside the real graph (scripted LLM, fake jobs API, no network)."""
import statistics
from datetime import datetime, timezone

import httpx
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from scout import nodes
from scout.checkpoint import make_sqlite_checkpointer
from scout.models import ClarityAssessment, HiringRequest
from scout.nodes import Deps
from scout.report.schemas import BriefNarrative, InsightNarrative, MarketBrief
from scout.graph import build_graph
from scout.tools import adzuna
from scout.tools.adzuna import AdzunaClient
from tests.fakes import fake_adzuna_client, job
from tests.test_graph_flow import cfg, default_llm, pending, settings, start

FIXED_NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)

GOOD = BriefNarrative(
    summary="There are 40 relevant postings for Data Analyst in Bangalore over the last 30 days. "
            "These adverts disclose no pay, so salary advice is not possible.",
    insights=[InsightNarrative(id="demand", implication="Demand is steady enough to justify a campaign.")],
    suggested_title="Data Analyst", lead_skills=["SQL", "Excel"],
    recommendation_rationale="Data Analyst is the most common title and SQL the most requested skill.",
    outlook_reason="Few signals point to scarce talent, so hiring should be manageable.")


def make_app(llm, monkeypatch, client=None, checkpointer=None, **kw):
    monkeypatch.setattr(adzuna, "build_client", lambda: client or fake_adzuna_client(lambda d: 40))
    deps = Deps(llm=llm, settings=settings(**kw), sleep=lambda s: None, now=lambda: FIXED_NOW)
    return build_graph(deps, checkpointer or MemorySaver())


def values(app, thread):
    return app.get_state(cfg(thread)).values


def test_brief_is_written_with_llm_prose_and_matches_stats(monkeypatch):
    app = make_app(default_llm(structured={"BriefNarrative": [GOOD]}), monkeypatch)
    start(app, cfg("b1"))
    v = values(app, "b1")
    brief = MarketBrief.model_validate(v["brief"])
    assert v["status"] == "fetched" and v["brief_source"] == "llm" == brief.narrative_source
    assert brief.summary == GOOD.summary and brief.recommendations.lead_skills == ["SQL", "Excel"]
    assert brief.hiring_outlook.label == v["stats"]["outlook"]["label"]
    assert brief.run_notes.postings_analysed == len(v["postings"]) == 40
    known = {p["id"] for p in v["postings"]}
    assert all(set(i.posting_ids) <= known and i.traceable for i in brief.insights)
    assert v["brief_markdown"].startswith("# Talent market brief: Data Analyst in Bangalore")


def test_invented_numbers_from_the_llm_never_reach_the_brief(monkeypatch):
    bad = GOOD.model_copy(update={"summary": "Demand exploded by 912% last quarter. Everyone is hiring now."})
    app = make_app(default_llm(structured={"BriefNarrative": [bad]}), monkeypatch)
    start(app, cfg("b2"))
    v = values(app, "b2")
    assert "912" not in v["brief_markdown"] and "912" not in str(v["brief"])
    assert v["brief_source"] == "mixed" and any("summary" in n for n in v["brief"]["run_notes"]["notes"])


def test_llm_outage_still_produces_a_complete_brief(monkeypatch):
    app = make_app(default_llm(structured={"BriefNarrative": [RuntimeError("quota exhausted for today")]}), monkeypatch)
    start(app, cfg("b3"))
    v = values(app, "b3")
    brief = MarketBrief.model_validate(v["brief"])
    assert brief.narrative_source == "fallback" and brief.summary and brief.insights and v["status"] == "fetched"
    assert any("unavailable" in n for n in brief.run_notes.notes)


def test_empty_market_brief_is_honest(monkeypatch):
    llm = default_llm(structured={"BriefNarrative": [GOOD]})
    app = make_app(llm, monkeypatch, client=fake_adzuna_client(lambda d: 0))
    start(app, cfg("b4"))
    brief = MarketBrief.model_validate(values(app, "b4")["brief"])
    assert brief.data_available is False and brief.hiring_outlook.insufficient_evidence
    assert "No relevant postings" in brief.summary and "BriefNarrative" not in llm.calls
    assert brief.recommendations.salary_band is None and brief.recommendations.lead_skills == []


def test_analysis_failure_still_ends_with_a_no_data_brief(monkeypatch):
    app = make_app(default_llm(), monkeypatch)
    monkeypatch.setattr(nodes, "analyze_postings", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    start(app, cfg("b5"))
    v = values(app, "b5")
    brief = MarketBrief.model_validate(v["brief"])
    assert brief.data_available is False and v["stats"] == {}
    assert any("Market analysis failed" in n for n in brief.run_notes.notes)


def test_brief_survives_a_sqlite_restart(monkeypatch, tmp_path):
    db = str(tmp_path / "c.sqlite")
    app = make_app(default_llm(structured={"BriefNarrative": [GOOD]}), monkeypatch, checkpointer=make_sqlite_checkpointer(db))
    start(app, cfg("b6"))
    app2 = make_app(default_llm(), monkeypatch, checkpointer=make_sqlite_checkpointer(db))
    v = values(app2, "b6")
    assert MarketBrief.model_validate(v["brief"]).summary == GOOD.summary and "## Key insights" in v["brief_markdown"]


def test_questions_and_answers_appear_in_the_brief(monkeypatch):
    unclear = ClarityAssessment(is_clear=False, questions=["Which discipline?"])
    llm = default_llm(structured={"ClarityAssessment": [unclear, ClarityAssessment(is_clear=True)],
                                  "HiringRequest": [HiringRequest(role="civil engineer", location="Texas")],
                                  "BriefNarrative": [GOOD]})
    app = make_app(llm, monkeypatch)
    start(app, cfg("b7"), role="Engineer", location="Texas")
    assert pending(app, cfg("b7"))
    app.invoke(Command(resume=["civil"]), cfg("b7"))
    brief = MarketBrief.model_validate(values(app, "b7")["brief"])
    assert [(q.question, q.answer) for q in brief.run_notes.questions_and_answers] == [("Which discipline?", "civil")]
    assert brief.run_notes.clarification_rounds == 1


def test_salary_figures_in_the_brief_match_an_independent_calculation(monkeypatch):
    def handler(req: httpx.Request) -> httpx.Response:
        page = int(req.url.path.rstrip("/").split("/")[-1])
        items = []
        for i in range((page - 1) * 50, min(40, page * 50)):
            extra = {"salary_min": 600_000 + i * 10_000, "salary_max": 800_000 + i * 10_000,
                     "salary_is_predicted": "0"} if i % 2 == 0 else {}
            items.append(job(f"d{i}", title="Data Analyst", **extra))
        return httpx.Response(200, json={"count": 40, "results": items})

    client = AdzunaClient("a", "k", http_client=httpx.Client(transport=httpx.MockTransport(handler)),
                          results_per_page=50, request_delay=0, sleep=lambda s: None)
    app = make_app(default_llm(structured={"BriefNarrative": [GOOD]}), monkeypatch, client=client)
    start(app, cfg("b8"))
    brief = MarketBrief.model_validate(values(app, "b8")["brief"])
    mids = sorted((600_000 + i * 10_000 + 800_000 + i * 10_000) / 2 for i in range(0, 40, 2))
    comp = next(i for i in brief.insights if i.id == "compensation")
    band = brief.recommendations.salary_band
    assert comp.postings_behind == len(mids) == 20 and sorted(comp.posting_ids) == sorted(f"d{i}" for i in range(0, 40, 2))
    assert band.median == statistics.median(mids) and band.low <= band.median <= band.high
    assert comp.traceable and f"{band.median:,.0f}" in comp.finding
