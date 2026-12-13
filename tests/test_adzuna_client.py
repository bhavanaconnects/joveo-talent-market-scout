import json

import httpx
import pytest

from scout.config import Settings
from scout.tools import adzuna
from scout.tools.adzuna import (
    AdzunaAPIError, AdzunaAuthError, AdzunaClient, AdzunaRateLimitError,
)

KEY = "SUPER-SECRET-KEY"


def job(i, **kw):
    base = {"id": str(i), "title": f"Data Analyst {i}", "description": "SQL",
            "created": "2026-12-01T10:00:00Z", "redirect_url": "https://x/y",
            "company": {"display_name": f"Co{i}"}, "location": {"display_name": "Bangalore"}}
    base.update(kw)
    return base


def make_client(handler, per_page=2, retries=2):
    sleeps = []
    client = AdzunaClient(
        "app", KEY, http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        results_per_page=per_page, request_delay=0, max_retries=retries,
        sleep=sleeps.append,
    )
    return client, sleeps


def page_of(request):
    return int(request.url.path.rstrip("/").split("/")[-1])


def search(client, **kw):
    return client.search(what="data analyst", where="Bangalore", country="in", **kw)


def test_pagination_stops_on_short_page():
    pages = {1: [job(1), job(2)], 2: [job(3)]}

    def handler(req):
        return httpx.Response(200, json={"count": 3, "results": pages.get(page_of(req), [])})

    client, _ = make_client(handler)
    r = search(client, max_pages=5)
    assert [p.id for p in r.postings] == ["1", "2", "3"]
    assert r.pages_fetched == 2 and r.total_available == 3


def test_empty_results_is_not_an_error():
    client, _ = make_client(lambda req: httpx.Response(200, json={"count": 0, "results": []}))
    r = search(client)
    assert r.postings == [] and r.pages_fetched == 1 and r.warnings == []


def test_predicted_flag_and_zero_salary_parsed():
    body = {"count": 3, "results": [
        job(1, salary_min=500000, salary_max=700000, salary_is_predicted="1"),
        job(2, salary_min=500000, salary_max=700000, salary_is_predicted="0"),
        job(3, salary_min=0, salary_max=0, salary_is_predicted="0"),
    ]}
    client, _ = make_client(lambda req: httpx.Response(200, json=body), per_page=50)
    p = search(client).postings
    assert p[0].salary_is_predicted and not p[0].has_disclosed_salary
    assert p[1].has_disclosed_salary
    assert p[2].salary_min is None and not p[2].has_disclosed_salary


def test_malformed_records_skipped_and_counted():
    body = {"count": 3, "results": [job(1), {"id": "2"}, "garbage"]}
    client, _ = make_client(lambda req: httpx.Response(200, json=body), per_page=50)
    r = search(client)
    assert len(r.postings) == 1 and r.invalid_skipped == 2
    assert any("malformed" in w for w in r.warnings)


def test_rate_limit_then_success_honours_retry_after():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(200, json={"count": 1, "results": [job(1)]})

    client, sleeps = make_client(handler, per_page=50)
    r = search(client)
    assert len(r.postings) == 1 and sleeps and sleeps[0] == 7.0


def test_rate_limit_exhausted_raises():
    client, _ = make_client(lambda req: httpx.Response(429), retries=1)
    with pytest.raises(AdzunaRateLimitError):
        search(client)


def test_auth_error_is_fatal_and_does_not_leak_key():
    client, _ = make_client(lambda req: httpx.Response(401))
    with pytest.raises(AdzunaAuthError) as exc:
        search(client)
    assert KEY not in str(exc.value)


def test_timeout_retries_then_fails_without_leaking_key():
    def handler(req):
        raise httpx.ReadTimeout("timed out", request=req)

    client, _ = make_client(handler, retries=1)
    with pytest.raises(AdzunaAPIError) as exc:
        search(client)
    assert KEY not in str(exc.value)


def test_later_page_failure_returns_partial_results():
    def handler(req):
        if page_of(req) == 1:
            return httpx.Response(200, json={"count": 10, "results": [job(1), job(2)]})
        return httpx.Response(500)

    client, _ = make_client(handler, retries=1)
    r = search(client, max_pages=3)
    assert len(r.postings) == 2
    assert any("Stopped at page 2" in w for w in r.warnings)


def test_non_json_response_raises():
    client, _ = make_client(lambda req: httpx.Response(200, text="<html>oops</html>"))
    with pytest.raises(AdzunaAPIError):
        search(client)


# ------------------------------------------------------------------ the tool
def tool_call(args):
    return {"name": "search_jobs", "args": args, "id": "call-1", "type": "tool_call"}


def test_tool_returns_summary_and_artifact(monkeypatch):
    body = {"count": 2, "results": [job(1), job(2)]}
    client, _ = make_client(lambda req: httpx.Response(200, json=body), per_page=50)
    monkeypatch.setattr(adzuna, "build_client", lambda: client)
    msg = adzuna.search_jobs.invoke(tool_call(
        {"what": "data analyst", "where": "Bangalore", "country": "in"}))
    summary = json.loads(msg.content)
    assert summary["ok"] and summary["postings_returned"] == 2
    assert len(msg.artifact["postings"]) == 2


def test_tool_reports_errors_instead_of_raising(monkeypatch):
    client, _ = make_client(lambda req: httpx.Response(401))
    monkeypatch.setattr(adzuna, "build_client", lambda: client)
    msg = adzuna.search_jobs.invoke(tool_call(
        {"what": "data analyst", "where": "Bangalore", "country": "in"}))
    assert json.loads(msg.content)["ok"] is False
    assert msg.artifact["error"] and msg.artifact["postings"] == []


def test_tool_rejects_bad_country():
    msg = adzuna.search_jobs.invoke(tool_call(
        {"what": "x", "where": "y", "country": "zz"}))
    assert json.loads(msg.content)["ok"] is False


def test_settings_secrets_are_hidden():
    s = Settings(adzuna_app_key="abc123", google_api_key="g-key", _env_file=None)
    assert "abc123" not in repr(s) and "g-key" not in repr(s)
