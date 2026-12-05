"""Async Job Worker Runner (`python -m app.workers.runner`).

Follows contracts/ENGINE_ABI.md Sec 6 RLS Worker Claim Pattern:
1. Claims queued `ai_job` via `FOR UPDATE SKIP LOCKED` in a platform_admin TX with lease.
2. Processes F1 / F2 business reads/writes strictly under tenant-scoped `mgym_app` RLS transactions.
3. Updates job stages (`preparing` -> `ai_planning` -> `engine_resolving` -> `completed`/`degraded`)
   so `/v1/jobs/{job_id}/events` streams live progress via SSE.
"""

from __future__ import annotations

import asyncio
import json
import signal
import sys
from typing import Any
from uuid import UUID

from app.ai.gateway import AIGateway
from app.ai.pipeline import AIPipeline
from app.core.config import get_settings
from app.db.postgres_repo import PostgresRepository


async def process_claimed_job(
    repo: Any,
    job: dict[str, Any],
    pipeline: AIPipeline,
) -> dict[str, Any]:
    """Execute one claimed `ai_job` row under tenant RLS and persist final result."""
    job_id = UUID(str(job["id"]))
    tenant_id = UUID(str(job["tenant_id"]))
    user_id = UUID(str(job["user_id"]))
    function = str(job["function"])
    payload = dict(job.get("payload") or {})
    trace_id = str(job.get("traceparent") or job_id.hex)

    try:
        profile = await repo.get_technical_profile(tenant_id, user_id)
        catalog = await repo.list_exercises(tenant_id)
        await repo.update_job_stage(tenant_id, job_id, stage="ai_planning", progress_pct=35)

        if function == "F1":
            instrument = str(payload.get("instrument") or profile.get("instrument") or "guitar_6")
            tuning = str(payload.get("tuning") or profile.get("tuning") or "E_standard")
            raw_prompt = str(payload.get("prompt") or "")
            locale = str(payload.get("locale") or "es-AR")

            out = await pipeline.run_f1_generate(
                tenant_id=tenant_id,
                trace_id=trace_id,
                raw_prompt=raw_prompt,
                instrument=instrument,
                tuning=tuning,
                profile=profile,
                catalog_exercises=catalog,
                job_id=job_id,
                locale=locale,
            )
            await repo.update_job_stage(tenant_id, job_id, stage="engine_resolving", progress_pct=75)

            routine_detail = await repo.create_routine_with_version(
                tenant_id=tenant_id,
                owner_id=user_id,
                title=out.resolved.dsl.get("title", "Plan Personalizado"),
                description=out.rationale,
                slug=None,
                is_catalog_preset=False,
                dsl=out.resolved.dsl,
                manifest=out.resolved.manifest,
                mei_xml=out.resolved.mei_xml,
                content_hash=out.resolved.content_hash,
                source=out.decision.source,
                degraded=out.decision.degraded,
                degraded_reason=out.decision.degraded_reason,
                rationale=out.rationale,
            )

            # Populate tenant-scoped intent cache for subsequent identical prompts
            cache_key = payload.get("intent_cache_key")
            if cache_key:
                await repo.cache_set(tenant_id, str(cache_key), routine_detail, ttl_seconds=600)

            final_status = "degraded" if out.decision.degraded else "succeeded"
            result_obj = {
                "routine": routine_detail,
                "rationale": out.rationale,
                "provider": out.decision.provider,
                "model": out.decision.model,
                "fallback_chain_trace": out.decision.fallback_chain_trace,
                "pain_detected": out.pain_detected,
            }
            await repo.finalize_job(
                tenant_id=tenant_id,
                job_id=job_id,
                status=final_status,
                stage="completed",
                model_key=out.decision.model_key,
                execution_mode=out.decision.execution_mode,
                degradation_level=out.decision.degradation_level,
                source=out.decision.source,
                degraded=out.decision.degraded,
                degraded_reason=out.decision.degraded_reason,
                tokens_in=out.decision.tokens_in,
                tokens_out=out.decision.tokens_out,
                latency_ms=out.decision.latency_ms,
                cost_usd=out.decision.cost_usd,
                result=result_obj,
                routine_version_id=UUID(routine_detail["version_id"]),
            )
            return result_obj

        if function == "F2":
            routine_id = UUID(str(payload["routine_id"]))
            detail = await repo.get_routine_detail(tenant_id, routine_id)
            if not detail:
                await repo.finalize_job(
                    tenant_id=tenant_id,
                    job_id=job_id,
                    status="failed",
                    stage="failed",
                    model_key=None,
                    execution_mode=str(job.get("execution_mode", "hybrid_gemini")),
                    degradation_level="L2",
                    source=None,
                    degraded=True,
                    degraded_reason="routine_not_found",
                    tokens_in=0,
                    tokens_out=0,
                    latency_ms=0,
                    cost_usd=0.0,
                    result={"error": "Routine not found"},
                )
                return {"error": "Routine not found"}

            out2 = await pipeline.run_f2_propose_edit(
                tenant_id=tenant_id,
                trace_id=trace_id,
                raw_prompt=str(payload.get("prompt") or ""),
                base_dsl=detail["dsl"],
                profile=profile,
                catalog_exercises=catalog,
                job_id=job_id,
                locale=str(payload.get("locale") or "es-AR"),
            )
            await repo.update_job_stage(tenant_id, job_id, stage="building_diff", progress_pct=85)

            # ADR-04: NEVER commit automatically; return reviewable diff proposal only!
            final_status = "degraded" if out2.decision.degraded else "succeeded"
            result_obj = {
                "routine_id": str(routine_id),
                "base_version_id": detail["version_id"],
                "base_etag": detail["etag"],
                "ops": out2.ops,
                "rationale": out2.rationale,
                "provider": out2.decision.provider,
                "model": out2.decision.model,
                "fallback_chain_trace": out2.decision.fallback_chain_trace,
                "pain_detected": out2.pain_detected,
                "committed": False,
            }
            await repo.finalize_job(
                tenant_id=tenant_id,
                job_id=job_id,
                status=final_status,
                stage="completed",
                model_key=out2.decision.model_key,
                execution_mode=out2.decision.execution_mode,
                degradation_level=out2.decision.degradation_level,
                source=out2.decision.source,
                degraded=out2.decision.degraded,
                degraded_reason=out2.decision.degraded_reason,
                tokens_in=out2.decision.tokens_in,
                tokens_out=out2.decision.tokens_out,
                latency_ms=out2.decision.latency_ms,
                cost_usd=out2.decision.cost_usd,
                result=result_obj,
                routine_version_id=None,
            )
            return result_obj

        raise ValueError(f"Unsupported async job function: {function}")
    except Exception as exc:
        await repo.finalize_job(
            tenant_id=tenant_id,
            job_id=job_id,
            status="failed",
            stage="failed",
            model_key=None,
            execution_mode=str(job.get("execution_mode", "hybrid_gemini")),
            degradation_level="L2",
            source=None,
            degraded=True,
            degraded_reason=f"worker_error:{exc.__class__.__name__}",
            tokens_in=0,
            tokens_out=0,
            latency_ms=0,
            cost_usd=0.0,
            result={"error": exc.__class__.__name__},
        )
        return {"error": exc.__class__.__name__}


