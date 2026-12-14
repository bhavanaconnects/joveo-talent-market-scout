"""Deployment hardening (hosts, headers) and run housekeeping (delete / clear failed)."""
import pytest
from fastapi.testclient import TestClient
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from scout import memory
from scout.web.api import create_app
from scout.web.service import RunService
from tests.test_blank_answers import engineer_llm
from tests.test_graph_flow import make_app

def client(monkeypatch, *, store=None, spawn=lambda fn: fn(), hosts=None, **settings):
    graph = make_app(engineer_llm(), monkeypatch, **settings)
    svc = RunService(graph, graph.checkpointer, Command, spawn=spawn, store=store)
    return TestClient(create_app(svc, allowed_hosts=hosts or ["localhost"]),
                      base_url="http://localhost"), svc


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


def test_site_needs_no_password(monkeypatch):
    c, _ = client(monkeypatch)
    assert c.get("/").status_code == 200
    assert c.get("/api/runs").status_code == 200
    assert c.get("/healthz").json() == {"ok": True}
    assert c.get("/healthz", headers={"Host": "10.1.2.3:10000"}).status_code == 200


# housekeeping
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


# preferences API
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
