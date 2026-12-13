"""Gemini fails -> the agent switches to Ollama automatically, finishes the run, and later tries Gemini again."""
import httpx
from langgraph.checkpoint.memory import MemorySaver
from pydantic import BaseModel

from scout.config import Settings
from scout.graph import build_graph
from scout.llm import get_fallback_model, ollama_status
from scout.llm_resilience import LLMHealth
from scout.nodes import Deps
from scout.structured import invoke_structured
from scout.tools import adzuna
from tests.fakes import FakeLLM, fake_adzuna_client
from tests.test_graph_flow import cfg, default_llm, settings, start
from tests.test_llm_resilience import DAILY_ERR, UNAVAILABLE_ERR


class Thing(BaseModel):
    name: str


# ----------------------------------------------------------------- configuration
def test_ollama_is_the_default_fallback_for_gemini():
    s = Settings(_env_file=None, adzuna_app_id="a", adzuna_app_key="k", llm_provider="gemini")
    assert s.llm_fallback_provider == "ollama"
    assert type(get_fallback_model(s)).__name__ == "ChatOllama"  # built lazily: no server needed


def test_fallback_can_be_disabled_and_is_pointless_when_primary_is_ollama():
    off = Settings(_env_file=None, llm_provider="gemini", llm_fallback_provider="none")
    assert get_fallback_model(off) is None
    same = Settings(_env_file=None, llm_provider="ollama", llm_fallback_provider="ollama")
    assert get_fallback_model(same) is None


def mock_ollama(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_ollama_status_ready():
    c = mock_ollama(lambda r: httpx.Response(200, json={"models": [{"name": "qwen3:4b"}]}))
    ok, msg = ollama_status(Settings(_env_file=None), client=c)
    assert ok and "ready" in msg


def test_ollama_status_model_missing_tells_user_the_command():
    c = mock_ollama(lambda r: httpx.Response(200, json={"models": [{"name": "llama3:8b"}]}))
    ok, msg = ollama_status(Settings(_env_file=None), client=c)
    assert not ok and "ollama pull qwen3:4b" in msg


def test_ollama_status_not_running():
    def boom(request):
        raise httpx.ConnectError("refused")
    ok, msg = ollama_status(Settings(_env_file=None), client=mock_ollama(boom))
    assert not ok and "not reachable" in msg and "ollama serve" in msg


# ------------------------------------------------------- switching and switching back
def test_any_primary_failure_uses_fallback_and_says_so():
    primary = FakeLLM({"Thing": [RuntimeError("something broke")]})
    fallback = FakeLLM({"Thing": [Thing(name="from-ollama")]})
    r = invoke_structured(primary, Thing, [], fallback_llm=fallback, retries=0, sleep=lambda s: None)
    assert r.value.name == "from-ollama" and any("succeeded on fallback" in n for n in r.notes)


def test_repeated_outage_switches_then_primary_is_retried_after_cooldown():
    now = [0.0]
    health = LLMHealth(clock=lambda: now[0])
    primary = FakeLLM({"Thing": [UNAVAILABLE_ERR]})
    fallback = FakeLLM({"Thing": [Thing(name="local")]})
    kw = dict(fallback_llm=fallback, retries=1, sleep=lambda s: None, health=health)

    assert invoke_structured(primary, Thing, [], **kw).value.name == "local"
    assert len(primary.calls) == 2 and health.primary_blocked  # 2 attempts, then remembered

    invoke_structured(primary, Thing, [], **kw)
    assert len(primary.calls) == 2  # skipped while Gemini is considered down

    now[0] = 121  # cool-down over: switch back
    invoke_structured(primary, Thing, [], **kw)
    assert len(primary.calls) == 4


def test_no_fallback_means_primary_is_never_skipped():
    health = LLMHealth()
    primary = FakeLLM({"Thing": [UNAVAILABLE_ERR]})
    invoke_structured(primary, Thing, [], retries=1, sleep=lambda s: None, health=health)
    assert not health.primary_blocked  # nothing better to switch to, so keep trying it


# ------------------------------------------------------------- the whole agent
def test_full_run_completes_on_ollama_when_gemini_is_out_of_quota(monkeypatch):
    primary = FakeLLM({"ClarityAssessment": [DAILY_ERR], "SearchPlanDraft": [DAILY_ERR]}, tool_calls=DAILY_ERR)
    fallback = default_llm()  # plays the role of Ollama
    monkeypatch.setattr(adzuna, "build_client", lambda: fake_adzuna_client(lambda d: 40))
    deps = Deps(llm=primary, fallback_llm=fallback, settings=settings(), sleep=lambda s: None)
    app = build_graph(deps, MemorySaver())

    start(app, cfg("quota"))
    v = app.get_state(cfg("quota")).values
    assert v["status"] == "fetched" and len(v["postings"]) == 40 and v["stats"]["overview"]["total_relevant"] == 40
    assert primary.calls == ["ClarityAssessment"]  # Gemini tried once, then skipped for the rest of the run
    assert {"ClarityAssessment", "SearchPlanDraft", "tools"} <= set(fallback.calls)
    notes = " ".join(v["run_notes"])
    assert "daily quota exhausted" in notes and "succeeded on fallback model" in notes
    assert "Tool-calling: primary model skipped" in notes
