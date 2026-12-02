"""JWT Authentication, Single-Use SSE Tickets, and Role-Based Access Guards."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import jwt
from jwt import InvalidTokenError

from app.core.config import Settings, get_settings
from app.core.errors import ProblemError


@dataclass(slots=True)
class AuthContext:
    user_id: UUID
    tenant_id: UUID
    email: str
    display_name: str
    role: str
    plan: str
    tenant_name: str
    locale: str = "es-AR"
    note_naming: str = "cde"

    @property
    def is_platform_admin(self) -> bool:
        return self.role == "platform_admin"

    @property
    def is_teacher_or_admin(self) -> bool:
        return self.role in {"teacher", "school_admin", "owner", "platform_admin"}


def create_access_token(ctx: AuthContext, settings: Settings | None = None) -> tuple[str, int]:
    cfg = settings or get_settings()
    now = datetime.now(timezone.utc)
    exp = now + timedelta(seconds=cfg.jwt_expires_seconds)
    payload: dict[str, Any] = {
        "sub": str(ctx.user_id),
        "tid": str(ctx.tenant_id),
        "email": ctx.email,
        "name": ctx.display_name,
        "role": ctx.role,
        "plan": ctx.plan,
        "tname": ctx.tenant_name,
        "locale": ctx.locale,
        "note_naming": ctx.note_naming,
        "typ": "access",
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, cfg.get_jwt_secret(), algorithm=cfg.jwt_algorithm)
    return token, cfg.jwt_expires_seconds


def decode_access_token(token: str, settings: Settings | None = None) -> AuthContext:
    cfg = settings or get_settings()
    try:
        payload = jwt.decode(
            token,
            cfg.get_jwt_secret(),
            algorithms=[cfg.jwt_algorithm],
            options={"require": ["sub", "tid", "role", "exp", "typ"]},
        )
    except InvalidTokenError as exc:
        raise ProblemError(
            status=401,
            code="UNAUTHORIZED",
            title="Token inválido o expirado",
            detail="Las credenciales de acceso no son válidas o expiraron.",
        ) from exc

    if payload.get("typ") != "access":
        raise ProblemError(
            status=401,
            code="UNAUTHORIZED",
            title="Tipo de token inválido",
            detail="Se requiere un Bearer access token válido.",
        )

    try:
        return AuthContext(
            user_id=UUID(str(payload["sub"])),
            tenant_id=UUID(str(payload["tid"])),
            email=str(payload.get("email", "")),
            display_name=str(payload.get("name", "")),
            role=str(payload["role"]),
            plan=str(payload.get("plan", "free")),
            tenant_name=str(payload.get("tname", "")),
            locale=str(payload.get("locale", "es-AR")),
            note_naming=str(payload.get("note_naming", "cde")),
        )
    except (ValueError, KeyError) as exc:
        raise ProblemError(
            status=401,
            code="UNAUTHORIZED",
            title="Claims de token inválidos",
            detail="El token no contiene identificadores de usuario o tenant válidos.",
        ) from exc


def create_sse_ticket(
    ctx: AuthContext,
    job_id: UUID,
    ttl_seconds: int = 60,
    settings: Settings | None = None,
) -> tuple[str, str, int]:
    """Create a short-lived single-use signed SSE ticket scoped strictly to one job_id."""
    cfg = settings or get_settings()
    now = datetime.now(timezone.utc)
    exp = now + timedelta(seconds=ttl_seconds)
    jti = uuid.uuid4().hex
    payload: dict[str, Any] = {
        "sub": str(ctx.user_id),
        "tid": str(ctx.tenant_id),
        "role": ctx.role,
        "email": ctx.email,
        "name": ctx.display_name,
        "plan": ctx.plan,
        "tname": ctx.tenant_name,
        "job_id": str(job_id),
        "typ": "sse_ticket",
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    ticket = jwt.encode(payload, cfg.get_jwt_secret(), algorithm=cfg.jwt_algorithm)
    return ticket, jti, ttl_seconds


def decode_sse_ticket(
    ticket: str,
    expected_job_id: UUID,
    settings: Settings | None = None,
) -> tuple[AuthContext, str]:
    """Validate single-use SSE ticket signature, type, expiry, and job_id binding."""
    cfg = settings or get_settings()
    try:
        payload = jwt.decode(
            ticket,
            cfg.get_jwt_secret(),
            algorithms=[cfg.jwt_algorithm],
            options={"require": ["sub", "tid", "role", "job_id", "jti", "exp", "typ"]},
        )
    except InvalidTokenError as exc:
        raise ProblemError(
            status=401,
            code="UNAUTHORIZED",
            title="Ticket SSE inválido o expirado",
            detail="El ticket SSE no es válido o venció. Solicitá uno nuevo.",
        ) from exc

    if payload.get("typ") != "sse_ticket":
        raise ProblemError(
            status=401,
            code="UNAUTHORIZED",
            title="JWT en query string rechazado",
            detail="No se permiten JWT de acceso en la URL; usá Authorization header o ticket SSE de un solo uso.",
        )

    if str(payload.get("job_id")) != str(expected_job_id):
        raise ProblemError(
            status=401,
            code="UNAUTHORIZED",
            title="Ticket SSE no corresponde al job",
            detail="El ticket SSE está vinculado a otro job.",
        )

    ctx = AuthContext(
        user_id=UUID(str(payload["sub"])),
        tenant_id=UUID(str(payload["tid"])),
        email=str(payload.get("email", "")),
        display_name=str(payload.get("name", "")),
        role=str(payload["role"]),
        plan=str(payload.get("plan", "free")),
        tenant_name=str(payload.get("tname", "")),
    )
    return ctx, str(payload["jti"])


def require_platform_admin(ctx: AuthContext) -> AuthContext:
    if not ctx.is_platform_admin:
        raise ProblemError(
            status=403,
            code="FORBIDDEN",
            title="Se requiere rol de administrador de plataforma",
            detail="Solo cuentas con rol platform_admin pueden acceder a la consola administrativa.",
        )
    return ctx


def require_teacher_or_admin(ctx: AuthContext) -> AuthContext:
    if not ctx.is_teacher_or_admin:
        raise ProblemError(
            status=403,
            code="FORBIDDEN",
            title="Se requiere rol docente o administrador",
            detail="Esta operación está restringida a docentes y administradores del espacio.",
        )
    return ctx
