"""Test doubles: a scripted fake LLM and a fake Adzuna HTTP server."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

import httpx
from langchain_core.messages import AIMessage

from scout.tools.adzuna import AdzunaClient


class _Structured:
    def __init__(self, llm: "FakeLLM", schema: Any) -> None:
        self.llm, self.schema = llm, schema

    def invoke(self, messages: Any) -> Any:
        queue = self.llm.structured.get(self.schema.__name__, [])
        self.llm.calls.append(self.schema.__name__)
        if not queue:
            raise RuntimeError(f"no scripted response left for {self.schema.__name__}")
        item = queue.pop(0) if len(queue) > 1 else queue[0]  # last item repeats
        if isinstance(item, Exception):
            raise item
        if isinstance(item, dict):
            return self.schema.model_validate(item)  # may raise = malformed output
        return item


class _Tools:
    def __init__(self, llm: "FakeLLM") -> None:
        self.llm = llm

    def invoke(self, messages: Any) -> AIMessage:
        self.llm.calls.append("tools")
        if isinstance(self.llm.tool_calls, Exception):
            raise self.llm.tool_calls
        return AIMessage(content="", tool_calls=list(self.llm.tool_calls or []))


class FakeLLM:
    def __init__(self, structured: Optional[Dict[str, List[Any]]] = None,
                 tool_calls: Any = None) -> None:
        self.structured = {k: list(v) for k, v in (structured or {}).items()}
        self.tool_calls = tool_calls
        self.calls: List[str] = []

    def with_structured_output(self, schema: Any, **_: Any) -> _Structured:
        return _Structured(self, schema)

    def bind_tools(self, tools: Any, **_: Any) -> _Tools:
        return _Tools(self)


def search_call(what: str, where: str = "Bangalore", country: str = "in", pages: int = 2, i: int = 1) -> Dict[str, Any]:
    return {"name": "search_jobs", "id": f"c{i}", "type": "tool_call",
            "args": {"what": what, "where": where, "country": country, "max_pages": pages}}


def job(job_id: str, title: str = "Data Analyst", **kw: Any) -> Dict[str, Any]:
    base = {"id": job_id, "title": title, "description": "SQL, Excel",
            "created": "2026-12-01T10:00:00Z", "company": {"display_name": f"Company {job_id}"},
            "location": {"display_name": "Bangalore"}}
    base.update(kw)
    return base


def fake_adzuna_client(count_for_days: Callable[[int], int], seen: Optional[List[httpx.Request]] = None) -> AdzunaClient:
    """Server that returns N jobs depending on max_days_old, so broadening can be tested."""

    def handler(req: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(req)
        days = int(req.url.params.get("max_days_old", 30))
        what = req.url.params.get("what", "x")
        n = count_for_days(days)
        page = int(req.url.path.rstrip("/").split("/")[-1])
        start = (page - 1) * 50
        results = [job(f"{what}-{i}", title=what.title()) for i in range(start, min(n, start + 50))]
        return httpx.Response(200, json={"count": n, "results": results})

    return AdzunaClient("app", "key", http_client=httpx.Client(transport=httpx.MockTransport(handler)),
                        results_per_page=50, request_delay=0, sleep=lambda s: None)
