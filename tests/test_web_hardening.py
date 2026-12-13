"""Deployment hardening (access token, hosts, headers) and run housekeeping (delete / clear failed)."""
import base64

import pytest
from fastapi.testclient import TestClient
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from scout import memory
from scout.web.api import _password_matches, bind_problem, create_app
from scout.web.service import RunService
from tests.test_blank_answers import engineer_llm
from tests.test_graph_flow import make_app

TOKEN = "s3cret-token"


def basic(password: str, user: str = "anyone") -> dict:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def client(monkeypatch, *, token="", store=None, spawn=lambda fn: fn(), hosts=None, **settings):
    graph = make_app(engineer_llm(), monkeypatch, **settings)
    svc = RunService(graph, graph.checkpointer, Command, spawn=spawn, store=store)
    return TestClient(create_app(svc, access_token=token, allowed_hosts=hosts or ["localhost"]),
                      base_url="http://localhost"), svc


# ---------------------------------------------------------------- access token
def test_everything_needs_the_token_when_one_is_set(monkeypatch):
    c, _ = client(monkeypatch, token=TOKEN)
    assert c.get("/").status_code == 401
    assert c.get("/api/runs").status_code == 401
    assert c.get("/api/runs", headers=basic("wrong")).status_code == 401
    assert "Basic" in c.get("/api/runs").headers["www-authenticate"]
    assert c.get("/api/runs", headers=basic(TOKEN)).status_code == 200
    assert c.get("/", headers=basic(TOKEN, user="")).status_code == 200  # any user name is fine


def test_health_check_is_open_and_nothing_leaks_without_the_token(monkeypatch):
    c, _ = client(monkeypatch, token=TOKEN)
    r = c.get("/healthz")
    assert r.status_code == 200 and r.json() == {"ok": True}
    # a platform health check may arrive with any Host header; it must still get through
    assert c.get("/healthz", headers={"Host": "10.1.2.3:10000"}).status_code == 200
    assert c.post("/api/runs", json={"role": "x", "location": "y"}).status_code == 401
    assert c.delete("/api/preferences").status_code == 401


def test_no_token_means_open_for_local_use(monkeypatch):
    c, _ = client(monkeypatch)
    assert c.get("/api/runs").status_code == 200


def test_malformed_authorization_headers_are_rejected_not_crashed():
    for bad in ["", "Basic", "Basic !!!notbase64", "Bearer abc", "Basic " + base64.b64encode(b"\xff\xfe").decode()]:
        assert _password_matches(bad, TOKEN) is False


def test_security_headers_and_no_api_docs(monkeypatch):
    c, _ = client(monkeypatch)
    r = c.get("/api/runs")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert c.get("/docs").status_code == 404 and c.get("/redoc").status_code == 404
    assert c.get("/openapi.json").status_code == 404


def test_unknown_host_header_is_refused(monkeypatch):
    c, _ = client(monkeypatch, hosts=["scout.example.com"])
    assert c.get("/api/runs", headers={"Host": "evil.example.net"}).status_code == 400
    assert c.get("/api/runs", headers={"Host": "scout.example.com"}).status_code == 200


def test_public_bind_requires_a_token():
    assert bind_problem("0.0.0.0", "") and "ACCESS_TOKEN" in bind_problem("0.0.0.0", "")
    assert bind_problem("0.0.0.0", TOKEN) is None
    assert bind_problem("127.0.0.1", "") is None and bind_problem("localhost", "") is None


# ---------------------------------------------------------------- housekeeping
def start(c, role="Engineer", location="Texas"):
    return c.post("/api/runs", json={"role": role, "location": location}).json()["id"]


def test_delete_a_run(monkeypatch):
    c, _ = client(monkeypatch)
    rid = start(c)
    assert c.delete(f"/api/runs/{rid}").status_code == 204
    assert c.get(f"/api/runs/{rid}").status_code == 404
    assert c.delete(f"/api/runs/{rid}").status_code == 404
    assert rid not in [r["id"] for r in c.get("/api/runs").json()]


def test_a_working_run_cannot_be_deleted(monkeypatch):
    c, _ = client(monkeypatch, spawn=lambda fn: None)  # the run never finishes, so it stays "running"
    rid = start(c)
    assert c.delete(f"/api/runs/{rid}").status_code == 409
    assert c.get(f"/api/runs/{rid}").json()["status"] == "running"


def test_clear_failed_removes_only_failed_runs(monkeypatch):
    c, _ = client(monkeypatch, max_clarification_rounds=0)
    failed = c.post("/api/runs", json={}).json()["id"]  # no role and no location, no questions allowed
    assert c.get(f"/api/runs/{failed}").json()["status"] == "failed"
    ok = start(c, role="Data Analyst", location="Bangalore")
    assert c.get(f"/api/runs/{ok}").json()["status"] == "completed"

    assert c.post("/api/runs/clear-failed").json() == {"deleted": 1}
    ids = [r["id"] for r in c.get("/api/runs").json()]
    assert failed not in ids and ok in ids
    assert c.post("/api/runs/clear-failed").json() == {"deleted": 0}


def test_clear_failed_keeps_runs_that_wait_for_you(monkeypatch):
    c, _ = client(monkeypatch)
    waiting = start(c)  # ambiguous request: paused on a clarification
    assert c.get(f"/api/runs/{waiting}").json()["status"] == "clarification"
    assert c.post("/api/runs/clear-failed").json() == {"deleted": 0}
    assert c.get(f"/api/runs/{waiting}").status_code == 200


# ---------------------------------------------------------------- preferences API
def test_preferences_can_be_read_and_forgotten_over_http(monkeypatch):
    store = InMemoryStore()
    memory.save_preferences(store, memory.DEFAULT_USER, {"currency": "INR"})
    c, _ = client(monkeypatch, store=store)
    assert c.get("/api/preferences").json() == {"currency": "INR"}
    assert c.delete("/api/preferences").status_code == 204
    assert c.get("/api/preferences").json() == {}


def test_preferences_endpoint_works_without_a_store(monkeypatch):
    c, _ = client(monkeypatch, store=None)
    assert c.get("/api/preferences").json() == {}
    assert c.delete("/api/preferences").status_code == 204
