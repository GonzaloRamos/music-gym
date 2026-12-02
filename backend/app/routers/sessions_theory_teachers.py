"""Practice Sessions, Round Progression, F3 Grounded Coaching, Progress, Theory F7 & Teacher routes."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from app.ai.pipeline import AIPipeline
from app.core.config import Settings, get_settings
from app.core.errors import ProblemError, get_trace_id
from app.deps import (
    get_ai_pipeline,
    get_current_user,
    get_repo,
    get_teacher_user,
    validate_idempotency_key,
)
from app.engine_bridge import SELF_RATING_MAP, compute_progression_step
from app.schemas import (
    AssignmentCreateRequest,
    RoundResultRequest,
    SessionCompleteRequest,
    SessionUpsertRequest,
    TheoryQueryRequest,
)
from app.security.auth import AuthContext
from app.security.rate_limit import enforce_rate_limit

router = APIRouter()


@router.put("/v1/sessions/{session_id}", tags=["Sessions"])
async def upsert_session(
    session_id: UUID,
    body: SessionUpsertRequest,
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    summary = await repo.upsert_practice_session(
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        session_id=session_id,
        routine_version_id=body.routine_version_id,
        started_at=body.started_at,
    )
    if not summary:
        raise ProblemError(
            status=404,
            code="NOT_FOUND",
            title="Versión de rutina no encontrada",
            detail="La versión de rutina no existe en tu espacio.",
        )
    return summary


@router.post("/v1/sessions/{session_id}/rounds/{slot}/results", tags=["Sessions"])
async def post_round_result(
    session_id: UUID,
    slot: int,
    body: RoundResultRequest,
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> Response:
    if slot < 1 or slot > 14:
        raise ProblemError(
            status=422,
            code="VALIDATION_ERROR",
            title="Slot fuera de rango",
            detail="El slot debe estar entre 1 y 14.",
        )

    accuracy = (
        body.accuracy_score
        if body.accuracy_score is not None
        else SELF_RATING_MAP.get(body.self_rating or "almost", 0.85)
    )
    slow_score = body.slow_stage_score if body.slow_stage_score is not None else accuracy

    prof = await repo.get_technical_profile(ctx.tenant_id, ctx.user_id)
    prev_scores, week_start_bpm = await repo.get_recent_technique_scores(
        ctx.tenant_id, ctx.user_id, body.technique, limit=1
    )
    recent_scores = prev_scores + [accuracy]
    prog = compute_progression_step(
        current_bpm=body.bpm_target,
        week_start_bpm=week_start_bpm or body.bpm_target,
        recent_scores=recent_scores,
        slow_stage_score=slow_score,
        pain_score=0,
        pain_events_7d=int(prof.get("pain_events_7d", 0)),
    )

    resp_obj, outcome = await repo.record_round_result(
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        session_id=session_id,
        slot=slot,
        client_result_id=body.client_result_id,
        routine_version_id=body.routine_version_id,
        technique=body.technique,
        self_rating=body.self_rating,
        accuracy_score=accuracy,
        slow_stage_score=slow_score,
        timing_dev_ms_p95=body.timing_dev_ms_p95,
        bpm_target=body.bpm_target,
        bpm_reached=body.bpm_reached,
        next_bpm_target=int(prog["next_bpm_target"]),
        progression_rule=str(prog["rule"]),
        explanation=str(prog["explanation"]),
    )
    if outcome == "not_found":
        raise ProblemError(
            status=404,
            code="NOT_FOUND",
            title="Sesión o rutina no encontrada",
            detail="No se encontró la versión de rutina en tu espacio.",
        )
    if outcome == "conflict":
        raise ProblemError(
            status=409,
            code="IDEMPOTENCY_KEY_REUSE",
            title="Conflicto de client_result_id",
            detail="Ese client_result_id ya fue registrado para otra ronda o técnica.",
        )

    if outcome == "created" and not prof.get("progression_frozen"):
        await repo.commit_calibration(ctx.tenant_id, ctx.user_id, body.technique, float(prog["next_clean_nps"]))

    return JSONResponse(status_code=200 if outcome == "duplicate" else 201, content=resp_obj)


@router.post("/v1/sessions/{session_id}:complete", tags=["Sessions"])
async def complete_session(
    session_id: UUID,
    body: SessionCompleteRequest,
    request: Request,
    idempotency_key: str | None = Depends(validate_idempotency_key),
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
    pipeline: AIPipeline = Depends(get_ai_pipeline),
) -> dict[str, Any]:
    sess_pair = await repo.get_session_with_rounds(ctx.tenant_id, session_id)
    if not sess_pair:
        raise ProblemError(
            status=404,
            code="NOT_FOUND",
            title="Sesión no encontrada",
            detail="La sesión de práctica no existe en tu espacio.",
        )
    _, rounds = sess_pair
    prof = await repo.get_technical_profile(ctx.tenant_id, ctx.user_id)
    prev_events = int(prof.get("pain_events_7d", 0))

    # Ley 25.326: raw pain score is ONLY persisted when explicit opt-in consent is true!
    effective_pain_score = 0
    stored_pain_score: int | None = None
    if body.sync_pain_consent and body.pain_score_consented is not None:
        effective_pain_score = int(body.pain_score_consented)
        stored_pain_score = effective_pain_score
    elif body.pain_semaphore == "red":
        effective_pain_score = 7
    elif body.pain_semaphore == "amber":
        effective_pain_score = 4

    has_pain_event = effective_pain_score >= 3 or body.pain_semaphore in ("amber", "red")
    new_events_7d = prev_events + (1 if has_pain_event else 0)
    last_bpm = int(rounds[-1]["next_bpm_target"]) if rounds else 90

    guardrail = compute_progression_step(
        current_bpm=last_bpm,
        week_start_bpm=last_bpm,
        recent_scores=[float(r["accuracy_score"]) for r in rounds] or [0.85],
        slow_stage_score=0.95,
        pain_score=effective_pain_score,
        pain_events_7d=new_events_7d,
    )

    final_semaphore = guardrail["semaphore"]
    if body.pain_semaphore == "red":
        final_semaphore = "red"
    elif body.pain_semaphore == "amber" and final_semaphore == "green":
        final_semaphore = "amber"

    pain_restricted = bool(guardrail["pain_restricted"] or final_semaphore in ("amber", "red"))
    progression_frozen = bool(guardrail["progression_frozen"] or final_semaphore == "red")
    medical_advisory = bool(guardrail["medical_advisory"] or final_semaphore == "red")

    await repo.update_profile_pain_state(
        ctx.tenant_id,
        ctx.user_id,
        pain_restricted=pain_restricted,
        progression_frozen=progression_frozen,
        increment_pain_events=has_pain_event,
    )

    rounds_completed = len(rounds)
    avg_acc_pct = (
        int(round(sum(float(r["accuracy_score"]) for r in rounds) * 100.0 / rounds_completed))
        if rounds_completed > 0
        else 85
    )
    progress = await repo.get_progress_summary(ctx.tenant_id, ctx.user_id)
    coaching = await pipeline.run_f3_coaching(
        tenant_id=ctx.tenant_id,
        trace_id=get_trace_id(request),
        rounds_completed=rounds_completed,
        avg_accuracy_pct=avg_acc_pct,
        next_bpm=last_bpm,
        pain_semaphore=final_semaphore,
        medical_advisory=medical_advisory,
        weekly_sessions=int(progress["weekly_sessions_completed"]) + 1,
        weekly_goal=int(progress["weekly_goal"]),
    )

    await repo.complete_practice_session(
        tenant_id=ctx.tenant_id,
        session_id=session_id,
        completed_at=body.completed_at,
        pain_semaphore=final_semaphore,
        pain_score_consented=stored_pain_score,  # NULL unless explicit opt-in consent!
        pain_body_area=body.pain_body_area if body.sync_pain_consent else None,
        coaching_text=coaching.coaching_text,
        coaching_source=coaching.coaching_source,
    )

    next_hint = (
        "Priorizá descanso y consultá con un profesional si la molestia persiste."
        if medical_advisory
        else (
            "Próxima sesión sugerida: Descarga Activa 30 min sin bloques de alta carga."
            if pain_restricted
            else f"Próximo objetivo sugerido: {last_bpm} BPM manteniendo limpieza en etapa lenta."
        )
    )
    return {
        "session_id": str(session_id),
        "pain_semaphore": final_semaphore,
        "pain_restricted": pain_restricted,
        "progression_frozen": progression_frozen,
        "medical_advisory": medical_advisory,
        "coaching_text": coaching.coaching_text,
        "coaching_source": coaching.coaching_source,
        "degraded": coaching.degraded,
        "next_step_hint": next_hint,
    }


@router.get("/v1/progress/summary", tags=["Sessions"])
async def get_progress_summary(
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    return await repo.get_progress_summary(ctx.tenant_id, ctx.user_id)


@router.post("/v1/theory:query", tags=["Theory"])
async def query_theory_f7(
    body: TheoryQueryRequest,
    request: Request,
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
    pipeline: AIPipeline = Depends(get_ai_pipeline),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    await enforce_rate_limit(
        repo,
        bucket_key=f"rl:theory:{ctx.tenant_id}",
        tenant_id=ctx.tenant_id,
        limit=settings.rate_limit_ai_rpm * 2,
        window_seconds=60,
    )
    try:
        out = await pipeline.run_f7_theory(
            tenant_id=ctx.tenant_id,
            trace_id=get_trace_id(request),
            question=body.question,
            note_naming=body.note_naming,
            structured_fallback=body.structured_fallback,
        )
    except ValueError as exc:
        raise ProblemError(
            status=422,
            code="VALIDATION_ERROR",
            title="Consulta teórica inválida",
            detail=str(exc),
        ) from exc

    return {
        "consulta": out.consulta,
        "answer": out.answer,
        "answer_text": out.answer_text,
        "source": out.source,
        "model_key": out.model_key,
        "execution_mode": out.execution_mode,
        "latency_ms": out.latency_ms,
        "tokens_in": out.tokens_in,
        "tokens_out": out.tokens_out,
        "degraded": out.degraded,
    }


@router.get("/v1/assignments", tags=["Teachers"])
async def list_assignments(
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    items = await repo.list_assignments(ctx.tenant_id, ctx.user_id, ctx.role)
    return {"items": items}


@router.post("/v1/assignments", status_code=201, tags=["Teachers"])
async def create_assignment(
    body: AssignmentCreateRequest,
    idempotency_key: str | None = Depends(validate_idempotency_key),
    ctx: AuthContext = Depends(get_teacher_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    item = await repo.create_assignment(
        tenant_id=ctx.tenant_id,
        teacher_id=ctx.user_id,
        routine_version_id=body.routine_version_id,
        student_id=body.student_id,
        due_date=body.due_date,
        notes=body.notes,
    )
    if not item:
        raise ProblemError(
            status=404,
            code="NOT_FOUND",
            title="Estudiante o rutina no encontrada",
            detail="No se encontró la versión de rutina o el estudiante en tu espacio.",
        )
    return item


@router.get("/v1/teachers/me/students/progress", tags=["Teachers"])
async def get_teacher_students_progress(
    ctx: AuthContext = Depends(get_teacher_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    # Ley 25.326: returns ONLY derived pain_semaphore (green|amber|red) — NEVER raw pain score!
    return await repo.get_teacher_students_progress(ctx.tenant_id)
