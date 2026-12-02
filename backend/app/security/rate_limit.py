"""OWASP API4 Sliding-Window Rate Limiter & FinOps Budget/Quota Guard."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.core.errors import ProblemError


@dataclass(slots=True)
class BudgetReservation:
    ledger_id: UUID | None
    reserved_usd: float
    cloud_allowed: bool
    reason: str | None = None


async def enforce_rate_limit(
    repo: Any,
    *,
    bucket_key: str,
    tenant_id: UUID | None,
    limit: int,
    window_seconds: int = 60,
) -> int:
    """Increment sliding-window counter in rate_limit_bucket and raise 429 if exceeded."""
    count, retry_after = await repo.hit_rate_limit(
        bucket_key=bucket_key,
        tenant_id=tenant_id,
        limit=limit,
        window_seconds=window_seconds,
    )
    if count > limit:
        raise ProblemError(
            status=429,
            code="RATE_LIMITED",
            title="Demasiadas solicitudes",
            detail=f"Excediste el límite de {limit} solicitudes por ventana ({window_seconds}s). Reintentá en {retry_after}s.",
            retryable=True,
            headers={"Retry-After": str(max(1, retry_after))},
        )
    return count


async def check_tenant_ai_quota(repo: Any, *, tenant_id: UUID) -> tuple[int, int]:
    """Check monthly AI job count against tenant.monthly_ai_quota."""
    used, limit = await repo.get_tenant_ai_quota(tenant_id)
    if limit > 0 and used >= limit:
        raise ProblemError(
            status=403,
            code="AI_QUOTA_EXCEEDED",
            title="Cuota mensual de IA agotada",
            detail=f"Alcanzaste tu cuota mensual de {limit} generaciones IA. Podés usar plantillas determinísticas L2 ilimitadas.",
            retryable=False,
            fallback={"strategy": "template", "endpoint": "/v1/routines:generate"},
        )
    return used, limit


async def reserve_ai_budget(
    repo: Any,
    *,
    tenant_id: UUID,
    job_id: UUID | None,
    function: str,
    model_key: str,
    estimated_usd: float,
    global_monthly_budget: float,
    global_daily_budget: float,
) -> BudgetReservation:
    """Atomically reserve FinOps budget before invoking a paid cloud model (OWASP API4)."""
    if estimated_usd <= 0.0:
        # Local Ollama and deterministic L2 cost $0.00 -> always allowed
        return BudgetReservation(ledger_id=None, reserved_usd=0.0, cloud_allowed=True)

    ledger_id, allowed, reason = await repo.reserve_cost(
        tenant_id=tenant_id,
        job_id=job_id,
        function=function,
        model_key=model_key,
        estimated_usd=estimated_usd,
        global_monthly_budget=global_monthly_budget,
        global_daily_budget=global_daily_budget,
    )
    return BudgetReservation(
        ledger_id=ledger_id,
        reserved_usd=estimated_usd if allowed else 0.0,
        cloud_allowed=allowed,
        reason=reason,
    )
