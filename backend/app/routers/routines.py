"""Routines, MEI 5.1 Score, Deterministic Remix, F1/F2 AI Generation & Version Commit routes."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import JSONResponse

from app.ai.fallback_adapter import DeterministicFallbackAdapter
from app.ai.pipeline import AIPipeline
from app.core.config import Settings, get_settings
from app.core.errors import ProblemError, get_trace_id
from app.deps import get_ai_pipeline, get_current_user, get_repo, validate_idempotency_key
from app.engine_bridge import apply_remix, build_template_routine
from app.schemas import (
    CommitVersionRequest,
    ProposeEditRequest,
    RemixRequest,
    RoutineCreateRequest,
    RoutineGenerateRequest,
)
from app.security.auth import AuthContext
from app.security.mei_guard import validate_mei_safety
from app.security.prompt_guard import sanitize_prompt
from app.security.rate_limit import check_tenant_ai_quota, enforce_rate_limit
from app.workers.runner import process_claimed_job

router = APIRouter()


def _body_hash(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _check_if_match(if_match: str | None, current_etag: str) -> None:
    if not if_match:
        return
    clean_req = if_match.strip()
    if clean_req != "*" and clean_req != current_etag and clean_req.strip('"') != current_etag.strip('"'):
        raise ProblemError(
            status=412,
            code="VERSION_CONFLICT",
            title="Conflicto de versión optimista (ETag)",
            detail="La rutina fue modificada desde tu última lectura. Recargá la versión actual antes de guardar.",
        )


@router.get("/v1/routines", tags=["Routines"])
async def list_routines(
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    items = await repo.list_routines(ctx.tenant_id)
    return {"items": items}


@router.post("/v1/routines", status_code=201, tags=["Routines"])
async def create_routine(
    body: RoutineCreateRequest,
    response: Response,
    idempotency_key: str | None = Depends(validate_idempotency_key),
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    req_dict = body.model_dump(mode="json")
    bhash = _body_hash(req_dict)
    if idempotency_key:
        cached = await repo.cache_get(ctx.tenant_id, f"idem:routines_create:{idempotency_key}")
        if cached:
            if cached.get("hash") != bhash:
                raise ProblemError(
                    status=409,
                    code="IDEMPOTENCY_KEY_REUSE",
                    title="Idempotency-Key reutilizado con distinto payload",
                    detail="El Idempotency-Key ya fue usado con una solicitud diferente.",
                )
            response.headers["ETag"] = cached["result"]["etag"]
            return cached["result"]

    profile = await repo.get_technical_profile(ctx.tenant_id, ctx.user_id)
    catalog = await repo.list_exercises(ctx.tenant_id)
    catalog_by_id = {ex["id"]: ex for ex in catalog}

    if body.fork_from_routine_id:
        source_detail = await repo.get_routine_detail(ctx.tenant_id, body.fork_from_routine_id)
        if not source_detail:
            raise ProblemError(
                status=404,
                code="NOT_FOUND",
                title="Rutina origen no encontrada",
                detail="La rutina que intentás duplicar no existe en tu espacio.",
            )
        resolved = apply_remix(
            base_dsl=source_detail["dsl"],
            remix_req={"operation": "fork", "title": body.title},
            profile=profile,
            catalog_by_id=catalog_by_id,
        )
    else:
        resolved = build_template_routine(
            constraints={
                "title": body.title,
                "total_minutes": body.target_minutes,
                "key": body.key,
                "instrument": body.instrument,
                "tuning": body.tuning,
                "tempo_profile": body.tempo_profile,
            },
            profile=profile,
            catalog_exercises=catalog,
        )

    safety = validate_mei_safety(resolved.mei_xml)
    if not safety.valid:
        raise ProblemError(
            status=422,
            code="VALIDATION_ERROR",
            title="Error de integridad MEI 5.1",
            detail="El documento MEI generado no superó las reglas de seguridad I15.",
            violations=safety.violations,
        )

    detail = await repo.create_routine_with_version(
        tenant_id=ctx.tenant_id,
        owner_id=ctx.user_id,
        title=body.title,
        description="Rutina creada manualmente",
        slug=None,
        is_catalog_preset=False,
        dsl=resolved.dsl,
        manifest=resolved.manifest,
        mei_xml=resolved.mei_xml,
        content_hash=resolved.content_hash,
        source="manual",
        degraded=False,
        degraded_reason=None,
        rationale=None,
    )
    if idempotency_key:
        await repo.cache_set(ctx.tenant_id, f"idem:routines_create:{idempotency_key}", {"hash": bhash, "result": detail}, ttl_seconds=3600)
    response.headers["ETag"] = detail["etag"]
    return detail


@router.get("/v1/routines/{routine_id}", tags=["Routines"])
async def get_routine(
    routine_id: UUID,
    response: Response,
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    detail = await repo.get_routine_detail(ctx.tenant_id, routine_id)
    if not detail:
        # Strict cross-tenant 404 (RLS filters out foreign tenant rows)
        raise ProblemError(
            status=404,
            code="NOT_FOUND",
            title="Rutina no encontrada",
            detail="La rutina solicitada no existe o no pertenece a tu espacio.",
        )
    response.headers["ETag"] = detail["etag"]
    return detail


@router.get("/v1/routines/{routine_id}/score", tags=["Routines"])
async def get_routine_score(
    routine_id: UUID,
    if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> Response:
    score = await repo.get_routine_score(ctx.tenant_id, routine_id)
    if not score:
        raise ProblemError(
            status=404,
            code="NOT_FOUND",
            title="Partitura MEI no encontrada",
            detail="No se encontró la partitura MEI para la rutina solicitada.",
        )
    content_hash, mei_xml = score
    etag = f'"{content_hash}"'
    headers = {
        "ETag": etag,
        "Cache-Control": "private, max-age=31536000, immutable",
    }
    if if_none_match and if_none_match.strip() == etag:
        return Response(status_code=304, headers=headers)
    return Response(content=mei_xml, media_type="application/mei+xml", headers=headers)


@router.post("/v1/routines/{routine_id}:remix", tags=["Routines"])
async def remix_routine(
    routine_id: UUID,
    body: RemixRequest,
    if_match: str | None = Header(default=None, alias="If-Match"),
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    detail = await repo.get_routine_detail(ctx.tenant_id, routine_id)
    if not detail:
        raise ProblemError(
            status=404,
            code="NOT_FOUND",
            title="Rutina no encontrada",
            detail="La rutina solicitada no existe en tu espacio.",
        )
    _check_if_match(if_match, detail["etag"])

    profile = await repo.get_technical_profile(ctx.tenant_id, ctx.user_id)
    catalog = await repo.list_exercises(ctx.tenant_id)
    catalog_by_id = {ex["id"]: ex for ex in catalog}

    try:
        resolved = apply_remix(
            base_dsl=detail["dsl"],
            remix_req=body.model_dump(mode="json"),
            profile=profile,
            catalog_by_id=catalog_by_id,
        )
    except ValueError as exc:
        raise ProblemError(
            status=422,
            code="VALIDATION_ERROR",
            title="No se pudo aplicar el cambio en la rutina",
            detail=str(exc),
        ) from exc

    valid = len(resolved.violations) == 0
    if body.commit and valid:
        if body.operation == "fork":
            saved = await repo.create_routine_with_version(
                tenant_id=ctx.tenant_id,
                owner_id=ctx.user_id,
                title=resolved.dsl["title"],
                description=f"Fork de {detail['title']}",
                slug=None,
                is_catalog_preset=False,
                dsl=resolved.dsl,
                manifest=resolved.manifest,
                mei_xml=resolved.mei_xml,
                content_hash=resolved.content_hash,
                source="manual",
                degraded=False,
                degraded_reason=None,
                rationale=None,
            )
        else:
            saved = await repo.append_routine_version(
                tenant_id=ctx.tenant_id,
                routine_id=routine_id,
                actor_user_id=ctx.user_id,
                title=body.title,
                dsl=resolved.dsl,
                manifest=resolved.manifest,
                mei_xml=resolved.mei_xml,
                content_hash=resolved.content_hash,
                source="manual",
                diff={"operation": body.operation},
            )
        routine_out = saved or detail
    else:
        routine_out = {
            **detail,
            "title": resolved.dsl.get("title", detail["title"]),
            "content_hash": resolved.content_hash,
            "dsl": resolved.dsl,
            "manifest": resolved.manifest,
        }

    return {
        "valid": valid,
        "violations": resolved.violations,
        "coverage_debt": resolved.coverage_debt,
        "routine": routine_out,
    }


@router.post("/v1/routines:generate", tags=["Routines"])
async def generate_routine(
    body: RoutineGenerateRequest,
    request: Request,
    idempotency_key: str | None = Depends(validate_idempotency_key),
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
    pipeline: AIPipeline = Depends(get_ai_pipeline),
    settings: Settings = Depends(get_settings),
) -> Response:
    await enforce_rate_limit(
        repo,
        bucket_key=f"rl:ai:{ctx.tenant_id}",
        tenant_id=ctx.tenant_id,
        limit=settings.rate_limit_ai_rpm,
        window_seconds=60,
    )

    sanitized = sanitize_prompt(body.prompt, max_len=600)
    profile = await repo.get_technical_profile(ctx.tenant_id, ctx.user_id)
    catalog = await repo.list_exercises(ctx.tenant_id)

    # Fast-path 1: Explicit L2 deterministic template strategy (never consumes AI quota!)
    if body.strategy == "template":
        l2 = DeterministicFallbackAdapter()
        resolved, rationale = l2.build_f1_routine(
            sanitized_hints=sanitized.as_dict(),
            profile=profile,
            catalog_exercises=catalog,
            instrument=body.instrument,
            tuning=body.tuning,
        )
        detail = await repo.create_routine_with_version(
            tenant_id=ctx.tenant_id,
            owner_id=ctx.user_id,
            title=resolved.dsl["title"],
            description=rationale,
            slug=None,
            is_catalog_preset=False,
            dsl=resolved.dsl,
            manifest=resolved.manifest,
            mei_xml=resolved.mei_xml,
            content_hash=resolved.content_hash,
            source="template",
            degraded=False,
            degraded_reason=None,
            rationale=rationale,
        )
        return JSONResponse(status_code=201, content=detail, headers={"ETag": detail["etag"]})

    # Fast-path 2: Tenant-scoped intent cache hit
    intent_hash = _body_hash(
        {
            "prompt": sanitized.sanitized.lower(),
            "instrument": body.instrument,
            "tuning": body.tuning,
            "level": profile.get("level"),
            "pain": bool(profile.get("pain_restricted") or sanitized.pain_detected),
        }
    )
    intent_cache_key = f"intent:f1:{ctx.tenant_id}:{intent_hash[7:31]}"
    cached_routine = await repo.cache_get(ctx.tenant_id, intent_cache_key)
    if cached_routine and not idempotency_key:
        return JSONResponse(status_code=201, content=cached_routine, headers={"ETag": cached_routine["etag"]})

    # Quota check before enqueuing AI job
    await check_tenant_ai_quota(repo, tenant_id=ctx.tenant_id)

    idem_key = idempotency_key or f"auto-{uuid.uuid4().hex}"
    req_dict = body.model_dump(mode="json")
    bhash = _body_hash(req_dict)
    cfg = await repo.get_ai_runtime_config()

    job, outcome = await repo.create_or_get_ai_job(
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        function="F1",
        idempotency_key=idem_key,
        request_body_hash=bhash,
        traceparent=get_trace_id(request),
        execution_mode=str(cfg.get("execution_mode", settings.ai_execution_mode)),
        payload={**req_dict, "intent_cache_key": intent_cache_key},
    )
    if outcome == "conflict":
        raise ProblemError(
            status=409,
            code="IDEMPOTENCY_KEY_REUSE",
            title="Idempotency-Key reutilizado con otro body",
            detail="Ya existe un job con ese Idempotency-Key pero con diferente contenido.",
        )

    # Optional inline fallback for single-process tests if configured
    if outcome == "created" and settings.inline_worker_fallback:
        claimed = await repo.claim_next_queued_job()
        if claimed:
            await process_claimed_job(repo, claimed, pipeline)

    job_id = str(job["id"])
    accepted = {
        "job_id": job_id,
        "status": "queued" if job["status"] == "queued" else "running",
        "events_url": f"/v1/jobs/{job_id}/events",
        "poll_after_ms": 1000,
    }
    return JSONResponse(
        status_code=202,
        content=accepted,
        headers={"Location": f"/v1/jobs/{job_id}"},
    )


@router.post("/v1/routines/{routine_id}:propose-edit", tags=["Routines"])
async def propose_edit(
    routine_id: UUID,
    body: ProposeEditRequest,
    request: Request,
    idempotency_key: str | None = Depends(validate_idempotency_key),
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
    pipeline: AIPipeline = Depends(get_ai_pipeline),
    settings: Settings = Depends(get_settings),
) -> Response:
    await enforce_rate_limit(
        repo,
        bucket_key=f"rl:ai:{ctx.tenant_id}",
        tenant_id=ctx.tenant_id,
        limit=settings.rate_limit_ai_rpm,
        window_seconds=60,
    )
    detail = await repo.get_routine_detail(ctx.tenant_id, routine_id)
    if not detail:
        raise ProblemError(
            status=404,
            code="NOT_FOUND",
            title="Rutina no encontrada",
            detail="La rutina que querés editar no existe en tu espacio.",
        )

    await check_tenant_ai_quota(repo, tenant_id=ctx.tenant_id)
    idem_key = idempotency_key or f"auto-{uuid.uuid4().hex}"
    req_dict = {"routine_id": str(routine_id), **body.model_dump(mode="json")}
    bhash = _body_hash(req_dict)
    cfg = await repo.get_ai_runtime_config()

    job, outcome = await repo.create_or_get_ai_job(
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        function="F2",
        idempotency_key=idem_key,
        request_body_hash=bhash,
        traceparent=get_trace_id(request),
        execution_mode=str(cfg.get("execution_mode", settings.ai_execution_mode)),
        payload=req_dict,
    )
    if outcome == "conflict":
        raise ProblemError(
            status=409,
            code="IDEMPOTENCY_KEY_REUSE",
            title="Idempotency-Key reutilizado con otro body",
            detail="El Idempotency-Key ya corresponde a otra solicitud de edición.",
        )

    if outcome == "created" and settings.inline_worker_fallback:
        claimed = await repo.claim_next_queued_job()
        if claimed:
            await process_claimed_job(repo, claimed, pipeline)

    job_id = str(job["id"])
    return JSONResponse(
        status_code=202,
        content={
            "job_id": job_id,
            "status": "queued",
            "events_url": f"/v1/jobs/{job_id}/events",
            "poll_after_ms": 1000,
        },
        headers={"Location": f"/v1/jobs/{job_id}"},
    )


@router.post("/v1/routines/{routine_id}/versions", status_code=201, tags=["Routines"])
async def commit_routine_version(
    routine_id: UUID,
    body: CommitVersionRequest,
    response: Response,
    idempotency_key: str | None = Depends(validate_idempotency_key),
    if_match: str | None = Header(default=None, alias="If-Match"),
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    detail = await repo.get_routine_detail(ctx.tenant_id, routine_id)
    if not detail:
        raise ProblemError(
            status=404,
            code="NOT_FOUND",
            title="Rutina no encontrada",
            detail="La rutina no existe en tu espacio.",
        )
    _check_if_match(if_match, detail["etag"])

    req_dict = body.model_dump(mode="json")
    bhash = _body_hash(req_dict)
    if idempotency_key:
        cached = await repo.cache_get(ctx.tenant_id, f"idem:version:{routine_id}:{idempotency_key}")
        if cached:
            if cached.get("hash") != bhash:
                raise ProblemError(
                    status=409,
                    code="IDEMPOTENCY_KEY_REUSE",
                    title="Idempotency-Key reutilizado",
                    detail="Este Idempotency-Key fue usado con un conjunto de operaciones diferente.",
                )
            response.headers["ETag"] = cached["result"]["etag"]
            return cached["result"]

    profile = await repo.get_technical_profile(ctx.tenant_id, ctx.user_id)
    catalog = await repo.list_exercises(ctx.tenant_id)
    catalog_by_id = {ex["id"]: ex for ex in catalog}

    current_dsl = dict(detail["dsl"])
    resolved = None
    for op_item in body.accepted_ops:
        op_name = str(op_item.get("op", ""))
        if op_name == "set_total" and op_item.get("total_minutes"):
            resolved = apply_remix(
                base_dsl=current_dsl,
                remix_req={"operation": "rescale", "target_minutes": int(op_item["total_minutes"])},
                profile=profile,
                catalog_by_id=catalog_by_id,
            )
        elif op_name == "set_key" and op_item.get("key") and op_item.get("key") != "auto":
            resolved = apply_remix(
                base_dsl=current_dsl,
                remix_req={"operation": "transpose", "key": op_item["key"]},
                profile=profile,
                catalog_by_id=catalog_by_id,
            )
        elif op_name == "set_tempo_profile" and op_item.get("tempo_profile"):
            resolved = apply_remix(
                base_dsl=current_dsl,
                remix_req={
                    "operation": "tempo_profile",
                    "slot": op_item.get("slot"),
                    "tempo_profile": op_item["tempo_profile"],
                },
                profile=profile,
                catalog_by_id=catalog_by_id,
            )
        elif op_name == "replace" and op_item.get("slot") and op_item.get("exercise_id"):
            resolved = apply_remix(
                base_dsl=current_dsl,
                remix_req={
                    "operation": "swap_round",
                    "slot": int(op_item["slot"]),
                    "exercise_id": str(op_item["exercise_id"]),
                },
                profile=profile,
                catalog_by_id=catalog_by_id,
            )
        elif op_name == "move" and op_item.get("slot") and op_item.get("target_slot"):
            resolved = apply_remix(
                base_dsl=current_dsl,
                remix_req={
                    "operation": "reorder",
                    "slot": int(op_item["slot"]),
                    "target_slot": int(op_item["target_slot"]),
                },
                profile=profile,
                catalog_by_id=catalog_by_id,
            )
        elif op_name == "remove" and op_item.get("slot"):
            rounds = [r for r in current_dsl.get("rounds", []) if r["slot"] != int(op_item["slot"])]
            if len(rounds) >= 3:
                current_dsl["rounds"] = rounds
                cur_total_s = int(current_dsl.get("total_seconds") or current_dsl.get("target_s") or 1800)
                resolved = apply_remix(
                    base_dsl=current_dsl,
                    remix_req={"operation": "rescale", "target_minutes": max(10, cur_total_s // 60)},
                    profile=profile,
                    catalog_by_id=catalog_by_id,
                )
        if resolved is not None:
            current_dsl = resolved.dsl

    if resolved is None:
        cur_total_s = int(current_dsl.get("total_seconds") or current_dsl.get("target_s") or 1800)
        resolved = apply_remix(
            base_dsl=current_dsl,
            remix_req={"operation": "rescale", "target_minutes": max(10, cur_total_s // 60)},
            profile=profile,
            catalog_by_id=catalog_by_id,
        )

    if resolved.violations:
        raise ProblemError(
            status=422,
            code="VALIDATION_ERROR",
            title="La versión propuesta viola invariantes I1–I15",
            detail="Revisá los cambios antes de confirmar.",
            violations=resolved.violations,
        )

    saved = await repo.append_routine_version(
        tenant_id=ctx.tenant_id,
        routine_id=routine_id,
        actor_user_id=ctx.user_id,
        title=None,
        dsl=resolved.dsl,
        manifest=resolved.manifest,
        mei_xml=resolved.mei_xml,
        content_hash=resolved.content_hash,
        source=body.source,
        diff={"job_id": str(body.job_id) if body.job_id else None, "accepted_ops": body.accepted_ops},
        rationale=body.rationale,
    )
    if not saved:
        raise ProblemError(status=404, code="NOT_FOUND", title="Rutina no encontrada", detail="Rutina no encontrada.")

    if idempotency_key:
        await repo.cache_set(ctx.tenant_id, f"idem:version:{routine_id}:{idempotency_key}", {"hash": bhash, "result": saved}, ttl_seconds=3600)
    response.headers["ETag"] = saved["etag"]
    return saved
