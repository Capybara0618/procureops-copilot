from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from pathlib import Path
import re
from time import perf_counter
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text as sql_text
from sqlalchemy.orm.exc import StaleDataError

from app.api.routes.auth import router as auth_router
from app.api.routes.chat import router as chat_router
from app.api.routes.evaluation import router as evaluation_router
from app.api.routes.knowledge import router as knowledge_router
from app.api.routes.projects import router as projects_router
from app.api.routes.trace import router as trace_router
from app.core.config import Settings, get_settings
from app.core.factory import create_container
from app.db.init_db import init_db


logger = logging.getLogger("procureops.http")


def create_app(settings_override: Settings | None = None) -> FastAPI:
    settings = settings_override or get_settings()
    container = create_container(settings)
    frontend_source_dir = Path(__file__).resolve().parents[1] / "frontend"
    frontend_dir = frontend_source_dir / "dist"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings.storage_dir.mkdir(parents=True, exist_ok=True)
        app.state.container = container
        init_db(container.session_factory, embedding_dimensions=settings.embedding_dimensions)
        container.agent_service.setup_checkpoints()
        container.embedding_service.ensure_ready()

        db = container.session_factory()
        try:
            container.auth_service.seed_demo_users(db)
            container.evaluation_service.seed_default_cases(db)
        finally:
            db.close()

        if settings.reranker_enabled and settings.reranker_prewarm:
            container.retrieval_service.prewarm_reranker()

        try:
            yield
        finally:
            container.agent_service.close()
            engine = container.session_factory.kw.get("bind")
            if engine is not None:
                engine.dispose()

    app = FastAPI(title=settings.app_name, lifespan=lifespan)
    app.state.container = container
    app.include_router(auth_router)
    app.include_router(knowledge_router)
    app.include_router(chat_router)
    app.include_router(trace_router)
    app.include_router(evaluation_router)
    app.include_router(projects_router)

    @app.exception_handler(StaleDataError)
    async def handle_optimistic_lock_conflict(request: Request, exc: StaleDataError) -> JSONResponse:
        logger.warning(
            "optimistic_lock_conflict path=%s request_id=%s",
            request.url.path,
            getattr(request.state, "request_id", ""),
        )
        return JSONResponse(
            status_code=409,
            content={
                "detail": "资源已被其他请求更新，请刷新后重试。",
                "error_code": "optimistic_lock_conflict",
            },
        )

    @app.middleware("http")
    async def disable_frontend_cache(request: Request, call_next):
        started = perf_counter()
        incoming_request_id = request.headers.get("X-Request-ID", "").strip()
        safe_request_id = re.sub(r"[^A-Za-z0-9._:-]", "", incoming_request_id)[:64]
        request_id = safe_request_id or str(uuid.uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        duration_ms = round((perf_counter() - started) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time-Ms"] = str(duration_ms)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; font-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; "
            "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
        )
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        logger.info(
            "request_complete method=%s path=%s status=%s duration_ms=%s request_id=%s",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
            request_id,
        )
        if request.url.path.startswith("/app"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    if frontend_dir.exists():
        app.mount("/app", StaticFiles(directory=frontend_dir, html=True), name="frontend")

    @app.get("/")
    def root():
        if not frontend_dir.exists():
            return JSONResponse(
                status_code=503,
                content={
                    "status": "frontend_not_built",
                    "detail": "Run 'npm ci && npm run build' in frontend/ or use the Vite development server.",
                },
            )
        return RedirectResponse(url="/app/")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "app": settings.app_name}

    @app.get("/ready")
    def ready():
        db = container.session_factory()
        try:
            db.execute(sql_text("SELECT 1"))
            database_status = "ready"
        except Exception as exc:
            logger.exception("readiness_database_failed")
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready", "database": "unavailable", "error": type(exc).__name__},
            )
        finally:
            db.close()

        cache_stats = container.retrieval_service.cache_stats()
        embedding_status = container.embedding_service.runtime_info()
        task_queue_status = container.task_dispatcher.runtime_info()
        if task_queue_status.get("mode") == "redis_rq" and task_queue_status.get("available") is False:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "not_ready",
                    "database": database_status,
                    "task_queue": task_queue_status,
                },
            )
        return {
            "status": "ready",
            "database": database_status,
            "retrieval_cache": cache_stats.get("backend", "memory"),
            "task_queue": task_queue_status,
            "llm": container.agent_service.llm_client.runtime_info(),
            "embedding": embedding_status,
        }

    return app


app = create_app()
