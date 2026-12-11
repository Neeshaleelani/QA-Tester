"""Application factory: wires the database, storage, graph and API together.

``create_app`` takes the model and the HTTP tool as arguments so tests (and the demo
server) can run the real system with a scripted model and a fake target.
"""

import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.sqlite import SqliteSaver

from qa_agent.api.routes import router
from qa_agent.config.settings import Settings
from qa_agent.db import Repositories, init_db, make_engine, make_session_factory
from qa_agent.db.adapters import SqlEventSink, SqlEvidenceStore, SqlReportStore
from qa_agent.graph import GraphDeps, build_graph
from qa_agent.graph.serde import checkpoint_serde
from qa_agent.llm import LLM
from qa_agent.llm.factory import build_llm
from qa_agent.services.run_service import RunService, ServiceError
from qa_agent.storage.object_store import LocalObjectStore
from qa_agent.tools.http_client import make_http_client
from qa_agent.tools.repo_scanner import make_repo_scanner
from qa_agent.tools.safety import RateLimiter, SafetyWrapper
from qa_agent.tools.safety.wrapper import SecretProvider, ToolFn
from qa_agent.tools.secrets import EnvSecretProvider


def create_app(
    settings: Settings | None = None,
    *,
    llm: LLM | None = None,
    http_tool: ToolFn | None = None,
    browser_tool: ToolFn | None = None,
    repo_tool: ToolFn | None = None,
    recon: bool = True,
    secrets: SecretProvider | None = None,
) -> FastAPI:
    settings = settings or Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)

    engine = make_engine(settings.db_url)
    init_db(engine)
    repos = Repositories(make_session_factory(engine))
    objects = LocalObjectStore(settings.data_dir / "objects")

    wrapper = SafetyWrapper(
        secrets=secrets or EnvSecretProvider(),
        evidence=SqlEvidenceStore(repos, objects),
        events=SqlEventSink(repos),
        rate_limiter=RateLimiter(settings.rate_limit_interval_s),
        timeout_s=settings.tool_timeout_s,
    )
    deps = GraphDeps(
        llm=llm or build_llm(settings),
        wrapper=wrapper,
        events=SqlEventSink(repos),
        http_tool=http_tool or make_http_client(),
        browser_tool=browser_tool,
        repo_tool=repo_tool or make_repo_scanner(),
        recon=recon,
        report_store=SqlReportStore(repos, objects),
    )
    # Checkpoints live in their own SQLite file; they are what lets a crashed run resume.
    checkpoint_db = sqlite3.connect(
        settings.data_dir / "checkpoints.sqlite", check_same_thread=False
    )
    graph = build_graph(deps, checkpointer=SqliteSaver(checkpoint_db, serde=checkpoint_serde()))
    service = RunService(repos=repos, graph=graph, deps=deps, settings=settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        service.resume_unfinished()  # pick up anything a crash left half done
        yield
        service.close()
        if (close := getattr(browser_tool, "close", None)) is not None:
            close()  # frees the browser's memory
        checkpoint_db.close()
        engine.dispose()

    app = FastAPI(title=settings.app_name, lifespan=lifespan)
    app.state.settings = settings
    app.state.repos = repos
    app.state.objects = objects
    app.state.service = service
    app.include_router(router)

    @app.exception_handler(ServiceError)
    async def service_error(_, exc: ServiceError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=exc.status_code)

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str | bool]:
        return {"status": "ok", "app": settings.app_name, "llm_configured": service.llm_configured}

    # The React UI (frontend/dist) is served by this same process: nothing else to run.
    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="ui")

    return app
