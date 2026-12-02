"""Health, Readiness, and Pluggable Auth routes (/healthz, /readyz, /v1/auth/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.ai.config_store import compute_fallback_chain_and_level
from app.ai.ollama_manager import OllamaManager
from app.core.config import Settings, get_settings
from app.core.errors import ProblemError
from app.db.seed_data import hash_local_password, verify_local_password
from app.deps import get_admin_user, get_current_user, get_ollama_manager, get_repo
from app.engine_bridge import ENGINE_VERSION
from app.schemas import LoginRequest, RegisterRequest
from app.security.auth import AuthContext, create_access_token
from app.security.secret_vault import resolve_gemini_api_key

router = APIRouter()

# Precomputed dummy hash for constant-time timing mitigation on unknown identifiers (OWASP API2)
_DUMMY_PASSWORD_HASH = hash_local_password("mgym-dummy-timing-guard", salt="00112233445566778899aabbccddeeff")


@router.get("/healthz", tags=["Health"])
async def healthz(settings: Settings = Depends(get_settings)) -> dict[str, str]:
    return {"status": "ok", "version": settings.app_version}


@router.get("/readyz", tags=["Health"])
async def readyz(
    repo: Any = Depends(get_repo),
    ollama_mgr: OllamaManager = Depends(get_ollama_manager),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    db_ok = await repo.ping()
    if not db_ok:
        raise ProblemError(
            status=503,
            code="SERVICE_UNAVAILABLE",
            title="Base de datos no disponible",
            detail="No se pudo verificar la conexión con PostgreSQL.",
            retryable=True,
        )
    cfg = await repo.get_ai_runtime_config()
    ollama_ok = await ollama_mgr.is_reachable()
    gem_key, _, _, _ = await resolve_gemini_api_key(repo, settings)
    _, level = compute_fallback_chain_and_level(
        cfg,
        gemini_configured=bool(gem_key),
        ollama_reachable=ollama_ok,
    )
    status_val = "ready" if level != "L2" else "degraded"
    return {
        "status": status_val,
        "db": "ok",
        "engine_version": ENGINE_VERSION,
        "ai_execution_mode": str(cfg.get("execution_mode", settings.ai_execution_mode)),
        "ollama_reachable": ollama_ok,
        "effective_level": level,
    }


@router.get("/v1/auth/personas", tags=["Auth"])
async def list_auth_personas(
    ctx: AuthContext = Depends(get_admin_user),
    repo: Any = Depends(get_repo),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    if settings.auth_mode != "local":
        return {"auth_mode": "cognito", "personas": []}
    personas = await repo.list_demo_personas()
    return {"auth_mode": "local", "personas": personas}


@router.post("/v1/auth/login", tags=["Auth"])
async def login(
    body: LoginRequest,
    repo: Any = Depends(get_repo),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    if settings.auth_mode != "local":
        raise ProblemError(
            status=401,
            code="UNAUTHORIZED",
            title="Autenticación local deshabilitada",
            detail="El login local está deshabilitado cuando AUTH_MODE != local.",
        )

    raw_ident = (body.identifier or str(body.email or "")).strip()
    user_row = await repo.get_user_by_identifier(raw_ident)
    if not user_row:
        # Equalize timing against user enumeration (OWASP API2)
        verify_local_password(body.password, _DUMMY_PASSWORD_HASH)
        await repo.append_audit_log(
            tenant_id=None,
            actor_user_id=None,
            action="auth.login.failed",
            payload={"reason": "invalid_credentials"},
        )
        raise ProblemError(
            status=401,
            code="UNAUTHORIZED",
            title="Credenciales inválidas",
            detail="Usuario o contraseña incorrectos.",
        )

    if not verify_local_password(body.password, user_row.get("password_hash")):
        await repo.append_audit_log(
            tenant_id=user_row["tenant_id"],
            actor_user_id=user_row["user_id"],
            action="auth.login.failed",
            payload={"reason": "invalid_credentials"},
        )
        raise ProblemError(
            status=401,
            code="UNAUTHORIZED",
            title="Credenciales inválidas",
            detail="Usuario o contraseña incorrectos.",
        )

    ctx = AuthContext(
        user_id=user_row["user_id"],
        tenant_id=user_row["tenant_id"],
        email=user_row["email"],
        display_name=user_row["display_name"],
        role=user_row["role"],
        plan=user_row["plan"],
        tenant_name=user_row["tenant_name"],
        locale=user_row.get("locale", "es-AR"),
        note_naming=user_row.get("note_naming", "cde"),
    )
    token, expires_in = create_access_token(ctx, settings=settings)
    user_details = await repo.get_auth_user_details(ctx.tenant_id, ctx.user_id)
    await repo.append_audit_log(
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        action="auth.login.succeeded",
        payload={"role": ctx.role},
    )
    return {
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": expires_in,
        "user": user_details,
    }


@router.post("/v1/auth/register", status_code=201, tags=["Auth"])
async def register(
    body: RegisterRequest,
    repo: Any = Depends(get_repo),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    if settings.auth_mode != "local":
        raise ProblemError(
            status=401,
            code="UNAUTHORIZED",
            title="Registro local deshabilitado",
            detail="El registro local solo está habilitado en modo AUTH_MODE=local.",
        )

    pw_hash = hash_local_password(body.password)
    created = await repo.register_personal_user(
        display_name=body.display_name.strip(),
        email=str(body.email).strip().lower(),
        password_hash=pw_hash,
        instrument=body.instrument,
        level=body.level,
    )
    if created is None:
        raise ProblemError(
            status=409,
            code="VALIDATION_ERROR",
            title="Correo electrónico ya registrado",
            detail="Ya existe una cuenta registrada con ese correo electrónico.",
        )

    ctx = AuthContext(
        user_id=created["user_id"],
        tenant_id=created["tenant_id"],
        email=created["email"],
        display_name=created["display_name"],
        role=created["role"],
        plan=created["plan"],
        tenant_name=created["tenant_name"],
        locale=created.get("locale", "es-AR"),
        note_naming=created.get("note_naming", "cde"),
    )
    token, expires_in = create_access_token(ctx, settings=settings)
    user_details = await repo.get_auth_user_details(ctx.tenant_id, ctx.user_id)
    await repo.append_audit_log(
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        action="auth.register",
        payload={"instrument": body.instrument, "level": body.level},
    )
    return {
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": expires_in,
        "user": user_details,
    }


@router.get("/v1/auth/me", tags=["Auth"])
async def auth_me(
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    details = await repo.get_auth_user_details(ctx.tenant_id, ctx.user_id)
    if not details:
        raise ProblemError(
            status=401,
            code="UNAUTHORIZED",
            title="Sesión inválida",
            detail="No se encontró la membresía del usuario autenticado.",
        )
    return details
