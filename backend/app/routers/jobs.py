"""Async AI Jobs & Secure SSE Streaming routes (/v1/jobs/*)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse

from app.core.config import Settings, get_settings
from app.core.errors import ProblemError
from app.deps import get_current_user, get_repo
from app.security.auth import AuthContext, create_sse_ticket, decode_access_token, decode_sse_ticket

router = APIRouter()


@router.get("/v1/jobs/{job_id}", tags=["Jobs"])
async def get_job(
    job_id: UUID,
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    job = await repo.get_ai_job(ctx.tenant_id, job_id, is_platform_admin=ctx.is_platform_admin)
    if not job:
        raise ProblemError(
            status=404,
            code="NOT_FOUND",
            title="Job no encontrado",
            detail="El job solicitado no existe o pertenece a otro espacio.",
        )
    return job


@router.post("/v1/jobs/{job_id}:cancel", tags=["Jobs"])
async def cancel_job(
    job_id: UUID,
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    job = await repo.cancel_ai_job(ctx.tenant_id, job_id)
    if not job:
        raise ProblemError(
            status=404,
            code="NOT_FOUND",
            title="Job no encontrado",
            detail="No se encontró el job en tu espacio.",
        )
    return job


@router.post("/v1/jobs/{job_id}/sse-ticket", tags=["Jobs"])
async def issue_sse_ticket(
    job_id: UUID,
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    job = await repo.get_ai_job(ctx.tenant_id, job_id, is_platform_admin=ctx.is_platform_admin)
    if not job:
        raise ProblemError(
            status=404,
            code="NOT_FOUND",
            title="Job no encontrado",
            detail="No se puede emitir ticket SSE para un job inexistente o de otro espacio.",
        )
    ticket, jti, ttl = create_sse_ticket(ctx, job_id, ttl_seconds=60, settings=settings)
    await repo.store_sse_ticket(ctx.tenant_id, jti, job_id, ttl_seconds=ttl)
    return {"ticket": ticket, "expires_in": ttl}


@router.get("/v1/jobs/{job_id}/events", tags=["Jobs"])
async def stream_job_events(
    job_id: UUID,
    request: Request,
    ticket: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    repo: Any = Depends(get_repo),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    # STRICT SECURITY INVARIANT: NEVER allow access JWT in query string!
    for forbidden_q in ("token", "access_token", "jwt", "auth", "bearer"):
        if forbidden_q in request.query_params:
            raise ProblemError(
                status=401,
                code="UNAUTHORIZED",
                title="JWT en query string prohibido",
                detail="Por seguridad OWASP, nunca envíes un JWT en la URL. Usá Authorization header o ?ticket= de un solo uso.",
            )

    ctx: AuthContext
    if authorization and authorization.lower().startswith("bearer "):
        ctx = decode_access_token(authorization[7:].strip(), settings=settings)
    elif ticket:
        ctx, jti = decode_sse_ticket(ticket, expected_job_id=job_id, settings=settings)
        consumed = await repo.consume_sse_ticket(ctx.tenant_id, jti)
        if not consumed:
            raise ProblemError(
                status=401,
                code="UNAUTHORIZED",
                title="Ticket SSE ya utilizado o expirado",
                detail="Los tickets SSE son de un solo uso (60s). Solicitá uno nuevo.",
            )
    else:
        raise ProblemError(
            status=401,
            code="UNAUTHORIZED",
            title="Autenticación SSE requerida",
            detail="Se requiere Authorization: Bearer <token> o ?ticket=<single_use_ticket>.",
        )

    initial = await repo.get_ai_job(ctx.tenant_id, job_id, is_platform_admin=ctx.is_platform_admin)
    if not initial:
        raise ProblemError(
            status=404,
            code="NOT_FOUND",
            title="Job no encontrado",
            detail="El job solicitado no existe en tu espacio.",
        )

    async def _event_stream() -> AsyncIterator[str]:
        event_seq = int(last_event_id) if (last_event_id and last_event_id.isdigit()) else 0
        last_signature: tuple[str, str, int] | None = None
        elapsed_without_event = 0.0
        max_wait_s = 120.0
        waited = 0.0

        while waited <= max_wait_s:
            current = await repo.get_ai_job(ctx.tenant_id, job_id, is_platform_admin=ctx.is_platform_admin)
            if not current:
                event_seq += 1
                yield f"id: {event_seq}\nevent: error\ndata: {json.dumps({'detail': 'Job not found'})}\n\n"
                return

            sig = (current["status"], current["stage"], current["progress_pct"])
            if sig != last_signature:
                last_signature = sig
                elapsed_without_event = 0.0
                event_seq += 1
                st = current["status"]
                if st == "succeeded":
                    yield f"id: {event_seq}\nevent: completed\ndata: {json.dumps(current, ensure_ascii=False)}\n\n"
                    return
                if st == "degraded":
                    yield f"id: {event_seq}\nevent: degraded\ndata: {json.dumps(current, ensure_ascii=False)}\n\n"
                    return
                if st in ("failed", "cancelled"):
                    yield f"id: {event_seq}\nevent: error\ndata: {json.dumps(current, ensure_ascii=False)}\n\n"
                    return
                yield f"id: {event_seq}\nevent: progress\ndata: {json.dumps(current, ensure_ascii=False)}\n\n"
            elif elapsed_without_event >= 15.0:
                elapsed_without_event = 0.0
                yield ": heartbeat\n\n"

            if await request.is_disconnected():
                return

            await asyncio.sleep(0.25)
            waited += 0.25
            elapsed_without_event += 0.25

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )
