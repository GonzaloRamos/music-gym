"""Admin Console routes: ADR-16 AI Config, H7 Ollama Model Manager, Model Registry, Telemetry & Audit Log."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from app.ai.config_store import format_ai_config_response
from app.ai.ollama_manager import OllamaManager, validate_ollama_model_name
from app.core.config import Settings, get_settings
from app.core.errors import ProblemError
from app.deps import get_admin_user, get_ollama_manager, get_repo, validate_idempotency_key
from app.schemas import (
    AiConfigUpdateRequest,
    ModelEndpointCreateRequest,
    ModelPromoteRequest,
    OllamaPullRequest,
)
from app.security.auth import AuthContext

router = APIRouter()


@router.get("/v1/admin/ai-config", tags=["Admin"])
async def get_admin_ai_config(
    ctx: AuthContext = Depends(get_admin_user),
    repo: Any = Depends(get_repo),
    ollama_mgr: OllamaManager = Depends(get_ollama_manager),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    cfg = await repo.get_ai_runtime_config()
    ollama_ok = await ollama_mgr.is_reachable()
    return format_ai_config_response(cfg, settings=settings, ollama_reachable=ollama_ok)


@router.put("/v1/admin/ai-config", tags=["Admin"])
async def put_admin_ai_config(
    body: AiConfigUpdateRequest,
    ctx: AuthContext = Depends(get_admin_user),
    repo: Any = Depends(get_repo),
    ollama_mgr: OllamaManager = Depends(get_ollama_manager),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    updates = body.model_dump(exclude_unset=True)
    if "active_ollama_model" in updates and updates["active_ollama_model"] is not None:
        validate_ollama_model_name(updates["active_ollama_model"], require_curated=False)

    updated = await repo.update_ai_runtime_config(updates, updated_by=ctx.email)
    await repo.append_audit_log(
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        action="admin.ai_config.updated",
        payload={"changes": updates},
    )
    ollama_ok = await ollama_mgr.is_reachable()
    return format_ai_config_response(updated, settings=settings, ollama_reachable=ollama_ok)


@router.get("/v1/admin/ollama/models", tags=["Admin"])
async def get_admin_ollama_models(
    ctx: AuthContext = Depends(get_admin_user),
    ollama_mgr: OllamaManager = Depends(get_ollama_manager),
) -> dict[str, Any]:
    return await ollama_mgr.list_models()


@router.post("/v1/admin/ollama/pull", tags=["Admin"])
async def post_admin_ollama_pull(
    body: OllamaPullRequest,
    ctx: AuthContext = Depends(get_admin_user),
    ollama_mgr: OllamaManager = Depends(get_ollama_manager),
) -> StreamingResponse:
    # Validate strict allowlist + acquire single-pull lock BEFORE opening SSE stream (422 / 409)
    await ollama_mgr.acquire_pull_lock_or_raise(body.model)
    return StreamingResponse(
        ollama_mgr.stream_pull_sse(
            model=body.model,
            actor_user_id=ctx.user_id,
            tenant_id=ctx.tenant_id,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/v1/admin/models", tags=["Admin"])
async def list_admin_models(
    ctx: AuthContext = Depends(get_admin_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    items = await repo.list_model_endpoints()
    return {"items": items}


@router.post("/v1/admin/models", status_code=201, tags=["Admin"])
async def create_admin_model(
    body: ModelEndpointCreateRequest,
    idempotency_key: str | None = Depends(validate_idempotency_key),
    ctx: AuthContext = Depends(get_admin_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    created = await repo.create_model_endpoint(body.model_dump())
    await repo.append_audit_log(
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        action="admin.model.registered",
        payload={"model_key": body.model_key, "provider": body.provider},
    )
    return created


@router.post("/v1/admin/models/{model_key}:promote", tags=["Admin"])
async def promote_admin_model(
    model_key: str,
    body: ModelPromoteRequest,
    idempotency_key: str | None = Depends(validate_idempotency_key),
    ctx: AuthContext = Depends(get_admin_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    updated = await repo.promote_model_endpoint(model_key, body.target_status, body.canary_pct)
    if not updated:
        raise ProblemError(
            status=404,
            code="NOT_FOUND",
            title="Modelo no registrado",
            detail=f"No existe el endpoint '{model_key}' en el Model Registry.",
        )
    await repo.append_audit_log(
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        action="admin.model.promoted",
        payload={
            "model_key": model_key,
            "target_status": body.target_status,
            "canary_pct": body.canary_pct,
            "reason": body.reason,
        },
    )
    return updated


@router.get("/v1/admin/telemetry", tags=["Admin"])
async def get_admin_telemetry(
    ctx: AuthContext = Depends(get_admin_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    return await repo.get_telemetry_snapshot()


@router.get("/v1/admin/audit-log", tags=["Admin"])
async def get_admin_audit_log(
    limit: int = Query(default=50, ge=1, le=200),
    ctx: AuthContext = Depends(get_admin_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    return await repo.list_audit_log(limit=limit)
