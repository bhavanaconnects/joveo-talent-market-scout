"""HTTP API over the real graph (scripted LLM, fake jobs API, SQLite)."""
from fastapi.testclient import TestClient
from langgraph.types import Command

from scout.checkpoint import make_sqlite_checkpointer
from scout.web.api import create_app
from scout.web.service import RunService
from tests.test_graph_flow import default_llm
from tests.test_report_graph import make_app


def test_search_approve_and_download_survives_restart(monkeypatch, tmp_path):
    def client():
        saver = make_sqlite_checkpointer(str(tmp_path / "c.sqlite"))
        graph = make_app(default_llm(), monkeypatch, checkpointer=saver, require_plan_approval=True)
        return TestClient(create_app(RunService(graph, saver, Command, spawn=lambda fn: fn())))

    first = client()
    tid = first.post("/api/runs", json={"role": "Data Analyst", "location": "Bangalore"}).json()["id"]
    second = client()  # a new process must see the paused run
    run = second.get(f"/api/runs/{tid}").json()
    assert run["status"] == "plan_approval"
    assert run["clarifications"] == []  # exposed for the assistant view; empty when nothing was asked
    body = {"attempt": run["pause"]["attempt"], "action": "approve"}
    assert second.post(f"/api/runs/{tid}/plan", json=body).status_code == 202
    assert second.get(f"/api/runs/{tid}").json()["status"] == "completed"
    assert second.post(f"/api/runs/{tid}/plan", json=body).status_code == 409
    assert second.get(f"/api/runs/{tid}/report.md").text.startswith("# Talent market brief")
    assert [r["id"] for r in second.get("/api/runs").json()] == [tid]
