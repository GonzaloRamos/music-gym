"""Music Gym FastAPI Application Factory & Entrypoint (`uvicorn app.main:app`)."""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import Settings, get_settings
from app.core.db import db_manager
from app.core.errors import register_exception_handlers
from app.core.telemetry import telemetry
from app.routers import admin, health_auth, jobs, profile_catalog, routines, sessions_theory_teachers


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    yield
    await db_manager.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()

    app = FastAPI(
        title="Music Gym API",
        version=cfg.app_version,
        summary="Plataforma de entrenamiento musical técnico con motor determinístico MEI 5.1 e IA híbrida/local acotada (UTN FRBA Entrega 2).",
        docs_url="/docs",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["ETag", "Location", "X-Trace-Id", "Retry-After"],
    )

    @app.middleware("http")
    async def telemetry_and_trace_middleware(request: Request, call_next: Any) -> Response:
        trace_id = request.headers.get("traceparent") or uuid.uuid4().hex
        request.state.trace_id = trace_id
        t0 = time.perf_counter()
        response: Response = await call_next(request)
        latency_ms = int((time.perf_counter() - t0) * 1000)
        response.headers["X-Trace-Id"] = trace_id
        if request.url.path != "/healthz":
            telemetry.log_http_request(
                trace_id=trace_id,
                method=request.method,
                path=request.url.path,
                http_status=response.status_code,
                latency_ms=latency_ms,
                tenant_id=getattr(request.state, "tenant_id", None),
            )
        return response

    register_exception_handlers(app)

    app.include_router(health_auth.router)
    app.include_router(profile_catalog.router)
    app.include_router(routines.router)
    app.include_router(jobs.router)
    app.include_router(sessions_theory_teachers.router)
    app.include_router(admin.router)

    return app


app = create_app()
