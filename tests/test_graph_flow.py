"""End-to-end graph tests with a scripted LLM and a fake jobs API."""
import sqlite3
from typing import Any, Dict

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from scout.checkpoint import make_sqlite_checkpointer
from scout.config import Settings
from scout.graph import build_graph
from scout.models import ClarityAssessment, HiringRequest, SearchPlanDraft
from scout.nodes import Deps
from scout.tools import adzuna
from tests.fakes import FakeLLM, fake_adzuna_client, search_call

CLEAR = ClarityAssessment(is_clear=True)
PLAN = SearchPlanDraft(title_variants=["Data Analyst", "Business Analyst"], location="Bangalore",
                       country="in", broader_location="Karnataka")


def settings(**kw: Any) -> Settings:
    base = dict(_env_file=None, min_relevant_postings=25, adzuna_request_delay_seconds=0,
                llm_retry_delay_seconds=0, require_plan_approval=False)
    base.update(kw)
    return Settings(**base)


def make_app(llm, monkeypatch, count_for_days=lambda d: 40, seen=None, checkpointer=None, **kw):
    client = fake_adzuna_client(count_for_days, seen)
    monkeypatch.setattr(adzuna, "build_client", lambda: client)
    deps = Deps(llm=llm, settings=settings(**kw), sleep=lambda s: None)
    return build_graph(deps, checkpointer or MemorySaver())


def cfg(thread="t1") -> Dict[str, Any]:
    return {"configurable": {"thread_id": thread}}


def pending(app, config):
    return [i.value for t in app.get_state(config).tasks for i in t.interrupts]


def start(app, config, role="Data Analyst", location="Bangalore"):
    return app.invoke({"request": {"role": role, "location": location}}, config)


def default_llm(**over):
    structured = {"ClarityAssessment": [CLEAR], "SearchPlanDraft": [PLAN]}
    structured.update(over.pop("structured", {}))
    return FakeLLM(structured, tool_calls=over.pop("tool_calls", [search_call("data analyst")]))


# ----------------------------------------------------------------- tests
def test_clear_request_skips_the_pause(monkeypatch):
    app = make_app(default_llm(), monkeypatch)
    start(app, cfg())
    snap = app.get_state(cfg())
    assert snap.next == () and not pending(app, cfg())
    assert snap.values["status"] == "fetched" and snap.values["retry_count"] == 0
    assert len(snap.values["postings"]) == 40


def test_ambiguous_request_pauses_then_resumes_on_same_thread(monkeypatch):
    llm = default_llm(structured={
        "ClarityAssessment": [ClarityAssessment(is_clear=False, questions=["Which discipline?", "Whole state or a city?"]), CLEAR],
        "HiringRequest": [HiringRequest(role="software engineer", location="Austin, Texas")],
    })
    app = make_app(llm, monkeypatch)
    start(app, cfg("amb"), role="Engineer", location="Texas")

    snap = app.get_state(cfg("amb"))
    assert snap.next == ("ask_user",)
    payload = pending(app, cfg("amb"))[0]
    assert payload["type"] == "clarification" and len(payload["questions"]) == 2

    app.invoke(Command(resume=["software", "Austin"]), cfg("amb"))
    final = app.get_state(cfg("amb")).values
    assert final["request"]["role"] == "software engineer"
    assert final["clarifications"][0]["answer"] == "software"
    assert final["status"] == "fetched" and not pending(app, cfg("amb"))


def test_pause_survives_restart_with_sqlite(monkeypatch, tmp_path):
    db = str(tmp_path / "ck.sqlite")
    llm = default_llm(structured={
        "ClarityAssessment": [ClarityAssessment(is_clear=False, questions=["Which discipline?"]), CLEAR],
        "HiringRequest": [HiringRequest(role="civil engineer", location="Texas")],
    })
    app1 = make_app(llm, monkeypatch, checkpointer=make_sqlite_checkpointer(db))
    start(app1, cfg("persist"), role="Engineer", location="Texas")
    assert app1.get_state(cfg("persist")).next == ("ask_user",)

    # "restart": brand-new graph + new connection to the same database file
    llm2 = default_llm(structured={"ClarityAssessment": [CLEAR],
                                   "HiringRequest": [HiringRequest(role="civil engineer", location="Texas")]})
    app2 = make_app(llm2, monkeypatch, checkpointer=make_sqlite_checkpointer(db))
    assert app2.get_state(cfg("persist")).next == ("ask_user",)
    app2.invoke(Command(resume=["civil"]), cfg("persist"))
    assert app2.get_state(cfg("persist")).values["status"] == "fetched"


def test_vague_answers_are_capped_and_assumptions_noted(monkeypatch):
    unclear = ClarityAssessment(is_clear=False, questions=["Which discipline?"])
    llm = default_llm(structured={
        "ClarityAssessment": [unclear],  # always unclear
        "HiringRequest": [HiringRequest(role="Engineer", location="Texas")],  # answers change nothing
        "SearchPlanDraft": [SearchPlanDraft(title_variants=["Engineer"], location="Texas", country="us")],
    }, tool_calls=[search_call("engineer", "Texas", "us")])
    app = make_app(llm, monkeypatch)
    start(app, cfg("vague"), role="Engineer", location="Texas")
    app.invoke(Command(resume=["any"]), cfg("vague"))
    app.invoke(Command(resume=["whatever"]), cfg("vague"))
    final = app.get_state(cfg("vague")).values
    assert final["clarification_rounds"] == 2 and final["status"] == "fetched"
    assert any("Clarification limit" in n for n in final["run_notes"])


