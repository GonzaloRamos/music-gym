"""RFC 9457 Problem Details (`application/problem+json`) exceptions and FastAPI handlers."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

PROBLEM_CONTENT_TYPE = "application/problem+json"

VALID_PROBLEM_CODES = frozenset(
    {
        "VALIDATION_ERROR",
        "VERSION_CONFLICT",
        "IDEMPOTENCY_KEY_REUSE",
        "RATE_LIMITED",
        "AI_QUOTA_EXCEEDED",
        "BUDGET_EXCEEDED",
        "UNAUTHORIZED",
        "FORBIDDEN",
        "NOT_FOUND",
        "OLLAMA_PULL_IN_PROGRESS",
        "OLLAMA_MODEL_NOT_ALLOWED",
        "UPSTREAM_TIMEOUT",
        "SERVICE_UNAVAILABLE",
    }
)


class ProblemError(Exception):
    """Domain/HTTP error rendered strictly as RFC 9457 application/problem+json."""

    def __init__(
        self,
        *,
        status: int,
        code: str,
        title: str,
        detail: str,
        retryable: bool = False,
        fallback: dict[str, Any] | None = None,
        violations: list[dict[str, str]] | None = None,
        headers: dict[str, str] | None = None,
        type_uri: str | None = None,
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code if code in VALID_PROBLEM_CODES else "VALIDATION_ERROR"
        self.title = title
        self.detail = detail
        self.retryable = retryable
        self.fallback = fallback
        self.violations = violations or []
        self.headers = headers or {}
        slug = self.code.lower().replace("_", "-")
        self.type_uri = type_uri or f"https://musicgym.app/problems/{slug}"


def get_trace_id(request: Request | None) -> str:
    if request is not None:
        existing = getattr(request.state, "trace_id", None)
        if existing:
            return str(existing)
        tp = request.headers.get("traceparent")
        if tp:
            return tp[:64]
    return uuid.uuid4().hex


def build_problem_body(
    *,
    status: int,
    code: str,
    title: str,
    detail: str,
    retryable: bool,
    trace_id: str,
    instance: str | None = None,
    fallback: dict[str, Any] | None = None,
    violations: list[dict[str, str]] | None = None,
    type_uri: str | None = None,
) -> dict[str, Any]:
    slug = code.lower().replace("_", "-")
    body: dict[str, Any] = {
        "type": type_uri or f"https://musicgym.app/problems/{slug}",
        "title": title,
        "status": status,
        "detail": detail,
        "code": code,
        "retryable": retryable,
        "fallback": fallback,
        "trace_id": trace_id,
    }
    if instance:
        body["instance"] = instance
    if violations:
        body["violations"] = violations
    return body


def register_exception_handlers(app: FastAPI) -> None:
    """Attach RFC 9457 exception handlers to the FastAPI application."""

    @app.exception_handler(ProblemError)
    async def _handle_problem(request: Request, exc: ProblemError) -> JSONResponse:
        trace_id = get_trace_id(request)
        body = build_problem_body(
            status=exc.status,
            code=exc.code,
            title=exc.title,
            detail=exc.detail,
            retryable=exc.retryable,
            trace_id=trace_id,
            instance=str(request.url.path),
            fallback=exc.fallback,
            violations=exc.violations,
            type_uri=exc.type_uri,
        )
        return JSONResponse(
            status_code=exc.status,
            content=body,
            media_type=PROBLEM_CONTENT_TYPE,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        trace_id = get_trace_id(request)
        violations = [
            {
                "code": "VALIDATION_ERROR",
                "path": ".".join(str(p) for p in err.get("loc", [])),
                "message": str(err.get("msg", "Invalid value")),
            }
            for err in exc.errors()
        ]
        body = build_problem_body(
            status=422,
            code="VALIDATION_ERROR",
            title="Error de validación de datos",
            detail="La solicitud contiene campos inválidos o fuera del contrato.",
            retryable=False,
            trace_id=trace_id,
            instance=str(request.url.path),
            violations=violations,
        )
        return JSONResponse(status_code=422, content=body, media_type=PROBLEM_CONTENT_TYPE)

    @app.exception_handler(HTTPException)
    async def _handle_http_exc(request: Request, exc: HTTPException) -> JSONResponse:
        trace_id = get_trace_id(request)
        status_map = {
            401: ("UNAUTHORIZED", "No autenticado"),
            403: ("FORBIDDEN", "Acceso denegado"),
            404: ("NOT_FOUND", "Recurso no encontrado"),
            409: ("IDEMPOTENCY_KEY_REUSE", "Conflicto de recurso"),
            412: ("VERSION_CONFLICT", "Conflicto de versión"),
            422: ("VALIDATION_ERROR", "Error de validación"),
            429: ("RATE_LIMITED", "Límite de solicitudes excedido"),
            503: ("SERVICE_UNAVAILABLE", "Servicio no disponible"),
            504: ("UPSTREAM_TIMEOUT", "Tiempo de espera agotado"),
        }
        code, title = status_map.get(exc.status_code, ("SERVICE_UNAVAILABLE", "Error HTTP"))
        body = build_problem_body(
            status=exc.status_code,
            code=code,
            title=title,
            detail=str(exc.detail),
            retryable=exc.status_code in {429, 503, 504},
            trace_id=trace_id,
            instance=str(request.url.path),
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=body,
            media_type=PROBLEM_CONTENT_TYPE,
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, _exc: Exception) -> JSONResponse:
        # Never leak stack traces, SQL errors, or secrets in production responses (OWASP API3/API8)
        trace_id = get_trace_id(request)
        body = build_problem_body(
            status=500,
            code="SERVICE_UNAVAILABLE",
            title="Error interno del servidor",
            detail="Ocurrió un error inesperado procesando la solicitud.",
            retryable=True,
            trace_id=trace_id,
            instance=str(request.url.path),
        )
        return JSONResponse(status_code=500, content=body, media_type=PROBLEM_CONTENT_TYPE)
