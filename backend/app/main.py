"""Music Gym FastAPI Application Factory & Entrypoint (`uvicorn app.main:app`).

Supports both:
  - Stage 0 multi-container Docker Compose (Caddy + API + Worker + Postgres)
  - Unified single-service PaaS mode (H18 Render Free Tier: `AUTO_SEED_ON_BOOT`,
    `EMBEDDED_WORKER`, `SERVE_STATIC_DIR` with strict CSP + SPA fallback).
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.core.config import Settings, get_settings
from app.core.db import db_manager
from app.core.errors import ProblemError, register_exception_handlers
from app.core.telemetry import telemetry
from app.db.seed import seed_database
from app.routers import admin, health_auth, jobs, profile_catalog, routines, sessions_theory_teachers
from app.workers.runner import run_worker_loop

# Strict SPA CSP matching infra/Caddyfile (zero 'unsafe-inline' in script-src!)
_STRICT_SPA_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'wasm-unsafe-eval'; "
    "style-src 'self' 'unsafe-inline'; "
    "worker-src 'self' blob:; "
    "img-src 'self' data: blob:; "
    "media-src 'self' blob: data:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'; "
    "form-action 'self'"
)

# Swagger UI (/docs) requires Swagger CDN + inline init script
_SWAGGER_DOCS_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "font-src 'self' data: https://cdn.jsdelivr.net; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)

_API_RESERVED_PREFIXES = ("v1/", "v1", "docs", "redoc", "openapi.json", "healthz", "readyz")


def _is_api_reserved(rel_path: str) -> bool:
    clean = rel_path.lstrip("/")
    return any(clean == p or clean.startswith(p + "/") for p in _API_RESERVED_PREFIXES)


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if cfg.auto_seed_on_boot:
            counts = await seed_database(settings=cfg)
            print(json.dumps({"event": "auto_seed_on_boot_completed", "counts": counts}), flush=True)

        worker_stop: asyncio.Event | None = None
        worker_task: asyncio.Task[None] | None = None
        if cfg.embedded_worker:
            worker_stop = asyncio.Event()
            worker_task = asyncio.create_task(
                run_worker_loop(stop_event=worker_stop, install_signals=False),
                name="mgym-embedded-worker",
            )
            app.state.embedded_worker_task = worker_task
            app.state.embedded_worker_stop = worker_stop

        try:
            yield
        finally:
            if worker_stop is not None and worker_task is not None:
                worker_stop.set()
                try:
                    await asyncio.wait_for(worker_task, timeout=3.0)
                except asyncio.TimeoutError:
                    worker_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await worker_task
            await db_manager.close()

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

    static_dir_str = (cfg.serve_static_dir or "").strip()
    static_root: Path | None = Path(static_dir_str).resolve() if static_dir_str else None
    serve_spa = static_root is not None and static_root.is_dir()

    @app.middleware("http")
    async def telemetry_and_security_headers_middleware(request: Request, call_next: Any) -> Response:
        trace_id = request.headers.get("traceparent") or uuid.uuid4().hex
        request.state.trace_id = trace_id
        t0 = time.perf_counter()
        response: Response = await call_next(request)
        latency_ms = int((time.perf_counter() - t0) * 1000)
        response.headers["X-Trace-Id"] = trace_id

        if serve_spa:
            path = request.url.path
            is_docs = path == "/docs" or path.startswith("/docs/") or path == "/redoc"
            response.headers.setdefault(
                "Content-Security-Policy",
                _SWAGGER_DOCS_CSP if is_docs else _STRICT_SPA_CSP,
            )
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
            response.headers.setdefault(
                "Permissions-Policy",
                "camera=(), microphone=(), geolocation=(), payment=()",
            )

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

    if serve_spa and static_root is not None:
        index_html = static_root / "index.html"

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa_static(full_path: str) -> Response:
            if _is_api_reserved(full_path):
                raise ProblemError(
                    status=404,
                    code="NOT_FOUND",
                    title="Recurso no encontrado",
                    detail="La ruta solicitada no existe.",
                )

            rel = full_path.lstrip("/")
            if rel:
                candidate = (static_root / rel).resolve()
                # Strict path traversal prevention
                if candidate.is_relative_to(static_root) and candidate.is_file():
                    headers: dict[str, str] = {}
                    if rel.startswith("assets/"):
                        headers["Cache-Control"] = "public, max-age=31536000, immutable"
                    elif rel in ("index.html", "sw.js", "manifest.webmanifest"):
                        headers["Cache-Control"] = "no-cache"
                    return FileResponse(candidate, headers=headers)

            if index_html.is_file():
                return FileResponse(index_html, headers={"Cache-Control": "no-cache"})
            raise ProblemError(
                status=404,
                code="NOT_FOUND",
                title="Aplicación frontend no encontrada",
                detail="index.html no disponible en SERVE_STATIC_DIR.",
            )

    return app


app = create_app()
