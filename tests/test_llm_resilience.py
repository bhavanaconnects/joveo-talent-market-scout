from langchain_core.messages import AIMessage
from pydantic import BaseModel

from scout import nodes
from scout.config import Settings
from scout.llm_resilience import (
    DAILY, OTHER, RATE_LIMIT, UNAVAILABLE, LLMHealth, classify_llm_error, describe_error,
    suggested_delay, wait_seconds,
)
from scout.models import SearchPlan
from scout.structured import invoke_structured
from tests.fakes import FakeLLM, search_call

DAILY_ERR = RuntimeError("429 RESOURCE_EXHAUSTED. quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier")
MINUTE_ERR = RuntimeError("429 RESOURCE_EXHAUSTED. quotaId: GenerateRequestsPerMinutePerProjectPerModel. Please retry in 22.5s")
UNAVAILABLE_ERR = RuntimeError("503 UNAVAILABLE. The model is overloaded. Please try again later.")


class Thing(BaseModel):
    name: str


# ---------------------------------------------------------------- classification
def test_classification():
    assert classify_llm_error(DAILY_ERR) == DAILY
    assert classify_llm_error(MINUTE_ERR) == RATE_LIMIT
    assert classify_llm_error(RuntimeError("429 RESOURCE_EXHAUSTED")) == RATE_LIMIT  # unknown scope -> treat as retryable
    assert classify_llm_error(UNAVAILABLE_ERR) == UNAVAILABLE
    assert classify_llm_error(ValueError("schema mismatch")) == OTHER


def test_suggested_delay_formats():
    assert suggested_delay(MINUTE_ERR) == 22.5
    assert suggested_delay(RuntimeError("{'retryDelay': '39s'}")) == 39.0
    assert suggested_delay(RuntimeError("429")) is None


def test_wait_seconds_prefers_server_hint_and_is_capped():
    assert wait_seconds(MINUTE_ERR, 3.0, 0) == 23.5
    assert wait_seconds(RuntimeError("retry in 500s 429"), 3.0, 0) == 60.0
    assert wait_seconds(RuntimeError("429"), 3.0, 1) == 6.0  # linear backoff


def test_describe_error_keeps_quota_name_and_hides_secrets():
    assert "GenerateRequestsPerDayPerProjectPerModel-FreeTier" in describe_error(DAILY_ERR)
    out = describe_error(ValueError("failed GET https://x?app_key=TOPSECRET99&what=y"))
    assert "TOPSECRET99" not in out


def test_health_cooldown_expires():
    now = [0.0]
    h = LLMHealth(clock=lambda: now[0])
    assert not h.primary_blocked
    h.block_primary("daily", cooldown=100)
    assert h.primary_blocked
    now[0] = 101
    assert not h.primary_blocked  # re-probe the primary after the quota day may have reset


# ------------------------------------------------------------- invoke_structured
def test_daily_quota_does_not_retry_goes_to_fallback_and_is_remembered():
    primary = FakeLLM({"Thing": [DAILY_ERR]})
    fallback = FakeLLM({"Thing": [Thing(name="local")]})
    waits, health = [], LLMHealth()
    r = invoke_structured(primary, Thing, [], fallback_llm=fallback, retries=2, sleep=waits.append, health=health)
    assert r.value.name == "local" and primary.calls == ["Thing"] and waits == []  # exactly ONE primary call
    assert health.primary_blocked and any("daily quota" in n for n in r.notes)

    r2 = invoke_structured(primary, Thing, [], fallback_llm=fallback, retries=2, sleep=waits.append, health=health)
    assert primary.calls == ["Thing"]  # primary not touched again
    assert r2.value.name == "local" and any("skipped" in n for n in r2.notes)


def test_daily_quota_without_fallback_fails_fast_with_clear_note():
    waits = []
    r = invoke_structured(FakeLLM({"Thing": [DAILY_ERR]}), Thing, [], retries=2, sleep=waits.append)
    assert r.value is None and waits == [] and "daily quota exhausted" in r.notes[-1]


def test_per_minute_limit_waits_server_suggested_time():
    waits = []
    llm = FakeLLM({"Thing": [MINUTE_ERR, Thing(name="ok")]})
    r = invoke_structured(llm, Thing, [], sleep=waits.append, retry_delay=3)
    assert r.value.name == "ok" and waits == [23.5]


def test_no_pointless_sleep_after_final_attempt():
    waits = []
    r = invoke_structured(FakeLLM({"Thing": [MINUTE_ERR]}), Thing, [], retries=1, sleep=waits.append, retry_delay=3)
    assert r.value is None and len(waits) == 1  # old code slept after the last failure too


def test_503_is_retried_with_pause_and_no_repair_prompt():
    seen = []

    class Flaky:
        def __init__(self):
            self.n = 0

        def with_structured_output(self, schema, **_):
            outer = self

            class _S:
                def invoke(self, messages):
                    seen.append(list(messages))
                    outer.n += 1
                    if outer.n == 1:
                        raise UNAVAILABLE_ERR
                    return Thing(name="back")
            return _S()

    waits = []
    r = invoke_structured(Flaky(), Thing, [], sleep=waits.append, retry_delay=2)
    assert r.value.name == "back" and waits == [2]
    assert len(seen[1]) == len(seen[0])  # no "your reply was invalid" message was appended


# -------------------------------------------------------------- tool-calling step
def deps(llm, fallback=None, **kw):
    s = Settings(_env_file=None, adzuna_app_id="a", adzuna_app_key="k")
    return nodes.Deps(llm=llm, settings=s, fallback_llm=fallback, sleep=kw.get("sleep", lambda x: None))


PLAN = SearchPlan(title_variants=["Data Analyst", "BI Analyst"], location="Bangalore", country="in", currency="INR")


def test_tool_calling_uses_fallback_when_primary_daily_quota_exhausted():
    primary = FakeLLM(tool_calls=DAILY_ERR)
    fallback = FakeLLM(tool_calls=[search_call("Data Analyst")])
    d, notes = deps(primary, fallback), []
    calls = nodes._tool_calls_from_model(PLAN, d, notes)
    assert [c["args"]["what"] for c in calls] == ["Data Analyst"]
    assert d.health.primary_blocked and any("fallback model" in n for n in notes)
    primary_calls_before = list(primary.calls)
    nodes._tool_calls_from_model(PLAN, d, [])
    assert primary.calls == primary_calls_before  # skipped on the next call


def test_tool_calling_retries_once_on_transient_error():
    class Flaky:
        n = 0

        def bind_tools(self, tools, **_):
            outer = self

            class _T:
                def invoke(self, m):
                    outer.n += 1
                    if outer.n == 1:
                        raise UNAVAILABLE_ERR
                    return AIMessage(content="", tool_calls=[search_call("Data Analyst")])
            return _T()

    waits, notes = [], []
    calls = nodes._tool_calls_from_model(PLAN, deps(Flaky(), sleep=waits.append), notes)
    assert [c["args"]["what"] for c in calls] == ["Data Analyst"] and len(waits) == 1 and notes == []


def test_tool_calling_total_failure_runs_plan_directly_with_clear_notes():
    notes = []
    calls = nodes._tool_calls_from_model(PLAN, deps(FakeLLM(tool_calls=DAILY_ERR)), notes)
    assert [c["args"]["what"] for c in calls] == ["Data Analyst", "BI Analyst"]
    assert any("Tool-calling step failed on primary model" in n and "daily quota" in n for n in notes)
    assert "Ran the search plan directly." in notes
