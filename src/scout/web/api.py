"""HTTP API and static frontend. API keys stay on the server."""
from __future__ import annotations

import base64
import binascii
import json
import logging
import secrets
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from scout.models import HiringRequest
from scout.web.service import Conflict, NotFound, RunService


class Answers(BaseModel):
    round: int
    answers: List[str]


class Decision(BaseModel):
    attempt: int
    action: Literal["approve", "edit", "reject"]
    plan: Optional[Dict[str, Any]] = None


def build_service() -> RunService:
    from langgraph.types import Command

    from scout.checkpoint import make_sqlite_checkpointer
    from scout.config import get_settings
    from scout.graph import build_graph
    from scout.llm import get_chat_model, get_fallback_model
    from scout.memory import make_sqlite_store
    from scout.logging_setup import configure_logging
    from scout.nodes import Deps

    settings = get_settings()
    configure_logging(settings)
    problems = settings.config_problems()
    if problems:
        raise SystemExit("Configuration problem(s):\n  - " + "\n  - ".join(problems))
    saver = make_sqlite_checkpointer(settings.checkpoint_db_path)
    store = make_sqlite_store(settings.memory_db_path) if settings.long_term_memory else None
    deps = Deps(llm=get_chat_model(), settings=settings, fallback_llm=get_fallback_model())
    service = RunService(build_graph(deps, saver, store=store), saver, Command, store=store)
    freed = service.compact_all()  # shrink history left by earlier runs, once, before serving
    if freed:
        logging.getLogger(__name__).info("Compacted old run history (%d rows removed).", freed)
    return service


LOOPBACK = {"127.0.0.1", "localhost", "::1"}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


def bind_problem(host: str, access_token: str) -> Optional[str]:
    """Why this server must not start, or None. Binding beyond this machine needs an access token,
    because every visitor would otherwise spend your Gemini and Adzuna quota."""
    if host.strip().lower() not in LOOPBACK and not access_token:
        return (f"Refusing to listen on {host!r} without a password. Set ACCESS_TOKEN in the environment "
                "(see docs/DEPLOY.md), or use WEB_HOST=127.0.0.1 for local use.")
    return None


def _password_matches(header: str, token: str) -> bool:
    """HTTP Basic: any user name, the access token as the password (browsers prompt for it natively)."""
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic":
        return False
    try:
        decoded = base64.b64decode(encoded.strip(), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return False
    _, _, password = decoded.partition(":")
    return secrets.compare_digest(password.encode("utf-8"), token.encode("utf-8"))


def create_app(service: Optional[RunService] = None, *, access_token: str = "",
               allowed_hosts: Optional[List[str]] = None) -> FastAPI:
    svc = service or build_service()
    app = FastAPI(title="Joveo Talent Market Scout", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware,
                       allowed_hosts=list(allowed_hosts or ["127.0.0.1", "localhost"]) + ["testserver"])

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Added after TrustedHost, so it runs first: platform health checks may use any Host header.
        if request.url.path == "/healthz":
            return JSONResponse({"ok": True}, headers=SECURITY_HEADERS)
        if access_token:
            if not _password_matches(request.headers.get("authorization", ""), access_token):
                return Response("Authentication required.", status_code=401, headers={
                    "WWW-Authenticate": 'Basic realm="Joveo Talent Market Scout", charset="UTF-8"', **SECURITY_HEADERS})
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    @app.exception_handler(NotFound)
    def not_found(_: Request, exc: NotFound) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, 404)

    @app.exception_handler(Conflict)
    def conflict(_: Request, exc: Conflict) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, 409)

    @app.get("/api/runs")
    def runs():
        return svc.list()

    @app.post("/api/runs", status_code=202)
    def start(body: HiringRequest):
        return {"id": svc.start(body.model_dump(mode="json"))}

    @app.get("/api/runs/{tid}")
    def run(tid: str):
        return svc.get(tid)

    @app.post("/api/runs/{tid}/clarify", status_code=202)
    def clarify(tid: str, body: Answers):
        svc.resume(tid, "clarification", body.round, body.answers)
        return {"id": tid}

    @app.post("/api/runs/{tid}/plan", status_code=202)
    def plan(tid: str, body: Decision):
        value: Dict[str, Any] = {"action": body.action}
        if body.action == "edit":
            value["plan"] = body.plan or {}
        svc.resume(tid, "plan_approval", body.attempt, value)
        return {"id": tid}

    @app.post("/api/runs/{tid}/retry", status_code=202)
    def retry(tid: str):
        svc.retry(tid)
        return {"id": tid}

    @app.post("/api/runs/clear-failed")
    def clear_failed():
        return {"deleted": svc.clear_failed()}

    @app.delete("/api/runs/{tid}", status_code=204)
    def delete_run(tid: str):
        svc.delete(tid)
        return Response(status_code=204)

    @app.get("/api/preferences")
    def preferences():
        return svc.preferences()

    @app.delete("/api/preferences", status_code=204)
    def forget_preferences():
        svc.forget()
        return Response(status_code=204)

    def download(body: str, media: str, name: str) -> Response:
        return Response(body, media_type=media,
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/runs/{tid}/report.json")
    def report_json(tid: str):
        brief = svc.get(tid)["brief"]
        if not brief:
            raise NotFound("This run has no report.")
        return download(json.dumps(brief, indent=2, ensure_ascii=False), "application/json", "brief.json")

    @app.get("/api/runs/{tid}/report.md")
    def report_md(tid: str):
        return download(svc.markdown(tid), "text/markdown; charset=utf-8", "brief.md")

    app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="web")
    return app