async def run_worker_loop(
    stop_event: asyncio.Event | None = None,
    repo: Any | None = None,
    install_signals: bool = True,
) -> None:
    settings = get_settings()
    active_repo = repo or PostgresRepository()
    gateway = AIGateway(active_repo, settings=settings)
    pipeline = AIPipeline(gateway)

    ev = stop_event or asyncio.Event()
    if install_signals:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, ev.set)
            except NotImplementedError:
                pass

    print(json.dumps({"event": "worker_started", "poll_interval_s": settings.worker_poll_interval_s}), flush=True)
    while not ev.is_set():
        try:
            job = await active_repo.claim_next_queued_job(lease_seconds=settings.worker_lease_seconds)
            if job is not None:
                await process_claimed_job(active_repo, job, pipeline)
                continue
        except asyncio.CancelledError:
            break
        except Exception as exc:
            print(json.dumps({"event": "worker_poll_error", "error": exc.__class__.__name__}), file=sys.stderr, flush=True)
        try:
            await asyncio.wait_for(ev.wait(), timeout=settings.worker_poll_interval_s)
        except asyncio.TimeoutError:
            pass
        except asyncio.CancelledError:
            break

    print(json.dumps({"event": "worker_stopped"}), flush=True)


def main() -> None:
    asyncio.run(run_worker_loop())


if __name__ == "__main__":
    main()
