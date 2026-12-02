"""Admin Console routes: ADR-16 AI Config, H7 Ollama Model Manager, Model Registry, Telemetry & Audit Log."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from app.ai.config_store import format_ai_config_response
from app.ai.gateway import AIGateway
from app.ai.gemini_adapter import AdapterError
from app.ai.ollama_manager import OllamaManager, validate_ollama_model_name
from app.core.config import Settings, get_settings
from app.core.errors import ProblemError
from app.deps import (
    get_admin_user,
    get_ai_gateway,
    get_ollama_manager,
    get_repo,
    validate_idempotency_key,
)
from app.schemas import (
    AiConfigUpdateRequest,
    GeminiKeySetRequest,
    GeminiKeyTestRequest,
    ModelEndpointCreateRequest,
    ModelPromoteRequest,
    OllamaPullRequest,
)
from app.security.auth import AuthContext
from app.security.secret_vault import (
    encrypt_secret,
    mask_api_key,
    resolve_gemini_api_key,
    scrub_secret,
)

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
    gem_key, gem_source, gem_hint, gem_updated_at = await resolve_gemini_api_key(repo, settings)
    return format_ai_config_response(
        cfg,
        settings=settings,
        ollama_reachable=ollama_ok,
        gemini_configured=bool(gem_key),
        gemini_key_source=gem_source,
        gemini_key_hint=gem_hint,
        gemini_key_updated_at=gem_updated_at,
    )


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
    gem_key, gem_source, gem_hint, gem_updated_at = await resolve_gemini_api_key(repo, settings)
    return format_ai_config_response(
        updated,
        settings=settings,
        ollama_reachable=ollama_ok,
        gemini_configured=bool(gem_key),
        gemini_key_source=gem_source,
        gemini_key_hint=gem_hint,
        gemini_key_updated_at=gem_updated_at,
    )


@router.put("/v1/admin/ai-config/gemini-key", tags=["Admin"])
async def put_admin_gemini_key(
    body: GeminiKeySetRequest,
    ctx: AuthContext = Depends(get_admin_user),
    repo: Any = Depends(get_repo),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ciphertext = encrypt_secret(body.api_key, settings=settings)
    key_hint = mask_api_key(body.api_key)
    saved = await repo.upsert_provider_secret(
        provider="gemini",
        ciphertext=ciphertext,
        key_hint=key_hint,
        actor_user_id=ctx.user_id,
    )
    await repo.reset_provider_circuit_breakers("gemini")
    await repo.append_audit_log(
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        action="admin.gemini_key.set",
        payload={"provider": "gemini", "key_hint": key_hint},
    )
    return {
        "configured": True,
        "source": "ui_encrypted",
        "key_hint": saved["key_hint"],
        "updated_at": saved["updated_at"],
    }


@router.post("/v1/admin/ai-config/gemini-key:test", tags=["Admin"])
async def test_admin_gemini_key(
    body: GeminiKeyTestRequest | None = None,
    ctx: AuthContext = Depends(get_admin_user),
    repo: Any = Depends(get_repo),
    gateway: AIGateway = Depends(get_ai_gateway),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    cfg = await repo.get_ai_runtime_config()
    model = str(cfg.get("gemini_primary_model", settings.gemini_primary_model))
    supplied = body.api_key if body is not None else None
    if supplied:
        test_key = supplied
        source = "supplied"
    else:
        test_key, source, _, _ = await resolve_gemini_api_key(repo, settings)

    if not test_key:
        return {
            "ok": False,
            "model": model,
            "latency_ms": 0,
            "http_status": 400,
            "detail": "No hay ninguna clave de Gemini configurada ni enviada para probar.",
            "source": "none",
        }

    try:
        res = await gateway._gemini.generate(
            model=model,
            system_prompt="Respondé únicamente con la palabra OK.",
            user_prompt="ping",
            expect_json=False,
            temperature=0.0,
            max_output_tokens=8,
            api_key=test_key,
            timeout_seconds=8.0,
        )
        return {
            "ok": True,
            "model": res.model,
            "latency_ms": res.latency_ms,
            "http_status": res.http_status,
            "detail": f"Conexión verificada correctamente con {res.model} ({res.latency_ms} ms).",
            "source": source,
        }
    except AdapterError as exc:
        safe_detail = scrub_secret(str(exc), test_key)
        return {
            "ok": False,
            "model": model,
            "latency_ms": exc.latency_ms,
            "http_status": exc.http_status,
            "detail": safe_detail,
            "source": source,
        }
    except Exception as exc:
        safe_detail = scrub_secret(f"Error inesperado al probar Gemini: {exc.__class__.__name__}", test_key)
        return {
            "ok": False,
            "model": model,
            "latency_ms": 0,
            "http_status": 503,
            "detail": safe_detail,
            "source": source,
        }


@router.delete("/v1/admin/ai-config/gemini-key", tags=["Admin"])
async def delete_admin_gemini_key(
    ctx: AuthContext = Depends(get_admin_user),
    repo: Any = Depends(get_repo),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    await repo.delete_provider_secret("gemini")
    await repo.append_audit_log(
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        action="admin.gemini_key.revoked",
        payload={"provider": "gemini"},
    )
    gem_key, gem_source, gem_hint, gem_updated_at = await resolve_gemini_api_key(repo, settings)
    return {
        "configured": bool(gem_key),
        "source": gem_source,
        "key_hint": gem_hint,
        "updated_at": gem_updated_at,
    }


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
