"""Technical Profile, Ramp Calibration, and Catalog/Search routes (/v1/profile/*, /v1/catalog/*)."""

from __future__ import annotations

import hashlib
from typing import Any

from fastapi import APIRouter, Depends, Query, Response

from app.deps import get_current_user, get_repo
from app.engine_bridge import nps_from_bpm
from app.schemas import CalibrationRequest, CatalogSearchRequest, TechnicalProfileUpdateRequest
from app.security.auth import AuthContext

router = APIRouter()


@router.get("/v1/profile/technical", tags=["Profile"])
async def get_technical_profile(
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    return await repo.get_technical_profile(ctx.tenant_id, ctx.user_id)


@router.put("/v1/profile/technical", tags=["Profile"])
async def put_technical_profile(
    body: TechnicalProfileUpdateRequest,
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    updates = body.model_dump(exclude_none=True)
    return await repo.update_technical_profile(ctx.tenant_id, ctx.user_id, updates)


@router.post("/v1/profile/calibration", tags=["Profile"])
async def post_calibration(
    body: CalibrationRequest,
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    # Deterministic ramp calibration: clean_bpm = previous clean step (cutoff_bpm - 4)
    clean_bpm = max(30, body.cutoff_bpm - 4)
    clean_nps = nps_from_bpm(clean_bpm, body.subdiv)
    await repo.commit_calibration(ctx.tenant_id, ctx.user_id, body.technique, clean_nps)
    return {
        "technique": body.technique,
        "clean_bpm": clean_bpm,
        "clean_nps": clean_nps,
        "message": f"Calibración guardada: {clean_bpm} BPM limpios ({clean_nps:.2f} notas/s en subdivisión {body.subdiv}).",
    }


@router.get("/v1/catalog/exercises", tags=["Catalog"])
async def list_catalog_exercises(
    response: Response,
    instrument: str | None = Query(default=None),
    technique: str | None = Query(default=None),
    phase: str | None = Query(default=None),
    level: str | None = Query(default=None),
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    items = await repo.list_exercises(
        ctx.tenant_id,
        instrument=instrument,
        technique=technique,
        phase=phase,
        level=level,
    )
    clean_items = [
        {
            "id": ex["id"],
            "template_id": ex["template_id"],
            "version": ex["version"],
            "label": ex["label"],
            "phase_default": ex["phase_default"],
            "technique": ex["technique"],
            "level": ex["level"],
            "instrument": ex["instrument"],
            "primary_hand": ex["primary_hand"],
            "high_load": ex["high_load"],
            "license": ex["license"],
        }
        for ex in items
    ]
    digest = hashlib.sha256(",".join(i["id"] for i in clean_items).encode("utf-8")).hexdigest()[:16]
    response.headers["ETag"] = f'W/"cat-{digest}"'
    return {"items": clean_items, "total": len(clean_items)}


@router.post("/v1/catalog:search", tags=["Catalog"])
async def search_catalog(
    body: CatalogSearchRequest,
    ctx: AuthContext = Depends(get_current_user),
    repo: Any = Depends(get_repo),
) -> dict[str, Any]:
    mode, items = await repo.search_exercises(
        ctx.tenant_id,
        query=body.query,
        instrument=body.instrument,
        level=body.level,
        limit=body.limit,
    )
    return {"mode": mode, "items": items}
