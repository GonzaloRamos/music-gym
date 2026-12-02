"""ADR-16 Hybrid/Local AI Gateway with Circuit Breaker, FinOps Budget Guard & Retry Budget."""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass, field
from typing import Any, Callable
from uuid import UUID

from app.ai.circuit_breaker import CircuitBreaker
from app.ai.gemini_adapter import AdapterError, AdapterResult, GeminiAdapter
from app.ai.ollama_adapter import OllamaAdapter
from app.core.config import Settings, get_settings
from app.core.telemetry import telemetry
from app.security.rate_limit import reserve_ai_budget
from app.security.secret_vault import resolve_gemini_api_key


@dataclass(slots=True)
class GatewayDecision:
    succeeded: bool
    source: str  # "ai" | "template"
    provider: str  # "gemini" | "ollama" | "deterministic"
    model: str
    model_key: str
    execution_mode: str
    degradation_level: str  # "L0" | "L1" | "L2"
    degraded: bool
    degraded_reason: str | None
    text: str | None = None
    parsed_json: dict[str, Any] | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    cost_usd: float = 0.0
    data_egress: bool = False
    fallback_chain_trace: list[dict[str, Any]] = field(default_factory=list)


class AIGateway:
    """Enforces exact ADR-16 routing, kill switch, circuit breakers, retry budget, and FinOps ledger."""

    MAX_RETRIES_RETRYABLE = 1
    ESTIMATED_GEMINI_CALL_USD = 0.0020

    def __init__(
        self,
        repo: Any,
        *,
        settings: Settings | None = None,
        gemini: GeminiAdapter | None = None,
        ollama: OllamaAdapter | None = None,
        retry_base_delay_s: float = 0.15,
    ) -> None:
        self._repo = repo
        self._settings = settings or get_settings()
        self._gemini = gemini or GeminiAdapter(settings=self._settings)
        self._ollama = ollama or OllamaAdapter(settings=self._settings)
        self._breaker = CircuitBreaker(repo)
        self._retry_base_delay_s = retry_base_delay_s

    async def execute(
        self,
        *,
        function: str,
        tenant_id: UUID,
        trace_id: str,
        system_prompt: str,
        user_prompt: str,
        expect_json: bool = True,
        json_schema: dict[str, Any] | None = None,
        schema_validator: Callable[[dict[str, Any]], list[str]] | None = None,
        job_id: UUID | None = None,
        temperature: float = 0.1,
        max_output_tokens: int = 1024,
    ) -> GatewayDecision:
        cfg = await self._repo.get_ai_runtime_config()
        execution_mode = str(cfg.get("execution_mode", self._settings.ai_execution_mode))
        kill_switch = bool(cfg.get("kill_switch_active", False))
        override = str(cfg.get("degradation_override", "auto"))
        gem_primary = str(cfg.get("gemini_primary_model", self._settings.gemini_primary_model))
        gem_fallback = str(cfg.get("gemini_fallback_model", self._settings.gemini_fallback_model))
        active_ollama = str(cfg.get("active_ollama_model", self._settings.ollama_default_model))
        monthly_budget = float(cfg.get("monthly_budget_usd", self._settings.monthly_ai_budget_usd))
        daily_budget = float(cfg.get("daily_budget_usd", self._settings.daily_ai_budget_usd))

        trace: list[dict[str, Any]] = []

        # 1. Kill switch or forced L2 immediately short-circuits to deterministic L2
        if kill_switch or override == "L2":
            reason = "kill_switch_active" if kill_switch else "degradation_override_L2"
            trace.append({"tier": "deterministic:l2-template", "outcome": "forced", "reason": reason})
            telemetry.log_ai_call(
                trace_id=trace_id,
                function=function,
                execution_mode=execution_mode,
                provider="deterministic",
                model="l2-template",
                http_status=200,
                latency_ms=0,
                tokens_in=0,
                tokens_out=0,
                cost_usd=0.0,
                data_egress=False,
                degraded=True,
                degraded_reason=reason,
                fallback_chain_trace=trace,
                tenant_id=str(tenant_id),
            )
            return GatewayDecision(
                succeeded=False,
                source="template",
                provider="deterministic",
                model="l2-template",
                model_key="deterministic:l2-template",
                execution_mode=execution_mode,
                degradation_level="L2",
                degraded=True,
                degraded_reason=reason,
                fallback_chain_trace=trace,
            )

        # 2. Construct ADR-16 candidate chain
        candidates: list[tuple[str, str, str]] = []  # (provider, model, tier_level)
        if execution_mode == "full_local":
            # STRICT INVARIANT: ZERO outbound cloud calls in full_local mode!
            candidates = [("ollama", active_ollama, "L0")]
        else:
            if override != "L1":
                candidates.append(("gemini", gem_primary, "L0"))
            candidates.append(("gemini", gem_fallback, "L1"))
            candidates.append(("ollama", active_ollama, "L1"))

        last_reason = "all_ai_providers_failed"
        resolved_gemini_key: str | None = None
        if any(p == "gemini" for p, _, _ in candidates):
            resolved_gemini_key, _, _, _ = await resolve_gemini_api_key(self._repo, self._settings)

        for idx, (provider, model, tier_level) in enumerate(candidates):
            model_key = f"{provider}:{model}"
            allowed, cb_state = await self._breaker.is_allowed(model_key)
            if not allowed:
                last_reason = f"circuit_open:{model_key}"
                trace.append({"tier": model_key, "outcome": "skipped", "reason": "circuit_open", "state": cb_state})
                continue

            # FinOps budget check & atomic pre-call reservation for cloud provider
            reservation = None
            if provider == "gemini":
                reservation = await reserve_ai_budget(
                    self._repo,
                    tenant_id=tenant_id,
                    job_id=job_id,
                    function=function,
                    model_key=model_key,
                    estimated_usd=self.ESTIMATED_GEMINI_CALL_USD,
                    global_monthly_budget=monthly_budget,
                    global_daily_budget=daily_budget,
                )
                if not reservation.cloud_allowed:
                    last_reason = reservation.reason or "budget_exceeded"
                    trace.append({"tier": model_key, "outcome": "skipped", "reason": last_reason})
                    continue

            # Invoke provider with bounded retry on retryable errors ONLY
            attempt_result: AdapterResult | None = None
            attempt_err: AdapterError | None = None
            for attempt in range(self.MAX_RETRIES_RETRYABLE + 1):
                try:
                    if provider == "gemini":
                        attempt_result = await self._gemini.generate(
                            model=model,
                            system_prompt=system_prompt,
                            user_prompt=user_prompt,
                            expect_json=expect_json,
                            temperature=temperature,
                            max_output_tokens=max_output_tokens,
                            api_key=resolved_gemini_key or "",
                        )
                    else:
                        attempt_result = await self._ollama.generate(
                            model=model,
                            system_prompt=system_prompt,
                            user_prompt=user_prompt,
                            expect_json=expect_json,
                            json_schema=json_schema,
                            temperature=temperature,
                            max_output_tokens=max_output_tokens,
                        )
                    attempt_err = None
                    break
                except AdapterError as exc:
                    attempt_err = exc
                    if not exc.retryable or attempt >= self.MAX_RETRIES_RETRYABLE:
                        break
                    jitter = random.uniform(0.0, self._retry_base_delay_s)
                    await asyncio.sleep(self._retry_base_delay_s * (2**attempt) + jitter)

            if attempt_err is not None or attempt_result is None:
                if reservation and reservation.ledger_id:
                    await self._repo.release_cost(reservation.ledger_id)
                reason = attempt_err.reason if attempt_err else "unknown_error"
                # Do not trip breaker on missing_gemini_api_key config absence
                if reason != "missing_gemini_api_key":
                    await self._breaker.record_failure(model_key)
                last_reason = reason
                trace.append(
                    {
                        "tier": model_key,
                        "outcome": "failed",
                        "reason": reason,
                        "http_status": attempt_err.http_status if attempt_err else 503,
                        "latency_ms": attempt_err.latency_ms if attempt_err else 0,
                    }
                )
                continue

            # Strict schema post-validation (OWASP LLM01/LLM05)
            if expect_json and schema_validator is not None:
                schema_errors = schema_validator(attempt_result.parsed_json or {})
                if schema_errors:
                    if reservation and reservation.ledger_id:
                        await self._repo.settle_cost(
                            reservation.ledger_id,
                            settled_usd=attempt_result.cost_usd,
                            tokens_in=attempt_result.tokens_in,
                            tokens_out=attempt_result.tokens_out,
                        )
                    await self._breaker.record_failure(model_key)
                    last_reason = "schema_validation_failed"
                    trace.append(
                        {
                            "tier": model_key,
                            "outcome": "schema_rejected",
                            "reason": schema_errors[0][:120],
                            "latency_ms": attempt_result.latency_ms,
                        }
                    )
                    continue

            # Success! Settle FinOps cost ledger & reset breaker
            if reservation and reservation.ledger_id:
                await self._repo.settle_cost(
                    reservation.ledger_id,
                    settled_usd=attempt_result.cost_usd,
                    tokens_in=attempt_result.tokens_in,
                    tokens_out=attempt_result.tokens_out,
                )
            elif provider == "ollama":
                await self._repo.record_zero_cost(
                    tenant_id=tenant_id,
                    job_id=job_id,
                    function=function,
                    model_key=model_key,
                    tokens_in=attempt_result.tokens_in,
                    tokens_out=attempt_result.tokens_out,
                )

            await self._breaker.record_success(model_key)
            trace.append(
                {
                    "tier": model_key,
                    "outcome": "ok",
                    "http_status": attempt_result.http_status,
                    "latency_ms": attempt_result.latency_ms,
                }
            )
            used_fallback = idx > 0 or (execution_mode == "hybrid_gemini" and override == "L1")
            degraded_reason = f"fallback_to_{provider}:{model}" if used_fallback else None
            telemetry.log_ai_call(
                trace_id=trace_id,
                function=function,
                execution_mode=execution_mode,
                provider=attempt_result.provider,
                model=attempt_result.model,
                http_status=attempt_result.http_status,
                latency_ms=attempt_result.latency_ms,
                tokens_in=attempt_result.tokens_in,
                tokens_out=attempt_result.tokens_out,
                cost_usd=attempt_result.cost_usd,
                data_egress=attempt_result.data_egress,
                degraded=used_fallback,
                degraded_reason=degraded_reason,
                fallback_chain_trace=trace,
                tenant_id=str(tenant_id),
            )
            return GatewayDecision(
                succeeded=True,
                source="ai",
                provider=attempt_result.provider,
                model=attempt_result.model,
                model_key=attempt_result.model_key,
                execution_mode=execution_mode,
                degradation_level="L1" if used_fallback else tier_level,
                degraded=used_fallback,
                degraded_reason=degraded_reason,
                text=attempt_result.text,
                parsed_json=attempt_result.parsed_json,
                tokens_in=attempt_result.tokens_in,
                tokens_out=attempt_result.tokens_out,
                latency_ms=attempt_result.latency_ms,
                cost_usd=attempt_result.cost_usd,
                data_egress=attempt_result.data_egress,
                fallback_chain_trace=trace,
            )

        # 3. Exhausted AI cascade -> Deterministic L2 fallback
        trace.append({"tier": "deterministic:l2-template", "outcome": "fallback", "reason": last_reason})
        telemetry.log_ai_call(
            trace_id=trace_id,
            function=function,
            execution_mode=execution_mode,
            provider="deterministic",
            model="l2-template",
            http_status=200,
            latency_ms=0,
            tokens_in=0,
            tokens_out=0,
            cost_usd=0.0,
            data_egress=False,
            degraded=True,
            degraded_reason=last_reason,
            fallback_chain_trace=trace,
            tenant_id=str(tenant_id),
        )
        return GatewayDecision(
            succeeded=False,
            source="template",
            provider="deterministic",
            model="l2-template",
            model_key="deterministic:l2-template",
            execution_mode=execution_mode,
            degradation_level="L2",
            degraded=True,
            degraded_reason=last_reason,
            fallback_chain_trace=trace,
        )
