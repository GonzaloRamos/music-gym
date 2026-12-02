"""FastAPI dependency providers for settings, repository, auth context, AI gateway, and Ollama manager."""

from __future__ import annotations

from typing import Any

from fastapi import Depends, Header, Request

from app.ai.gateway import AIGateway
from app.ai.ollama_manager import OllamaManager
from app.ai.pipeline import AIPipeline
from app.core.config import Settings, get_settings
from app.core.errors import ProblemError
from app.db.postgres_repo import PostgresRepository
from app.security.auth import AuthContext, decode_access_token, require_platform_admin, require_teacher_or_admin

_default_repo = PostgresRepository()


def get_repo() -> Any:
    return _default_repo


def get_ai_gateway(
    repo: Any = Depends(get_repo),
    settings: Settings = Depends(get_settings),
) -> AIGateway:
    return AIGateway(repo, settings=settings)


def get_ai_pipeline(gateway: AIGateway = Depends(get_ai_gateway)) -> AIPipeline:
    return AIPipeline(gateway)


def get_ollama_manager(
    repo: Any = Depends(get_repo),
    settings: Settings = Depends(get_settings),
) -> OllamaManager:
    return OllamaManager(repo, settings=settings)


def get_current_user(
    request: Request,
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> AuthContext:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ProblemError(
            status=401,
            code="UNAUTHORIZED",
            title="Autenticación requerida",
            detail="Falta el header Authorization: Bearer <token>.",
        )
    token = authorization[7:].strip()
    ctx = decode_access_token(token, settings=settings)
    request.state.tenant_id = str(ctx.tenant_id)
    request.state.user_id = str(ctx.user_id)
    return ctx


def get_admin_user(ctx: AuthContext = Depends(get_current_user)) -> AuthContext:
    return require_platform_admin(ctx)


def get_teacher_user(ctx: AuthContext = Depends(get_current_user)) -> AuthContext:
    return require_teacher_or_admin(ctx)


def validate_idempotency_key(idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> str | None:
    if idempotency_key is None:
        return None
    val = idempotency_key.strip()
    if len(val) < 8 or len(val) > 128:
        raise ProblemError(
            status=422,
            code="VALIDATION_ERROR",
            title="Idempotency-Key inválido",
            detail="El header Idempotency-Key debe tener entre 8 y 128 caracteres.",
        )
    return val
