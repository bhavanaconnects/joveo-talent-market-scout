from pydantic import BaseModel

from scout.structured import invoke_structured
from tests.fakes import FakeLLM


class Thing(BaseModel):
    name: str


def run(llm, **kw):
    return invoke_structured(llm, Thing, [], sleep=lambda s: None, **kw)


def test_success_first_try():
    r = run(FakeLLM({"Thing": [Thing(name="a")]}))
    assert r.value.name == "a" and r.notes == []


def test_malformed_then_valid_retries():
    r = run(FakeLLM({"Thing": [{"wrong": 1}, {"name": "ok"}]}))
    assert r.value.name == "ok" and any("attempt 2" in n for n in r.notes)


def test_rate_limit_waits_then_succeeds():
    waits = []
    llm = FakeLLM({"Thing": [RuntimeError("429 RESOURCE_EXHAUSTED"), Thing(name="x")]})
    r = invoke_structured(llm, Thing, [], sleep=waits.append, retry_delay=2)
    assert r.value.name == "x" and waits == [2]


def test_all_fail_returns_none_never_raises():
    r = run(FakeLLM({"Thing": [{"wrong": 1}]}), retries=1)
    assert r.value is None and r.notes and "failed" in r.notes[-1]


def test_fallback_model_used_after_primary_fails():
    primary = FakeLLM({"Thing": [{"bad": 1}]})
    fallback = FakeLLM({"Thing": [Thing(name="from-fallback")]})
    r = run(primary, fallback_llm=fallback, retries=0)
    assert r.value.name == "from-fallback" and any("fallback" in n for n in r.notes)


def test_none_result_counts_as_failure():
    class NoneLLM(FakeLLM):
        def with_structured_output(self, schema, **_):
            class _N:
                def invoke(self, m):
                    return None
            return _N()
    assert run(NoneLLM(), retries=0).value is None