def test_broadens_at_most_twice_then_continues_with_what_it_has(monkeypatch):
    app = make_app(default_llm(structured={"TitleVariants": [{"variants": ["Reporting Analyst"]}]}),
                   monkeypatch, count_for_days=lambda d: 3)
    start(app, cfg("few"))
    v = app.get_state(cfg("few")).values
    assert v["retry_count"] == 2 and len(v["search_attempts"]) == 3
    assert v["status"] == "fetched" and not v["search_sufficient"]
    assert any("limited evidence" in n for n in v["run_notes"])
    assert v["search_plan"]["max_days_old"] == 90 and v["search_plan"]["location"] == "Karnataka"


def test_stops_broadening_as_soon_as_enough(monkeypatch):
    app = make_app(default_llm(), monkeypatch, count_for_days=lambda d: 5 if d <= 30 else 40)
    start(app, cfg("one"))
    v = app.get_state(cfg("one")).values
    assert v["retry_count"] == 1 and v["search_sufficient"]
    assert [a["relevant"] for a in v["search_attempts"]] == [5, 40]


def test_plan_approval_pause_and_user_edit(monkeypatch):
    seen = []
    llm = default_llm(tool_calls=[search_call("data analyst"), search_call("analytics associate", i=2)])
    app = make_app(llm, monkeypatch, seen=seen, require_plan_approval=True)
    start(app, cfg("plan"))
    assert app.get_state(cfg("plan")).next == ("approve_plan",)
    assert pending(app, cfg("plan"))[0]["type"] == "plan_approval"
    assert seen == []  # nothing fetched before approval

    app.invoke(Command(resume={"action": "edit", "plan": {"title_variants": ["Data Analyst"], "max_days_old": 14}}), cfg("plan"))
    v = app.get_state(cfg("plan")).values
    assert v["search_plan"]["max_days_old"] == 14
    assert {r.url.params["max_days_old"] for r in seen} == {"14"}


def test_model_without_tool_calls_falls_back_to_plan(monkeypatch):
    app = make_app(default_llm(tool_calls=[]), monkeypatch)
    start(app, cfg("nocall"))
    v = app.get_state(cfg("nocall")).values
    assert v["status"] == "fetched" and len(v["postings"]) > 0
    assert any("made no search_jobs calls" in n for n in v["run_notes"])


def test_model_cannot_move_the_search(monkeypatch):
    seen = []
    app = make_app(default_llm(tool_calls=[search_call("data analyst", where="Mumbai", country="us")]),
                   monkeypatch, seen=seen)
    start(app, cfg("pin"))
    assert all("/in/" in r.url.path and r.url.params["where"] == "Bangalore" for r in seen)
    assert any("enforced" in n for n in app.get_state(cfg("pin")).values["run_notes"])


def test_api_auth_failure_does_not_crash_or_retry(monkeypatch):
    import httpx
    from scout.tools.adzuna import AdzunaClient
    client = AdzunaClient("a", "k", http_client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401))),
                          request_delay=0, sleep=lambda s: None)
    monkeypatch.setattr(adzuna, "build_client", lambda: client)
    app = build_graph(Deps(llm=default_llm(), settings=settings(), sleep=lambda s: None), MemorySaver())
    start(app, cfg("auth"))
    v = app.get_state(cfg("auth")).values
    assert v["status"] == "fetched" and v["postings"] == [] and v["fetch_fatal"] and v["retry_count"] == 0
    assert any("rejected the credentials" in n for n in v["run_notes"])


def test_malformed_llm_output_falls_back_to_deterministic_path(monkeypatch):
    llm = default_llm(structured={"ClarityAssessment": [{"nonsense": True}], "SearchPlanDraft": [{"country": 5, "x": []}]})
    app = make_app(llm, monkeypatch)
    start(app, cfg("bad"))
    v = app.get_state(cfg("bad")).values
    assert v["status"] == "fetched"
    assert any("Clarity check unavailable" in n for n in v["run_notes"])
    assert any("Planner unavailable" in n for n in v["run_notes"])


def test_missing_role_is_asked_even_if_llm_says_clear(monkeypatch):
    llm = default_llm(structured={"ClarityAssessment": [CLEAR]})
    app = make_app(llm, monkeypatch)
    start(app, cfg("miss"), role="", location="Bangalore")
    assert app.get_state(cfg("miss")).next == ("ask_user",)
    assert "role" in pending(app, cfg("miss"))[0]["questions"][0].lower()


def test_unsupported_country_skips_fetch(monkeypatch):
    llm = default_llm(structured={"SearchPlanDraft": [SearchPlanDraft(title_variants=["Data Analyst"], location="Dubai", country="ae")]})
    app = make_app(llm, monkeypatch)
    start(app, cfg("ae"), location="Dubai")
    v = app.get_state(cfg("ae")).values
    assert v["status"] == "fetched" and v["postings"] == []
    assert any("not covered" in n for n in v["run_notes"])
