"""PostgreSQL 16 + RLS Production Repository (uses mgym_app NOBYPASSRLS + per-TX set_config)."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import text

from app.core.db import DatabaseManager, db_manager
from app.db.seed_data import DEFAULT_CLEAN_NPS
from app.engine_bridge import (
    ENGINE_VERSION,
    PRESET_ROUTINE_SPECS,
    SELF_RATING_MAP,
    build_template_routine,
    nps_from_bpm,
)
from app.security.audit import GENESIS_PREV_HASH, compute_audit_entry_hash, verify_audit_chain


def _iso(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.astimezone(timezone.utc).isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return str(val)


def _row_to_job_status(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "job_id": str(r["id"]),
        "function": r["function"],
        "status": r["status"],
        "stage": r["stage"],
        "progress_pct": int(r["progress_pct"]),
        "model_key": r.get("model_key"),
        "execution_mode": r["execution_mode"],
        "degradation_level": r["degradation_level"],
        "source": r.get("source"),
        "degraded": bool(r["degraded"]),
        "degraded_reason": r.get("degraded_reason"),
        "tokens_in": int(r["tokens_in"]),
        "tokens_out": int(r["tokens_out"]),
        "latency_ms": int(r["latency_ms"]),
        "cost_usd": float(r["cost_usd"]),
        "result": r.get("result"),
        "created_at": _iso(r["created_at"]),
    }


def _extract_dsl_instrument(dsl: dict[str, Any]) -> str:
    inst = dsl.get("instrument")
    if isinstance(inst, dict):
        return str(inst.get("type", "guitar_6"))
    return str(inst or "guitar_6")


def _extract_dsl_total_seconds(dsl: dict[str, Any], manifest: dict[str, Any] | None = None) -> int:
    if dsl.get("total_seconds") is not None:
        return int(dsl["total_seconds"])
    if dsl.get("target_s") is not None:
        return int(dsl["target_s"])
    if manifest and manifest.get("total_duration_s") is not None:
        return int(round(float(manifest["total_duration_s"])))
    return 1800


def _round_bpms_from_manifest(manifest: dict[str, Any] | None, slot: int, rd: dict[str, Any]) -> tuple[int, int]:
    if rd.get("bpm_start") is not None and rd.get("bpm_end") is not None:
        return int(rd["bpm_start"]), int(rd["bpm_end"])
    if manifest:
        for mr in manifest.get("rounds") or []:
            if int(mr.get("slot", -1)) == slot:
                passes = mr.get("passes") or []
                if passes:
                    return int(passes[0]["bpm"]), int(passes[-1]["bpm"])
    return 80, 100


class PostgresRepository:
    """Strict RLS-enforcing PostgreSQL 16 repository."""

    def __init__(self, db: DatabaseManager | None = None) -> None:
        self._db = db or db_manager

    async def ping(self) -> bool:
        return await self._db.ping()

    # ------------------------------------------------------------------
    # AUTH & DEMO PERSONAS
    # ------------------------------------------------------------------
    async def list_demo_personas(self) -> list[dict[str, Any]]:
        async with self._db.platform_session() as s:
            res = await s.execute(
                text(
                    """
                    SELECT u.id AS user_id, m.tenant_id, t.name AS tenant_name, u.email,
                           u.display_name, m.role, t.plan
                    FROM app_user u
                    JOIN membership m ON m.user_id = u.id
                    JOIN tenant t ON t.id = m.tenant_id
                    ORDER BY u.id
                    """
                )
            )
            return [
                {
                    "user_id": str(r["user_id"]),
                    "tenant_id": str(r["tenant_id"]),
                    "tenant_name": r["tenant_name"],
                    "email": r["email"],
                    "display_name": r["display_name"],
                    "role": r["role"],
                    "plan": r["plan"],
                }
                for r in res.mappings().all()
            ]

    async def get_user_by_identifier(self, identifier: str) -> dict[str, Any] | None:
        ident = identifier.strip().lower()
        if not ident:
            return None
        async with self._db.platform_session() as s:
            res = await s.execute(
                text(
                    """
                    SELECT u.id AS user_id, m.tenant_id, t.name AS tenant_name, u.email,
                           u.display_name, u.password_hash, u.locale, u.note_naming,
                           m.role, t.plan, t.monthly_ai_quota
                    FROM app_user u
                    JOIN membership m ON m.user_id = u.id
                    JOIN tenant t ON t.id = m.tenant_id
                    WHERE LOWER(u.email) = :ident
                       OR SPLIT_PART(LOWER(u.email), '@', 1) = :ident
                    ORDER BY CASE WHEN LOWER(u.email) = :ident THEN 0 ELSE 1 END
                    LIMIT 1
                    """
                ),
                {"ident": ident},
            )
            row = res.mappings().first()
            return dict(row) if row else None

    async def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        return await self.get_user_by_identifier(email)

    async def register_personal_user(
        self,
        *,
        display_name: str,
        email: str,
        password_hash: str,
        instrument: str = "guitar_6",
        level: str = "intermediate",
    ) -> dict[str, Any] | None:
        clean_email = email.strip().lower()
        tid = uuid.uuid4()
        uid = uuid.uuid4()
        tenant_name = f"Espacio Personal {display_name}"[:120]
        tuning = "bass_4_standard" if instrument == "bass_4" else "E_standard"
        scale_mm = 864 if instrument == "bass_4" else 648
        max_span = {"beginner": 100, "intermediate": 110, "advanced": 125}.get(level, 110)

        async with self._db.platform_session() as s:
            existing = (
                await s.execute(text("SELECT 1 FROM app_user WHERE LOWER(email) = :email LIMIT 1"), {"email": clean_email})
            ).scalar()
            if existing:
                return None

            await s.execute(
                text(
                    """
                    INSERT INTO tenant (id, kind, name, plan, ai_budget_usd_month, monthly_ai_quota)
                    VALUES (:tid, 'personal', :tname, 'free', 0.50, 20)
                    """
                ),
                {"tid": str(tid), "tname": tenant_name},
            )
            await s.execute(
                text(
                    """
                    INSERT INTO app_user (id, oidc_subject, email, display_name, password_hash, locale, note_naming)
                    VALUES (:uid, :sub, :email, :dname, :pwh, 'es-AR', 'cde')
                    """
                ),
                {
                    "uid": str(uid),
                    "sub": f"local|{uid.hex}",
                    "email": clean_email,
                    "dname": display_name[:120],
                    "pwh": password_hash,
                },
            )
            await s.execute(
                text("INSERT INTO membership (tenant_id, user_id, role) VALUES (:tid, :uid, 'owner')"),
                {"tid": str(tid), "uid": str(uid)},
            )

        # Create technical profile and starter routines strictly under new tenant's RLS context
        async with self._db.tenant_session(tid) as s:
            await s.execute(
                text(
                    """
                    INSERT INTO technical_profile
                        (tenant_id, user_id, instrument, tuning, scale_mm, frets, level,
                         max_span_mm, minutes_per_day, weekly_goal_sessions, clean_nps_by_technique)
                    VALUES (:tid, :uid, :inst, :tun, :smm, 22, :lvl, :span, 30, 3, CAST(:nps AS jsonb))
                    """
                ),
                {
                    "tid": str(tid),
                    "uid": str(uid),
                    "inst": instrument,
                    "tun": tuning,
                    "smm": scale_mm,
                    "lvl": level,
                    "span": max_span,
                    "nps": json.dumps(DEFAULT_CLEAN_NPS),
                },
            )

        catalog = await self.list_exercises(tid)
        prof = await self.get_technical_profile(tid, uid)
        starter_slugs = ("bajo-fundamentos-30", "descarga-30") if instrument == "bass_4" else ("express-20-pua", "tecnica-total-60")
        for slug in starter_slugs:
            preset = next((p for p in PRESET_ROUTINE_SPECS if p["slug"] == slug), None)
            if not preset:
                continue
            resolved = build_template_routine(
                constraints={"total_minutes": preset["minutes"]},
                profile=prof,
                catalog_exercises=catalog,
                slug=preset["slug"],
            )
            await self.create_routine_with_version(
                tenant_id=tid,
                owner_id=uid,
                title=preset["title"],
                description=preset["description"],
                slug=preset["slug"],
                is_catalog_preset=True,
                dsl=resolved.dsl,
                manifest=resolved.manifest,
                mei_xml=resolved.mei_xml,
                content_hash=resolved.content_hash,
                source="template",
                degraded=False,
                degraded_reason=None,
                rationale=None,
            )

        return {
            "user_id": uid,
            "tenant_id": tid,
            "tenant_name": tenant_name,
            "email": clean_email,
            "display_name": display_name[:120],
            "role": "owner",
            "plan": "free",
            "locale": "es-AR",
            "note_naming": "cde",
        }

    async def get_auth_user_details(self, tenant_id: UUID, user_id: UUID) -> dict[str, Any] | None:
        async with self._db.tenant_session(tenant_id) as s:
            res = await s.execute(
                text(
                    """
                    SELECT u.id AS user_id, m.tenant_id, t.name AS tenant_name, u.email,
                           u.display_name, u.locale, u.note_naming, m.role, t.plan, t.monthly_ai_quota
                    FROM app_user u
                    JOIN membership m ON m.user_id = u.id AND m.tenant_id = :tid
                    JOIN tenant t ON t.id = m.tenant_id
                    WHERE u.id = :uid
                    LIMIT 1
                    """
                ),
                {"tid": str(tenant_id), "uid": str(user_id)},
            )
            row = res.mappings().first()
            if not row:
                return None
            used, limit = await self._count_tenant_quota_in_tx(s, tenant_id, int(row["monthly_ai_quota"]))
            return {
                "user_id": str(row["user_id"]),
                "tenant_id": str(row["tenant_id"]),
                "tenant_name": row["tenant_name"],
                "email": row["email"],
                "display_name": row["display_name"],
                "role": row["role"],
                "plan": row["plan"],
                "locale": row["locale"],
                "note_naming": row["note_naming"],
                "ai_quota_used": used,
                "ai_quota_limit": limit,
            }

    async def _count_tenant_quota_in_tx(self, s: Any, tenant_id: UUID, quota_limit: int) -> tuple[int, int]:
        res = await s.execute(
            text(
                """
                SELECT count(*) FROM ai_job
                WHERE tenant_id = :tid
                  AND status IN ('succeeded', 'degraded', 'running', 'queued')
                  AND source IS DISTINCT FROM 'template'
                  AND created_at >= date_trunc('month', now())
                """
            ),
            {"tid": str(tenant_id)},
        )
        return int(res.scalar() or 0), quota_limit

    async def get_tenant_ai_quota(self, tenant_id: UUID) -> tuple[int, int]:
        async with self._db.tenant_session(tenant_id) as s:
            res = await s.execute(
                text("SELECT monthly_ai_quota FROM tenant WHERE id = :tid"),
                {"tid": str(tenant_id)},
            )
            limit = int(res.scalar() or 13)
            return await self._count_tenant_quota_in_tx(s, tenant_id, limit)

    # ------------------------------------------------------------------
    # TECHNICAL PROFILE & CALIBRATION
    # ------------------------------------------------------------------
    async def get_technical_profile(self, tenant_id: UUID, user_id: UUID) -> dict[str, Any]:
        async with self._db.tenant_session(tenant_id) as s:
            res = await s.execute(
                text(
                    """
                    SELECT instrument, tuning, scale_mm, frets, level, max_span_mm, laterality,
                           minutes_per_day, weekly_goal_sessions, clean_nps_by_technique,
                           pain_restricted, progression_frozen, pain_events_7d, pain_share_consent
                    FROM technical_profile
                    WHERE tenant_id = :tid AND user_id = :uid
                    ORDER BY updated_at DESC
                    LIMIT 1
                    """
                ),
                {"tid": str(tenant_id), "uid": str(user_id)},
            )
            row = res.mappings().first()
            if row:
                return dict(row)
            # Lazily create default technical profile for this tenant/user
            await s.execute(
                text(
                    """
                    INSERT INTO technical_profile (tenant_id, user_id)
                    VALUES (:tid, :uid)
                    ON CONFLICT (tenant_id, user_id, instrument) DO NOTHING
                    """
                ),
                {"tid": str(tenant_id), "uid": str(user_id)},
            )
            res2 = await s.execute(
                text(
                    """
                    SELECT instrument, tuning, scale_mm, frets, level, max_span_mm, laterality,
                           minutes_per_day, weekly_goal_sessions, clean_nps_by_technique,
                           pain_restricted, progression_frozen, pain_events_7d, pain_share_consent
                    FROM technical_profile
                    WHERE tenant_id = :tid AND user_id = :uid
                    LIMIT 1
                    """
                ),
                {"tid": str(tenant_id), "uid": str(user_id)},
            )
            return dict(res2.mappings().one())

    async def update_technical_profile(
        self, tenant_id: UUID, user_id: UUID, updates: dict[str, Any]
    ) -> dict[str, Any]:
        async with self._db.tenant_session(tenant_id) as s:
            if "note_naming" in updates and updates["note_naming"]:
                await s.execute(
                    text("UPDATE app_user SET note_naming = :nn WHERE id = :uid"),
                    {"nn": updates["note_naming"], "uid": str(user_id)},
                )

            # Ensure row exists
            res = await s.execute(
                text(
                    "SELECT id, instrument, level FROM technical_profile WHERE tenant_id = :tid AND user_id = :uid ORDER BY updated_at DESC LIMIT 1"
                ),
                {"tid": str(tenant_id), "uid": str(user_id)},
            )
            existing = res.mappings().first()
            if not existing:
                await s.execute(
                    text("INSERT INTO technical_profile (tenant_id, user_id) VALUES (:tid, :uid)"),
                    {"tid": str(tenant_id), "uid": str(user_id)},
                )
                res = await s.execute(
                    text("SELECT id, instrument, level FROM technical_profile WHERE tenant_id = :tid AND user_id = :uid LIMIT 1"),
                    {"tid": str(tenant_id), "uid": str(user_id)},
                )
                existing = res.mappings().one()

            prof_id = str(existing["id"])
            allowed_cols = {
                "instrument",
                "tuning",
                "level",
                "minutes_per_day",
                "weekly_goal_sessions",
                "pain_share_consent",
            }
            sets: list[str] = ["updated_at = now()"]
            params: dict[str, Any] = {"pid": prof_id, "tid": str(tenant_id)}
            for k, v in updates.items():
                if k in allowed_cols and v is not None:
                    sets.append(f"{k} = :{k}")
                    params[k] = v
            if updates.get("instrument") == "bass_4":
                sets.append("scale_mm = 864")
                if "tuning" not in updates:
                    sets.append("tuning = 'bass_4_standard'")
            elif updates.get("instrument") == "guitar_6":
                sets.append("scale_mm = 648")
            if updates.get("level") in ("beginner", "intermediate", "advanced"):
                span_map = {"beginner": 100, "intermediate": 110, "advanced": 125}
                sets.append(f"max_span_mm = {span_map[updates['level']]}")

            await s.execute(
                text(f"UPDATE technical_profile SET {', '.join(sets)} WHERE id = :pid AND tenant_id = :tid"),
                params,
            )
            res_out = await s.execute(
                text(
                    """
                    SELECT instrument, tuning, scale_mm, frets, level, max_span_mm, laterality,
                           minutes_per_day, weekly_goal_sessions, clean_nps_by_technique,
                           pain_restricted, progression_frozen, pain_events_7d, pain_share_consent
                    FROM technical_profile WHERE id = :pid
                    """
                ),
                {"pid": prof_id},
            )
            return dict(res_out.mappings().one())

    async def commit_calibration(
        self, tenant_id: UUID, user_id: UUID, technique: str, clean_nps: float
    ) -> dict[str, Any]:
        prof = await self.get_technical_profile(tenant_id, user_id)
        nps_map = dict(prof.get("clean_nps_by_technique") or {})
        nps_map[technique] = clean_nps
        async with self._db.tenant_session(tenant_id) as s:
            await s.execute(
                text(
                    """
                    UPDATE technical_profile
                    SET clean_nps_by_technique = CAST(:nps AS jsonb), updated_at = now()
                    WHERE tenant_id = :tid AND user_id = :uid
                    """
                ),
                {"nps": json.dumps(nps_map), "tid": str(tenant_id), "uid": str(user_id)},
            )
        return nps_map

    async def update_profile_pain_state(
        self,
        tenant_id: UUID,
        user_id: UUID,
        *,
        pain_restricted: bool,
        progression_frozen: bool,
        increment_pain_events: bool = False,
    ) -> None:
        async with self._db.tenant_session(tenant_id) as s:
            inc = "pain_events_7d + 1" if increment_pain_events else "pain_events_7d"
            await s.execute(
                text(
                    f"""
                    UPDATE technical_profile
                    SET pain_restricted = :pr,
                        progression_frozen = :pf,
                        pain_events_7d = {inc},
                        updated_at = now()
                    WHERE tenant_id = :tid AND user_id = :uid
                    """
                ),
                {"pr": pain_restricted, "pf": progression_frozen, "tid": str(tenant_id), "uid": str(user_id)},
            )

    # ------------------------------------------------------------------
    # CATALOG & HYBRID SEARCH (F5)
    # ------------------------------------------------------------------
    async def list_exercises(
        self,
        tenant_id: UUID,
        *,
        instrument: str | None = None,
        technique: str | None = None,
        phase: str | None = None,
        level: str | None = None,
    ) -> list[dict[str, Any]]:
        async with self._db.tenant_session(tenant_id) as s:
            clauses = ["1=1"]
            params: dict[str, Any] = {}
            if instrument:
                clauses.append("instrument = :instrument")
                params["instrument"] = instrument
            if technique:
                clauses.append("technique = :technique")
                params["technique"] = technique
            if phase:
                clauses.append("phase_default = :phase")
                params["phase"] = phase
            if level:
                clauses.append("level = :level")
                params["level"] = level
            res = await s.execute(
                text(
                    f"""
                    SELECT id, template_id, version, label, phase_default, technique, level,
                           instrument, primary_hand, high_load, license, theory_spec
                    FROM exercise
                    WHERE {' AND '.join(clauses)}
                    ORDER BY phase_default, technique, label
                    """
                ),
                params,
            )
            return [
                {
                    "id": str(r["id"]),
                    "template_id": r["template_id"],
                    "version": int(r["version"]),
                    "label": r["label"],
                    "phase_default": r["phase_default"],
                    "technique": r["technique"],
                    "level": r["level"],
                    "instrument": r["instrument"],
                    "primary_hand": r["primary_hand"],
                    "high_load": bool(r["high_load"]),
                    "license": r["license"],
                    "theory_spec": r["theory_spec"] or {},
                }
                for r in res.mappings().all()
            ]

    async def search_exercises(
        self,
        tenant_id: UUID,
        *,
        query: str,
        instrument: str | None = None,
        level: str | None = None,
        limit: int = 20,
    ) -> tuple[str, list[dict[str, Any]]]:
        async with self._db.tenant_session(tenant_id) as s:
            clauses = [
                "(search_tsv @@ plainto_tsquery('spanish', :q) OR label ILIKE :like_q OR technique ILIKE :like_q OR template_id ILIKE :like_q)"
            ]
            params: dict[str, Any] = {"q": query, "like_q": f"%{query}%", "lim": limit}
            if instrument:
                clauses.append("instrument = :instrument")
                params["instrument"] = instrument
            if level:
                clauses.append("level = :level")
                params["level"] = level

            res = await s.execute(
                text(
                    f"""
                    SELECT id, template_id, version, label, phase_default, technique, level,
                           instrument, primary_hand, high_load, license,
                           ts_rank_cd(search_tsv, plainto_tsquery('spanish', :q)) AS rank
                    FROM exercise
                    WHERE {' AND '.join(clauses)}
                    ORDER BY rank DESC, label ASC
                    LIMIT :lim
                    """
                ),
                params,
            )
            items = [
                {
                    "id": str(r["id"]),
                    "template_id": r["template_id"],
                    "version": int(r["version"]),
                    "label": r["label"],
                    "phase_default": r["phase_default"],
                    "technique": r["technique"],
                    "level": r["level"],
                    "instrument": r["instrument"],
                    "primary_hand": r["primary_hand"],
                    "high_load": bool(r["high_load"]),
                    "license": r["license"],
                }
                for r in res.mappings().all()
            ]
            return "fulltext_fallback", items

    # ------------------------------------------------------------------
    # ROUTINES, VERSIONS & MEI PIECES (STRICT RLS)
    # ------------------------------------------------------------------
    async def list_routines(self, tenant_id: UUID) -> list[dict[str, Any]]:
        async with self._db.tenant_session(tenant_id) as s:
            res = await s.execute(
                text(
                    """
                    SELECT r.id, r.slug, r.title, r.is_catalog_preset, r.updated_at,
                           rv.version, rv.dsl, rv.source, rv.degraded
                    FROM routine r
                    JOIN routine_version rv ON rv.id = r.active_version_id AND rv.tenant_id = r.tenant_id
                    ORDER BY r.is_catalog_preset DESC, r.updated_at DESC
                    """
                )
            )
            out: list[dict[str, Any]] = []
            for row in res.mappings().all():
                dsl = row["dsl"] or {}
                out.append(
                    {
                        "id": str(row["id"]),
                        "slug": row["slug"],
                        "title": row["title"],
                        "version": int(row["version"]),
                        "total_seconds": _extract_dsl_total_seconds(dsl),
                        "key": str(dsl.get("key", "A")),
                        "instrument": _extract_dsl_instrument(dsl),
                        "source": row["source"],
                        "degraded": bool(row["degraded"]),
                        "is_catalog_preset": bool(row["is_catalog_preset"]),
                        "updated_at": _iso(row["updated_at"]),
                    }
                )
            return out

    async def get_routine_detail(self, tenant_id: UUID, routine_id: UUID) -> dict[str, Any] | None:
        async with self._db.tenant_session(tenant_id) as s:
            res = await s.execute(
                text(
                    """
                    SELECT r.id, r.title, rv.id AS version_id, rv.version, rv.etag, rv.source,
                           rv.degraded, rv.degraded_reason, rv.rationale, rv.content_hash,
                           rv.dsl, mp.manifest
                    FROM routine r
                    JOIN routine_version rv ON rv.id = r.active_version_id AND rv.tenant_id = r.tenant_id
                    JOIN mei_piece mp ON mp.tenant_id = rv.tenant_id AND mp.content_hash = rv.content_hash
                    WHERE r.id = :rid
                    LIMIT 1
                    """
                ),
                {"rid": str(routine_id)},
            )
            row = res.mappings().first()
            if not row:
                return None
            return {
                "id": str(row["id"]),
                "version_id": str(row["version_id"]),
                "version": int(row["version"]),
                "etag": row["etag"],
                "title": row["title"],
                "source": row["source"],
                "degraded": bool(row["degraded"]),
                "degraded_reason": row["degraded_reason"],
                "rationale": row["rationale"],
                "content_hash": row["content_hash"],
                "score_url": f"/v1/routines/{row['id']}/score",
                "dsl": row["dsl"],
                "manifest": row["manifest"],
            }

    async def get_routine_score(self, tenant_id: UUID, routine_id: UUID) -> tuple[str, str] | None:
        async with self._db.tenant_session(tenant_id) as s:
            res = await s.execute(
                text(
                    """
                    SELECT mp.content_hash, mp.mei_xml
                    FROM routine r
                    JOIN routine_version rv ON rv.id = r.active_version_id AND rv.tenant_id = r.tenant_id
                    JOIN mei_piece mp ON mp.tenant_id = rv.tenant_id AND mp.content_hash = rv.content_hash
                    WHERE r.id = :rid
                    LIMIT 1
                    """
                ),
                {"rid": str(routine_id)},
            )
            row = res.mappings().first()
            if not row:
                return None
            return str(row["content_hash"]), str(row["mei_xml"])

    async def create_routine_with_version(
        self,
        *,
        tenant_id: UUID,
        owner_id: UUID,
        title: str,
        description: str,
        slug: str | None,
        is_catalog_preset: bool,
        dsl: dict[str, Any],
        manifest: dict[str, Any],
        mei_xml: str,
        content_hash: str,
        source: str,
        degraded: bool,
        degraded_reason: str | None,
        rationale: str | None,
        routine_id: UUID | None = None,
    ) -> dict[str, Any]:
        rid = routine_id or uuid.uuid4()
        vid = uuid.uuid4()
        etag = f'W/"{rid}:v1:{content_hash[7:19]}"'
        async with self._db.tenant_session(tenant_id) as s:
            await s.execute(
                text(
                    """
                    INSERT INTO mei_piece (tenant_id, content_hash, mei_xml, manifest, engine_version)
                    VALUES (:tid, :ch, :xml, CAST(:man AS jsonb), :ev)
                    ON CONFLICT (tenant_id, content_hash) DO NOTHING
                    """
                ),
                {
                    "tid": str(tenant_id),
                    "ch": content_hash,
                    "xml": mei_xml,
                    "man": json.dumps(manifest),
                    "ev": ENGINE_VERSION,
                },
            )
            await s.execute(
                text(
                    """
                    INSERT INTO routine (id, tenant_id, owner_id, slug, title, description, is_catalog_preset, active_version_id)
                    VALUES (:rid, :tid, :oid, :slug, :title, :desc, :preset, :vid)
                    """
                ),
                {
                    "rid": str(rid),
                    "tid": str(tenant_id),
                    "oid": str(owner_id),
                    "slug": slug,
                    "title": title[:120],
                    "desc": description,
                    "preset": is_catalog_preset,
                    "vid": str(vid),
                },
            )
            await s.execute(
                text(
                    """
                    INSERT INTO routine_version
                        (id, tenant_id, routine_id, version, parent_version_id, etag, dsl, content_hash,
                         source, degraded, degraded_reason, rationale, created_by)
                    VALUES
                        (:vid, :tid, :rid, 1, NULL, :etag, CAST(:dsl AS jsonb), :ch,
                         :source, :degraded, :dreason, :rationale, :uid)
                    """
                ),
                {
                    "vid": str(vid),
                    "tid": str(tenant_id),
                    "rid": str(rid),
                    "etag": etag,
                    "dsl": json.dumps(dsl),
                    "ch": content_hash,
                    "source": source,
                    "degraded": degraded,
                    "dreason": degraded_reason,
                    "rationale": rationale[:280] if rationale else None,
                    "uid": str(owner_id),
                },
            )
            await self._insert_routine_rounds_in_tx(s, tenant_id, vid, dsl.get("rounds") or [], manifest)

        return {
            "id": str(rid),
            "version_id": str(vid),
            "version": 1,
            "etag": etag,
            "title": title[:120],
            "source": source,
            "degraded": degraded,
            "degraded_reason": degraded_reason,
            "rationale": rationale[:280] if rationale else None,
            "content_hash": content_hash,
            "score_url": f"/v1/routines/{rid}/score",
            "dsl": dsl,
            "manifest": manifest,
        }

    async def append_routine_version(
        self,
        *,
        tenant_id: UUID,
        routine_id: UUID,
        actor_user_id: UUID,
        title: str | None,
        dsl: dict[str, Any],
        manifest: dict[str, Any],
        mei_xml: str,
        content_hash: str,
        source: str,
        degraded: bool = False,
        degraded_reason: str | None = None,
        diff: Any = None,
        rationale: str | None = None,
    ) -> dict[str, Any] | None:
        async with self._db.tenant_session(tenant_id) as s:
            res = await s.execute(
                text(
                    """
                    SELECT r.id, r.title, rv.id AS prev_vid, rv.version AS prev_ver
                    FROM routine r
                    JOIN routine_version rv ON rv.id = r.active_version_id AND rv.tenant_id = r.tenant_id
                    WHERE r.id = :rid
                    """
                ),
                {"rid": str(routine_id)},
            )
            cur = res.mappings().first()
            if not cur:
                return None

            new_ver = int(cur["prev_ver"]) + 1
            vid = uuid.uuid4()
            etag = f'W/"{routine_id}:v{new_ver}:{content_hash[7:19]}"'
            new_title = (title or cur["title"])[:120]

            await s.execute(
                text(
                    """
                    INSERT INTO mei_piece (tenant_id, content_hash, mei_xml, manifest, engine_version)
                    VALUES (:tid, :ch, :xml, CAST(:man AS jsonb), :ev)
                    ON CONFLICT (tenant_id, content_hash) DO NOTHING
                    """
                ),
                {
                    "tid": str(tenant_id),
                    "ch": content_hash,
                    "xml": mei_xml,
                    "man": json.dumps(manifest),
                    "ev": ENGINE_VERSION,
                },
            )
            await s.execute(
                text(
                    """
                    INSERT INTO routine_version
                        (id, tenant_id, routine_id, version, parent_version_id, etag, dsl, content_hash,
                         source, degraded, degraded_reason, diff, rationale, created_by)
                    VALUES
                        (:vid, :tid, :rid, :ver, :pvid, :etag, CAST(:dsl AS jsonb), :ch,
                         :source, :degraded, :dreason, CAST(:diff AS jsonb), :rationale, :uid)
                    """
                ),
                {
                    "vid": str(vid),
                    "tid": str(tenant_id),
                    "rid": str(routine_id),
                    "ver": new_ver,
                    "pvid": str(cur["prev_vid"]),
                    "etag": etag,
                    "dsl": json.dumps(dsl),
                    "ch": content_hash,
                    "source": source,
                    "degraded": degraded,
                    "dreason": degraded_reason,
                    "diff": json.dumps(diff) if diff is not None else None,
                    "rationale": rationale[:280] if rationale else None,
                    "uid": str(actor_user_id),
                },
            )
            await s.execute(
                text(
                    """
                    UPDATE routine SET active_version_id = :vid, title = :title, updated_at = now()
                    WHERE id = :rid AND tenant_id = :tid
                    """
                ),
                {"vid": str(vid), "title": new_title, "rid": str(routine_id), "tid": str(tenant_id)},
            )
            await self._insert_routine_rounds_in_tx(s, tenant_id, vid, dsl.get("rounds") or [], manifest)

            return {
                "id": str(routine_id),
                "version_id": str(vid),
                "version": new_ver,
                "etag": etag,
                "title": new_title,
                "source": source,
                "degraded": degraded,
                "degraded_reason": degraded_reason,
                "rationale": rationale[:280] if rationale else None,
                "content_hash": content_hash,
                "score_url": f"/v1/routines/{routine_id}/score",
                "dsl": dsl,
                "manifest": manifest,
            }

    async def _insert_routine_rounds_in_tx(
        self,
        s: Any,
        tenant_id: UUID,
        version_id: UUID,
        rounds: list[dict[str, Any]],
        manifest: dict[str, Any] | None = None,
    ) -> None:
        # Resolve fallback exercise UUID if any round omitted a valid UUID
        fallback_ex = (await s.execute(text("SELECT id FROM exercise LIMIT 1"))).scalar()
        for rd in rounds:
            ex_id_str = str(rd.get("exercise_id") or "")
            try:
                UUID(ex_id_str)
            except ValueError:
                ex_id_str = str(fallback_ex) if fallback_ex else ""
            if not ex_id_str:
                continue
            slot = int(rd["slot"])
            secs = int(rd.get("seconds") or rd.get("duration_s") or 120)
            bpm_start, bpm_end = _round_bpms_from_manifest(manifest, slot, rd)
            await s.execute(
                text(
                    """
                    INSERT INTO routine_round
                        (routine_version_id, tenant_id, slot, phase, exercise_id, seconds,
                         bpm_start, bpm_end, tempo_profile, locked)
                    VALUES (:vid, :tid, :slot, :phase, :exid, :secs, :bs, :be, :tp, :locked)
                    ON CONFLICT (routine_version_id, slot) DO NOTHING
                    """
                ),
                {
                    "vid": str(version_id),
                    "tid": str(tenant_id),
                    "slot": slot,
                    "phase": rd["phase"],
                    "exid": ex_id_str,
                    "secs": max(30, secs),
                    "bs": max(30, min(300, bpm_start)),
                    "be": max(30, min(300, bpm_end)),
                    "tp": rd.get("tempo_profile", "standard"),
                    "locked": bool(rd.get("locked", False)),
                },
            )

    # ------------------------------------------------------------------
    # ASYNC AI JOBS & WORKER QUEUE (FOR UPDATE SKIP LOCKED)
    # ------------------------------------------------------------------
    async def create_or_get_ai_job(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        function: str,
        idempotency_key: str,
        request_body_hash: str,
        traceparent: str | None,
        execution_mode: str,
        payload: dict[str, Any],
    ) -> tuple[dict[str, Any], str]:
        """Return (job_dict, outcome) where outcome is 'created', 'replayed', or 'conflict'."""
        async with self._db.tenant_session(tenant_id) as s:
            existing = (
                await s.execute(
                    text("SELECT * FROM ai_job WHERE tenant_id = :tid AND idempotency_key = :ik LIMIT 1"),
                    {"tid": str(tenant_id), "ik": idempotency_key},
                )
            ).mappings().first()
            if existing:
                if existing["request_body_hash"] != request_body_hash:
                    return dict(existing), "conflict"
                return dict(existing), "replayed"

            job_id = uuid.uuid4()
            deadline = datetime.now(timezone.utc) + timedelta(minutes=3)
            res = await s.execute(
                text(
                    """
                    INSERT INTO ai_job
                        (id, tenant_id, user_id, function, status, stage, progress_pct,
                         idempotency_key, request_body_hash, traceparent, execution_mode,
                         degradation_level, payload, deadline_at)
                    VALUES
                        (:id, :tid, :uid, :fn, 'queued', 'queued', 5,
                         :ik, :rbh, :tp, :emode, 'L0', CAST(:payload AS jsonb), :deadline)
                    RETURNING *
                    """
                ),
                {
                    "id": str(job_id),
                    "tid": str(tenant_id),
                    "uid": str(user_id),
                    "fn": function,
                    "ik": idempotency_key,
                    "rbh": request_body_hash,
                    "tp": traceparent,
                    "emode": execution_mode,
                    "payload": json.dumps(payload),
                    "deadline": deadline,
                },
            )
            return dict(res.mappings().one()), "created"

    async def get_ai_job(
        self, tenant_id: UUID, job_id: UUID, *, is_platform_admin: bool = False
    ) -> dict[str, Any] | None:
        role = "platform_admin" if is_platform_admin else ""
        async with self._db.tenant_session(tenant_id, role=role) as s:
            res = await s.execute(
                text("SELECT * FROM ai_job WHERE id = :jid LIMIT 1"),
                {"jid": str(job_id)},
            )
            row = res.mappings().first()
            return _row_to_job_status(dict(row)) if row else None

    async def cancel_ai_job(self, tenant_id: UUID, job_id: UUID) -> dict[str, Any] | None:
        async with self._db.tenant_session(tenant_id) as s:
            res = await s.execute(
                text(
                    """
                    UPDATE ai_job
                    SET status = CASE WHEN status IN ('queued', 'running') THEN 'cancelled' ELSE status END,
                        stage = CASE WHEN status IN ('queued', 'running') THEN 'cancelled' ELSE stage END,
                        updated_at = now()
                    WHERE id = :jid AND tenant_id = :tid
                    RETURNING *
                    """
                ),
                {"jid": str(job_id), "tid": str(tenant_id)},
            )
            row = res.mappings().first()
            return _row_to_job_status(dict(row)) if row else None

    async def claim_next_queued_job(self, lease_seconds: int = 60) -> dict[str, Any] | None:
        """Worker claim via FOR UPDATE SKIP LOCKED inside platform_admin TX (ENGINE_ABI.md Sec 6)."""
        async with self._db.platform_session() as s:
            res = await s.execute(
                text(
                    """
                    SELECT * FROM ai_job
                    WHERE status = 'queued'
                       OR (status = 'running' AND lease_until IS NOT NULL AND lease_until < now())
                    ORDER BY created_at ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                    """
                )
            )
            row = res.mappings().first()
            if not row:
                return None
            lease_until = datetime.now(timezone.utc) + timedelta(seconds=lease_seconds)
            upd = await s.execute(
                text(
                    """
                    UPDATE ai_job
                    SET status = 'running', stage = 'preparing', progress_pct = 15,
                        attempts = attempts + 1, lease_until = :lease, updated_at = now()
                    WHERE id = :jid
                    RETURNING *
                    """
                ),
                {"lease": lease_until, "jid": str(row["id"])},
            )
            return dict(upd.mappings().one())

    async def update_job_stage(
        self, tenant_id: UUID, job_id: UUID, *, stage: str, progress_pct: int
    ) -> None:
        async with self._db.tenant_session(tenant_id) as s:
            await s.execute(
                text(
                    """
                    UPDATE ai_job
                    SET stage = :st, progress_pct = :pct, updated_at = now()
                    WHERE id = :jid AND tenant_id = :tid AND status = 'running'
                    """
                ),
                {"st": stage, "pct": min(99, max(0, progress_pct)), "jid": str(job_id), "tid": str(tenant_id)},
            )

    async def finalize_job(
        self,
        *,
        tenant_id: UUID,
        job_id: UUID,
        status: str,
        stage: str,
        model_key: str | None,
        execution_mode: str,
        degradation_level: str,
        source: str | None,
        degraded: bool,
        degraded_reason: str | None,
        tokens_in: int,
        tokens_out: int,
        latency_ms: int,
        cost_usd: float,
        result: dict[str, Any] | None,
        routine_version_id: UUID | None = None,
    ) -> None:
        if model_key:
            provider = model_key.split(":", 1)[0]
            base = model_key.split(":", 1)[1] if ":" in model_key else model_key
            if provider in ("gemini", "ollama", "anthropic", "vllm", "deterministic"):
                await self.ensure_model_endpoint(model_key=model_key, provider=provider, base_model=base)
        async with self._db.tenant_session(tenant_id) as s:
            await s.execute(
                text(
                    """
                    UPDATE ai_job
                    SET status = :status,
                        stage = :stage,
                        progress_pct = 100,
                        model_key = :mkey,
                        execution_mode = :emode,
                        degradation_level = :dlevel,
                        source = :source,
                        degraded = :degraded,
                        degraded_reason = :dreason,
                        tokens_in = :tin,
                        tokens_out = :tout,
                        latency_ms = :lat,
                        cost_usd = :cost,
                        result = CAST(:res AS jsonb),
                        routine_version_id = :rvid,
                        lease_until = NULL,
                        updated_at = now()
                    WHERE id = :jid AND tenant_id = :tid
                    """
                ),
                {
                    "status": status,
                    "stage": stage,
                    "mkey": model_key,
                    "emode": execution_mode,
                    "dlevel": degradation_level,
                    "source": source,
                    "degraded": degraded,
                    "dreason": degraded_reason,
                    "tin": tokens_in,
                    "tout": tokens_out,
                    "lat": latency_ms,
                    "cost": cost_usd,
                    "res": json.dumps(result) if result is not None else None,
                    "rvid": str(routine_version_id) if routine_version_id else None,
                    "jid": str(job_id),
                    "tid": str(tenant_id),
                },
            )

    # ------------------------------------------------------------------
    # RUNTIME CACHE & SINGLE-USE SSE TICKETS
    # ------------------------------------------------------------------
    async def cache_get(self, tenant_id: UUID, cache_key: str) -> dict[str, Any] | None:
        async with self._db.tenant_session(tenant_id) as s:
            res = await s.execute(
                text(
                    "SELECT value FROM runtime_cache WHERE cache_key = :k AND expires_at > now() LIMIT 1"
                ),
                {"k": cache_key},
            )
            row = res.mappings().first()
            return dict(row["value"]) if row and isinstance(row["value"], dict) else None

    async def cache_set(
        self, tenant_id: UUID, cache_key: str, value: dict[str, Any], ttl_seconds: int = 300
    ) -> None:
        expires = datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)
        async with self._db.tenant_session(tenant_id) as s:
            await s.execute(
                text(
                    """
                    INSERT INTO runtime_cache (cache_key, tenant_id, value, expires_at)
                    VALUES (:k, :tid, CAST(:v AS jsonb), :exp)
                    ON CONFLICT (cache_key) DO UPDATE SET value = EXCLUDED.value, expires_at = EXCLUDED.expires_at
                    """
                ),
                {"k": cache_key, "tid": str(tenant_id), "v": json.dumps(value), "exp": expires},
            )

    async def store_sse_ticket(
        self, tenant_id: UUID, jti: str, job_id: UUID, ttl_seconds: int = 60
    ) -> None:
        await self.cache_set(tenant_id, f"sse:{jti}", {"job_id": str(job_id)}, ttl_seconds=ttl_seconds)

    async def consume_sse_ticket(self, tenant_id: UUID, jti: str) -> bool:
        async with self._db.tenant_session(tenant_id) as s:
            res = await s.execute(
                text(
                    """
                    DELETE FROM runtime_cache
                    WHERE cache_key = :k AND tenant_id = :tid AND expires_at > now()
                    RETURNING cache_key
                    """
                ),
                {"k": f"sse:{jti}", "tid": str(tenant_id)},
            )
            return res.scalar() is not None

    # ------------------------------------------------------------------
    # SESSIONS, ROUND RESULTS & PROGRESS
    # ------------------------------------------------------------------
    async def upsert_practice_session(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        session_id: UUID,
        routine_version_id: UUID,
        started_at: datetime,
    ) -> dict[str, Any] | None:
        async with self._db.tenant_session(tenant_id) as s:
            # Verify routine_version_id belongs to tenant via RLS
            rv = (
                await s.execute(
                    text("SELECT id FROM routine_version WHERE id = :rvid LIMIT 1"),
                    {"rvid": str(routine_version_id)},
                )
            ).scalar()
            if not rv:
                return None

            await s.execute(
                text(
                    """
                    INSERT INTO practice_session (id, tenant_id, user_id, routine_version_id, started_at)
                    VALUES (:sid, :tid, :uid, :rvid, :st)
                    ON CONFLICT (id) DO NOTHING
                    """
                ),
                {
                    "sid": str(session_id),
                    "tid": str(tenant_id),
                    "uid": str(user_id),
                    "rvid": str(routine_version_id),
                    "st": started_at,
                },
            )
            cnt = (
                await s.execute(
                    text("SELECT count(*) FROM round_result WHERE session_id = :sid"),
                    {"sid": str(session_id)},
                )
            ).scalar()
            return {
                "session_id": str(session_id),
                "routine_version_id": str(routine_version_id),
                "started_at": _iso(started_at),
                "rounds_recorded": int(cnt or 0),
            }

    async def get_recent_technique_scores(
        self, tenant_id: UUID, user_id: UUID, technique: str, limit: int = 2
    ) -> tuple[list[float], int | None]:
        async with self._db.tenant_session(tenant_id) as s:
            res = await s.execute(
                text(
                    """
                    SELECT rr.accuracy_score, rr.bpm_target, rr.recorded_at
                    FROM round_result rr
                    JOIN practice_session ps ON ps.id = rr.session_id AND ps.tenant_id = rr.tenant_id
                    WHERE ps.user_id = :uid AND rr.technique = :tech
                    ORDER BY rr.recorded_at DESC
                    LIMIT :lim
                    """
                ),
                {"uid": str(user_id), "tech": technique, "lim": limit},
            )
            rows = list(reversed(res.mappings().all()))
            scores = [float(r["accuracy_score"]) for r in rows]
            week_res = await s.execute(
                text(
                    """
                    SELECT rr.bpm_target
                    FROM round_result rr
                    JOIN practice_session ps ON ps.id = rr.session_id AND ps.tenant_id = rr.tenant_id
                    WHERE ps.user_id = :uid AND rr.technique = :tech
                      AND rr.recorded_at >= now() - interval '7 days'
                    ORDER BY rr.recorded_at ASC
                    LIMIT 1
                    """
                ),
                {"uid": str(user_id), "tech": technique},
            )
            week_bpm = week_res.scalar()
            return scores, int(week_bpm) if week_bpm is not None else None

    async def record_round_result(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        session_id: UUID,
        slot: int,
        client_result_id: UUID,
        routine_version_id: UUID,
        technique: str,
        self_rating: str | None,
        accuracy_score: float,
        slow_stage_score: float | None,
        timing_dev_ms_p95: float | None,
        bpm_target: int,
        bpm_reached: int,
        next_bpm_target: int,
        progression_rule: str,
        explanation: str,
    ) -> tuple[dict[str, Any] | None, str]:
        """Return (response_dict, outcome) where outcome in {'created', 'duplicate', 'conflict', 'not_found'}."""
        async with self._db.tenant_session(tenant_id) as s:
            # Auto-create session if offline outbox posts round before session PUT, provided rv exists in tenant
            rv_row = (
                await s.execute(
                    text("SELECT id, dsl FROM routine_version WHERE id = :rvid LIMIT 1"),
                    {"rvid": str(routine_version_id)},
                )
            ).mappings().first()
            if not rv_row:
                return None, "not_found"

            rounds_total = max(1, len((rv_row["dsl"] or {}).get("rounds") or []))

            await s.execute(
                text(
                    """
                    INSERT INTO practice_session (id, tenant_id, user_id, routine_version_id, started_at)
                    VALUES (:sid, :tid, :uid, :rvid, now())
                    ON CONFLICT (id) DO NOTHING
                    """
                ),
                {
                    "sid": str(session_id),
                    "tid": str(tenant_id),
                    "uid": str(user_id),
                    "rvid": str(routine_version_id),
                },
            )

            existing = (
                await s.execute(
                    text("SELECT * FROM round_result WHERE client_result_id = :crid LIMIT 1"),
                    {"crid": str(client_result_id)},
                )
            ).mappings().first()

            if existing:
                if (
                    str(existing["session_id"]) != str(session_id)
                    or int(existing["slot"]) != slot
                    or str(existing["technique"]) != technique
                ):
                    return None, "conflict"
                cnt = int(
                    (
                        await s.execute(
                            text("SELECT count(*) FROM round_result WHERE session_id = :sid"),
                            {"sid": str(session_id)},
                        )
                    ).scalar()
                    or 0
                )
                return {
                    "client_result_id": str(client_result_id),
                    "duplicate": True,
                    "progression": {
                        "next_bpm_target": int(existing["next_bpm_target"]),
                        "rule": existing["progression_rule"],
                        "explanation": explanation,
                    },
                    "session": {"rounds_recorded": cnt, "rounds_total": rounds_total},
                }, "duplicate"

            await s.execute(
                text(
                    """
                    INSERT INTO round_result
                        (client_result_id, session_id, tenant_id, slot, technique, self_rating,
                         accuracy_score, slow_stage_score, timing_dev_ms_p95, bpm_target,
                         bpm_reached, next_bpm_target, progression_rule)
                    VALUES
                        (:crid, :sid, :tid, :slot, :tech, :sr, :acc, :slow, :tdev, :bt, :br, :nbt, :rule)
                    """
                ),
                {
                    "crid": str(client_result_id),
                    "sid": str(session_id),
                    "tid": str(tenant_id),
                    "slot": slot,
                    "tech": technique,
                    "sr": self_rating,
                    "acc": accuracy_score,
                    "slow": slow_stage_score,
                    "tdev": timing_dev_ms_p95,
                    "bt": bpm_target,
                    "br": bpm_reached,
                    "nbt": next_bpm_target,
                    "rule": progression_rule,
                },
            )
            cnt = int(
                (
                    await s.execute(
                        text("SELECT count(*) FROM round_result WHERE session_id = :sid"),
                        {"sid": str(session_id)},
                    )
                ).scalar()
                or 1
            )
            return {
                "client_result_id": str(client_result_id),
                "duplicate": False,
                "progression": {
                    "next_bpm_target": next_bpm_target,
                    "rule": progression_rule,
                    "explanation": explanation,
                },
                "session": {"rounds_recorded": cnt, "rounds_total": rounds_total},
            }, "created"

    async def get_session_with_rounds(
        self, tenant_id: UUID, session_id: UUID
    ) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
        async with self._db.tenant_session(tenant_id) as s:
            sess = (
                await s.execute(
                    text("SELECT * FROM practice_session WHERE id = :sid LIMIT 1"),
                    {"sid": str(session_id)},
                )
            ).mappings().first()
            if not sess:
                return None
            rounds = (
                await s.execute(
                    text("SELECT * FROM round_result WHERE session_id = :sid ORDER BY slot"),
                    {"sid": str(session_id)},
                )
            ).mappings().all()
            return dict(sess), [dict(r) for r in rounds]

    async def complete_practice_session(
        self,
        *,
        tenant_id: UUID,
        session_id: UUID,
        completed_at: datetime,
        pain_semaphore: str,
        pain_score_consented: int | None,
        pain_body_area: str | None,
        coaching_text: str,
        coaching_source: str,
    ) -> None:
        async with self._db.tenant_session(tenant_id) as s:
            await s.execute(
                text(
                    """
                    UPDATE practice_session
                    SET completed_at = :cat,
                        pain_semaphore = :sem,
                        pain_score_consented = :psc,
                        pain_body_area = :area,
                        coaching_text = :ct,
                        coaching_source = :cs
                    WHERE id = :sid AND tenant_id = :tid
                    """
                ),
                {
                    "cat": completed_at,
                    "sem": pain_semaphore,
                    "psc": pain_score_consented,
                    "area": pain_body_area[:40] if pain_body_area else None,
                    "ct": coaching_text[:600],
                    "cs": coaching_source,
                    "sid": str(session_id),
                    "tid": str(tenant_id),
                },
            )

    async def get_progress_summary(self, tenant_id: UUID, user_id: UUID) -> dict[str, Any]:
        prof = await self.get_technical_profile(tenant_id, user_id)
        weekly_goal = int(prof.get("weekly_goal_sessions", 3))
        clean_nps = dict(prof.get("clean_nps_by_technique") or {})

        async with self._db.tenant_session(tenant_id) as s:
            wk_cnt = int(
                (
                    await s.execute(
                        text(
                            """
                            SELECT count(*) FROM practice_session
                            WHERE user_id = :uid AND completed_at IS NOT NULL
                              AND completed_at >= now() - interval '7 days'
                            """
                        ),
                        {"uid": str(user_id)},
                    )
                ).scalar()
                or 0
            )
            hist_rows = (
                await s.execute(
                    text(
                        """
                        SELECT rr.recorded_at, rr.technique, rr.bpm_target, rr.next_bpm_target
                        FROM round_result rr
                        JOIN practice_session ps ON ps.id = rr.session_id AND ps.tenant_id = rr.tenant_id
                        WHERE ps.user_id = :uid
                        ORDER BY rr.recorded_at DESC
                        LIMIT 40
                        """
                    ),
                    {"uid": str(user_id)},
                )
            ).mappings().all()

        history = [
            {
                "date": _iso(r["recorded_at"])[:10],
                "technique": r["technique"],
                "clean_nps": nps_from_bpm(int(r["bpm_target"]), 4),
                "bpm_target": int(r["bpm_target"]),
            }
            for r in reversed(hist_rows)
        ]
        practiced = {r["technique"] for r in hist_rows}
        all_families = ["alt_picking", "scales_3nps", "legato", "string_skipping", "intervals", "sweep", "chord_arpeggio"]
        missing = [f for f in all_families if f not in practiced]
        return {
            "weekly_sessions_completed": wk_cnt,
            "weekly_goal": weekly_goal,
            "wildcard_available": True,
            "consistency_weeks": max(1, wk_cnt // max(1, weekly_goal)),
            "clean_nps_by_technique": clean_nps,
            "history": history,
            "missing_families": missing,
        }

    # ------------------------------------------------------------------
    # TEACHER ASSIGNMENTS & PROGRESS (LEY 25.326: SEMAPHORE ONLY!)
    # ------------------------------------------------------------------
    async def list_assignments(self, tenant_id: UUID, user_id: UUID, role: str) -> list[dict[str, Any]]:
        async with self._db.tenant_session(tenant_id) as s:
            where = "a.student_id = :uid" if role == "student" else "1=1"
            res = await s.execute(
                text(
                    f"""
                    SELECT a.id, a.routine_version_id, r.title AS routine_title,
                           a.teacher_id, a.student_id, u.display_name AS student_name,
                           a.due_date, a.notes, a.created_at
                    FROM assignment a
                    JOIN routine_version rv ON rv.id = a.routine_version_id AND rv.tenant_id = a.tenant_id
                    JOIN routine r ON r.id = rv.routine_id AND r.tenant_id = rv.tenant_id
                    JOIN app_user u ON u.id = a.student_id
                    WHERE {where}
                    ORDER BY a.created_at DESC
                    """
                ),
                {"uid": str(user_id)},
            )
            return [
                {
                    "id": str(row["id"]),
                    "routine_version_id": str(row["routine_version_id"]),
                    "routine_title": row["routine_title"],
                    "teacher_id": str(row["teacher_id"]),
                    "student_id": str(row["student_id"]),
                    "student_name": row["student_name"],
                    "due_date": _iso(row["due_date"]),
                    "notes": row["notes"],
                    "created_at": _iso(row["created_at"]),
                }
                for row in res.mappings().all()
            ]

    async def create_assignment(
        self,
        *,
        tenant_id: UUID,
        teacher_id: UUID,
        routine_version_id: UUID,
        student_id: UUID,
        due_date: date | None,
        notes: str,
    ) -> dict[str, Any] | None:
        async with self._db.tenant_session(tenant_id) as s:
            rv = (
                await s.execute(
                    text(
                        """
                        SELECT rv.id, r.title FROM routine_version rv
                        JOIN routine r ON r.id = rv.routine_id AND r.tenant_id = rv.tenant_id
                        WHERE rv.id = :rvid
                        """
                    ),
                    {"rvid": str(routine_version_id)},
                )
            ).mappings().first()
            stu = (
                await s.execute(
                    text(
                        """
                        SELECT u.id, u.display_name FROM membership m
                        JOIN app_user u ON u.id = m.user_id
                        WHERE m.tenant_id = :tid AND m.user_id = :sid
                        """
                    ),
                    {"tid": str(tenant_id), "sid": str(student_id)},
                )
            ).mappings().first()
            if not rv or not stu:
                return None

            aid = uuid.uuid4()
            res = await s.execute(
                text(
                    """
                    INSERT INTO assignment (id, tenant_id, routine_version_id, teacher_id, student_id, due_date, notes)
                    VALUES (:id, :tid, :rvid, :teacher, :student, :due, :notes)
                    RETURNING created_at
                    """
                ),
                {
                    "id": str(aid),
                    "tid": str(tenant_id),
                    "rvid": str(routine_version_id),
                    "teacher": str(teacher_id),
                    "student": str(student_id),
                    "due": due_date,
                    "notes": notes[:280],
                },
            )
            created_at = res.scalar()
            return {
                "id": str(aid),
                "routine_version_id": str(routine_version_id),
                "routine_title": rv["title"],
                "teacher_id": str(teacher_id),
                "student_id": str(student_id),
                "student_name": stu["display_name"],
                "due_date": _iso(due_date),
                "notes": notes[:280],
                "created_at": _iso(created_at),
            }

    async def get_teacher_students_progress(self, tenant_id: UUID) -> dict[str, Any]:
        """Ley 25.326: STRICTLY returns derived pain_semaphore (green|amber|red) — NEVER raw pain score."""
        async with self._db.tenant_session(tenant_id) as s:
            rows = (
                await s.execute(
                    text(
                        """
                        SELECT u.id AS student_id, u.display_name,
                               COALESCE(tp.weekly_goal_sessions, 3) AS weekly_goal,
                               COALESCE(tp.pain_restricted, false) AS pain_restricted,
                               COALESCE(tp.progression_frozen, false) AS progression_frozen,
                               (SELECT count(*) FROM practice_session ps
                                WHERE ps.user_id = u.id AND ps.completed_at >= now() - interval '7 days') AS sessions_7d,
                               (SELECT ps.pain_semaphore FROM practice_session ps
                                WHERE ps.user_id = u.id ORDER BY ps.started_at DESC LIMIT 1) AS latest_semaphore,
                               (SELECT r.title FROM assignment a
                                JOIN routine_version rv ON rv.id = a.routine_version_id
                                JOIN routine r ON r.id = rv.routine_id
                                WHERE a.student_id = u.id ORDER BY a.created_at DESC LIMIT 1) AS routine_title
                        FROM membership m
                        JOIN app_user u ON u.id = m.user_id
                        LEFT JOIN technical_profile tp ON tp.tenant_id = m.tenant_id AND tp.user_id = m.user_id
                        WHERE m.tenant_id = :tid AND m.role IN ('student', 'owner')
                        ORDER BY u.display_name
                        """
                    ),
                    {"tid": str(tenant_id)},
                )
            ).mappings().all()

        students: list[dict[str, Any]] = []
        alerts: list[dict[str, Any]] = []
        adherences: list[float] = []
        for r in rows:
            goal = max(1, int(r["weekly_goal"]))
            sess_7d = int(r["sessions_7d"] or 0)
            adh = min(100.0, round(sess_7d * 100.0 / goal, 1))
            adherences.append(adh)
            sem = str(r["latest_semaphore"] or "green")
            if r["progression_frozen"]:
                sem = "red"
            elif r["pain_restricted"] and sem == "green":
                sem = "amber"
            students.append(
                {
                    "student_id": str(r["student_id"]),
                    "display_name": r["display_name"],
                    "routine_title": r["routine_title"] or "Sin rutina asignada",
                    "adherence_7d_pct": adh,
                    "sessions_7d": sess_7d,
                    "weekly_goal": goal,
                    "trend": "+3%" if sess_7d >= goal else ("estable" if sess_7d > 0 else "sin sesiones"),
                    "pain_semaphore": sem,
                }
            )
            if sem in ("amber", "red"):
                alerts.append(
                    {
                        "severity": "health",
                        "kind": f"semaphore_{sem}",
                        "student_id": str(r["student_id"]),
                        "student_name": r["display_name"],
                        "message": "Alerta de cuidado físico activa (semáforo sin dato clínico crudo — Ley 25.326).",
                    }
                )
            elif adh < 50.0:
                alerts.append(
                    {
                        "severity": "adherence",
                        "kind": "low_weekly_adherence",
                        "student_id": str(r["student_id"]),
                        "student_name": r["display_name"],
                        "message": f"Adherencia semanal en {adh}% ({sess_7d}/{goal} sesiones).",
                    }
                )
        avg_adh = round(sum(adherences) / len(adherences), 1) if adherences else 0.0
        return {"average_adherence_pct": avg_adh, "alerts": alerts, "students": students}

    # ------------------------------------------------------------------
    # ADMIN: AI RUNTIME CONFIG, OLLAMA LOCK, MODELS, CIRCUIT BREAKER, RATE LIMIT, FINOPS, AUDIT
    # ------------------------------------------------------------------
    async def get_ai_runtime_config(self) -> dict[str, Any]:
        async with self._db.platform_session() as s:
            await s.execute(text("INSERT INTO ai_runtime_config (id) VALUES (1) ON CONFLICT (id) DO NOTHING"))
            row = (await s.execute(text("SELECT * FROM ai_runtime_config WHERE id = 1"))).mappings().one()
            return dict(row)

    async def update_ai_runtime_config(
        self, updates: dict[str, Any], updated_by: str
    ) -> dict[str, Any]:
        allowed = {
            "execution_mode",
            "active_ollama_model",
            "gemini_primary_model",
            "gemini_fallback_model",
            "kill_switch_active",
            "kill_switch_reason",
            "degradation_override",
            "monthly_budget_usd",
            "daily_budget_usd",
        }
        sets = ["updated_by = :uby", "updated_at = now()"]
        params: dict[str, Any] = {"uby": updated_by[:120]}
        for k, v in updates.items():
            if k in allowed:
                sets.append(f"{k} = :{k}")
                params[k] = v
        async with self._db.platform_session() as s:
            await s.execute(text("INSERT INTO ai_runtime_config (id) VALUES (1) ON CONFLICT (id) DO NOTHING"))
            res = await s.execute(
                text(f"UPDATE ai_runtime_config SET {', '.join(sets)} WHERE id = 1 RETURNING *"),
                params,
            )
            return dict(res.mappings().one())

    async def acquire_ollama_pull_lock(self, model: str) -> tuple[bool, str | None]:
        async with self._db.platform_session() as s:
            await s.execute(text("INSERT INTO ai_runtime_config (id) VALUES (1) ON CONFLICT (id) DO NOTHING"))
            res = await s.execute(
                text(
                    """
                    UPDATE ai_runtime_config
                    SET ollama_pull_lock_model = :m, ollama_pull_started_at = now()
                    WHERE id = 1
                      AND (ollama_pull_lock_model IS NULL
                           OR ollama_pull_started_at < now() - interval '30 minutes')
                    RETURNING ollama_pull_lock_model
                    """
                ),
                {"m": model},
            )
            if res.scalar():
                return True, model
            holder = (
                await s.execute(text("SELECT ollama_pull_lock_model FROM ai_runtime_config WHERE id = 1"))
            ).scalar()
            return False, str(holder) if holder else None

    async def release_ollama_pull_lock(self, model: str) -> None:
        async with self._db.platform_session() as s:
            await s.execute(
                text(
                    """
                    UPDATE ai_runtime_config
                    SET ollama_pull_lock_model = NULL, ollama_pull_started_at = NULL
                    WHERE id = 1 AND (ollama_pull_lock_model = :m OR ollama_pull_lock_model IS NULL)
                    """
                ),
                {"m": model},
            )

    # ------------------------------------------------------------------
    # H12 ENCRYPTED AI PROVIDER SECRETS (WRITE-ONLY VAULT)
    # ------------------------------------------------------------------
    async def upsert_provider_secret(
        self,
        *,
        provider: str,
        ciphertext: str,
        key_hint: str,
        actor_user_id: UUID | None,
    ) -> dict[str, Any]:
        async with self._db.platform_session() as s:
            res = await s.execute(
                text(
                    """
                    INSERT INTO ai_provider_secret (provider, ciphertext, key_hint, updated_by, updated_at)
                    VALUES (:prov, :ct, :hint, :uid, now())
                    ON CONFLICT (provider) DO UPDATE SET
                        ciphertext = EXCLUDED.ciphertext,
                        key_hint = EXCLUDED.key_hint,
                        updated_by = EXCLUDED.updated_by,
                        updated_at = now()
                    RETURNING provider, ciphertext, key_hint, updated_at
                    """
                ),
                {
                    "prov": provider,
                    "ct": ciphertext,
                    "hint": key_hint,
                    "uid": str(actor_user_id) if actor_user_id else None,
                },
            )
            r = res.mappings().one()
            return {
                "provider": r["provider"],
                "ciphertext": r["ciphertext"],
                "key_hint": r["key_hint"],
                "updated_at": _iso(r["updated_at"]),
            }

    async def get_provider_secret(self, provider: str) -> dict[str, Any] | None:
        async with self._db.platform_session() as s:
            res = await s.execute(
                text(
                    "SELECT provider, ciphertext, key_hint, updated_at FROM ai_provider_secret WHERE provider = :prov LIMIT 1"
                ),
                {"prov": provider},
            )
            r = res.mappings().first()
            if not r:
                return None
            return {
                "provider": r["provider"],
                "ciphertext": r["ciphertext"],
                "key_hint": r["key_hint"],
                "updated_at": _iso(r["updated_at"]),
            }

    async def delete_provider_secret(self, provider: str) -> bool:
        async with self._db.platform_session() as s:
            res = await s.execute(
                text("DELETE FROM ai_provider_secret WHERE provider = :prov RETURNING provider"),
                {"prov": provider},
            )
            return res.scalar() is not None

    async def reset_provider_circuit_breakers(self, provider_prefix: str) -> None:
        async with self._db.platform_session() as s:
            await s.execute(
                text(
                    """
                    UPDATE circuit_breaker_state
                    SET state = 'closed', consecutive_failures = 0, failed_calls_window = 0,
                        open_until = NULL, half_open_probes = 0, half_open_successes = 0, updated_at = now()
                    WHERE model_key LIKE :pref
                    """
                ),
                {"pref": f"{provider_prefix}:%"},
            )

    async def list_model_endpoints(self) -> list[dict[str, Any]]:
        async with self._db.platform_session() as s:
            rows = (
                await s.execute(text("SELECT * FROM model_endpoint ORDER BY provider, model_key"))
            ).mappings().all()
            return [
                {
                    "model_key": r["model_key"],
                    "provider": r["provider"],
                    "base_model": r["base_model"],
                    "lora_adapter": r["lora_adapter"],
                    "weights_uri": r["weights_uri"],
                    "weights_sha256": r["weights_sha256"],
                    "license": r["license"],
                    "status": r["status"],
                    "canary_pct": int(r["canary_pct"]),
                    "capabilities": r["capabilities"] or {},
                    "pricing": r["pricing"] or {},
                    "eval_scores": r["eval_scores"] or {},
                    "updated_at": _iso(r["updated_at"]),
                }
                for r in rows
            ]

    async def ensure_model_endpoint(
        self,
        *,
        model_key: str,
        provider: str,
        base_model: str,
        license_name: str = "proprietary",
        status: str = "active",
    ) -> None:
        async with self._db.platform_session() as s:
            await s.execute(
                text(
                    """
                    INSERT INTO model_endpoint (model_key, provider, base_model, license, status, canary_pct)
                    VALUES (:mk, :prov, :bm, :lic, :st, 100)
                    ON CONFLICT (model_key) DO NOTHING
                    """
                ),
                {"mk": model_key, "prov": provider, "bm": base_model, "lic": license_name, "st": status},
            )

    async def create_model_endpoint(self, payload: dict[str, Any]) -> dict[str, Any]:
        async with self._db.platform_session() as s:
            res = await s.execute(
                text(
                    """
                    INSERT INTO model_endpoint
                        (model_key, provider, base_model, lora_adapter, weights_uri, weights_sha256,
                         license, status, canary_pct, capabilities, pricing)
                    VALUES
                        (:mk, :prov, :bm, :lora, :wuri, :wsha, :lic, 'shadow', 0,
                         CAST(:cap AS jsonb), CAST(:price AS jsonb))
                    ON CONFLICT (model_key) DO UPDATE SET updated_at = now()
                    RETURNING *
                    """
                ),
                {
                    "mk": payload["model_key"],
                    "prov": payload["provider"],
                    "bm": payload["base_model"],
                    "lora": payload.get("lora_adapter"),
                    "wuri": payload.get("weights_uri"),
                    "wsha": payload.get("weights_sha256"),
                    "lic": payload["license"],
                    "cap": json.dumps(payload.get("capabilities") or {"structured_output": True, "embed": False}),
                    "price": json.dumps(payload.get("pricing") or {"input_per_mtok": 0.0, "output_per_mtok": 0.0}),
                },
            )
            r = dict(res.mappings().one())
            r["updated_at"] = _iso(r["updated_at"])
            return r

    async def promote_model_endpoint(
        self, model_key: str, target_status: str, canary_pct: int
    ) -> dict[str, Any] | None:
        async with self._db.platform_session() as s:
            res = await s.execute(
                text(
                    """
                    UPDATE model_endpoint
                    SET status = :st, canary_pct = :cp, updated_at = now()
                    WHERE model_key = :mk
                    RETURNING *
                    """
                ),
                {"st": target_status, "cp": canary_pct, "mk": model_key},
            )
            row = res.mappings().first()
            if not row:
                return None
            r = dict(row)
            r["updated_at"] = _iso(r["updated_at"])
            return r

    async def get_circuit_breaker(self, model_key: str) -> dict[str, Any] | None:
        async with self._db.platform_session() as s:
            row = (
                await s.execute(
                    text("SELECT * FROM circuit_breaker_state WHERE model_key = :mk LIMIT 1"),
                    {"mk": model_key},
                )
            ).mappings().first()
            return dict(row) if row else None

    async def upsert_circuit_breaker(
        self,
        *,
        model_key: str,
        state: str,
        total_calls_window: int,
        failed_calls_window: int,
        consecutive_failures: int,
        open_until: datetime | None,
        open_backoff_s: int,
        half_open_probes: int,
        half_open_successes: int,
    ) -> None:
        async with self._db.platform_session() as s:
            await s.execute(
                text(
                    """
                    INSERT INTO circuit_breaker_state
                        (model_key, state, total_calls_window, failed_calls_window, consecutive_failures,
                         open_until, open_backoff_s, half_open_probes, half_open_successes, updated_at)
                    VALUES (:mk, :st, :tc, :fc, :cf, :ou, :ob, :hop, :hos, now())
                    ON CONFLICT (model_key) DO UPDATE SET
                        state = EXCLUDED.state,
                        total_calls_window = EXCLUDED.total_calls_window,
                        failed_calls_window = EXCLUDED.failed_calls_window,
                        consecutive_failures = EXCLUDED.consecutive_failures,
                        open_until = EXCLUDED.open_until,
                        open_backoff_s = EXCLUDED.open_backoff_s,
                        half_open_probes = EXCLUDED.half_open_probes,
                        half_open_successes = EXCLUDED.half_open_successes,
                        updated_at = now()
                    """
                ),
                {
                    "mk": model_key,
                    "st": state,
                    "tc": total_calls_window,
                    "fc": failed_calls_window,
                    "cf": consecutive_failures,
                    "ou": open_until,
                    "ob": open_backoff_s,
                    "hop": half_open_probes,
                    "hos": half_open_successes,
                },
            )

    async def hit_rate_limit(
        self, *, bucket_key: str, tenant_id: UUID | None, limit: int, window_seconds: int
    ) -> tuple[int, int]:
        now = datetime.now(timezone.utc)
        expires = now + timedelta(seconds=window_seconds)
        async with self._db.platform_session() as s:
            res = await s.execute(
                text(
                    """
                    INSERT INTO rate_limit_bucket (bucket_key, tenant_id, window_start, hit_count, expires_at)
                    VALUES (:bk, :tid, :ws, 1, :exp)
                    ON CONFLICT (bucket_key) DO UPDATE SET
                        window_start = CASE WHEN rate_limit_bucket.expires_at <= :ws THEN :ws ELSE rate_limit_bucket.window_start END,
                        hit_count = CASE WHEN rate_limit_bucket.expires_at <= :ws THEN 1 ELSE rate_limit_bucket.hit_count + 1 END,
                        expires_at = CASE WHEN rate_limit_bucket.expires_at <= :ws THEN :exp ELSE rate_limit_bucket.expires_at END
                    RETURNING hit_count, expires_at
                    """
                ),
                {"bk": bucket_key, "tid": str(tenant_id) if tenant_id else None, "ws": now, "exp": expires},
            )
            row = res.mappings().one()
            retry_after = max(1, int((row["expires_at"] - now).total_seconds()))
            return int(row["hit_count"]), retry_after

    async def reserve_cost(
        self,
        *,
        tenant_id: UUID,
        job_id: UUID | None,
        function: str,
        model_key: str,
        estimated_usd: float,
        global_monthly_budget: float,
        global_daily_budget: float,
    ) -> tuple[UUID | None, bool, str | None]:
        async with self._db.platform_session() as s:
            # Check tenant budget
            t_budget = float(
                (await s.execute(text("SELECT ai_budget_usd_month FROM tenant WHERE id = :tid"), {"tid": str(tenant_id)})).scalar()
                or 0.0
            )
            t_spend = float(
                (
                    await s.execute(
                        text(
                            """
                            SELECT COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_usd WHEN status='settled' THEN settled_usd ELSE 0 END), 0)
                            FROM ai_cost_ledger
                            WHERE tenant_id = :tid AND created_at >= date_trunc('month', now())
                            """
                        ),
                        {"tid": str(tenant_id)},
                    )
                ).scalar()
                or 0.0
            )
            if t_budget > 0 and t_spend + estimated_usd > t_budget:
                return None, False, "tenant_budget_exceeded"

            g_month = float(
                (
                    await s.execute(
                        text(
                            """
                            SELECT COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_usd WHEN status='settled' THEN settled_usd ELSE 0 END), 0)
                            FROM ai_cost_ledger WHERE created_at >= date_trunc('month', now())
                            """
                        )
                    )
                ).scalar()
                or 0.0
            )
            if global_monthly_budget >= 0 and g_month + estimated_usd > global_monthly_budget:
                return None, False, "global_monthly_budget_exceeded"

            g_day = float(
                (
                    await s.execute(
                        text(
                            """
                            SELECT COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_usd WHEN status='settled' THEN settled_usd ELSE 0 END), 0)
                            FROM ai_cost_ledger WHERE created_at >= date_trunc('day', now())
                            """
                        )
                    )
                ).scalar()
                or 0.0
            )
            if global_daily_budget >= 0 and g_day + estimated_usd > global_daily_budget:
                return None, False, "global_daily_budget_exceeded"

            lid = uuid.uuid4()
            await s.execute(
                text(
                    """
                    INSERT INTO ai_cost_ledger (id, tenant_id, job_id, function, model_key, status, reserved_usd)
                    VALUES (:id, :tid, :jid, :fn, :mk, 'reserved', :usd)
                    """
                ),
                {
                    "id": str(lid),
                    "tid": str(tenant_id),
                    "jid": str(job_id) if job_id else None,
                    "fn": function,
                    "mk": model_key,
                    "usd": estimated_usd,
                },
            )
            return lid, True, None

    async def settle_cost(
        self, ledger_id: UUID, *, settled_usd: float, tokens_in: int, tokens_out: int
    ) -> None:
        async with self._db.platform_session() as s:
            await s.execute(
                text(
                    """
                    UPDATE ai_cost_ledger
                    SET status = 'settled', settled_usd = :usd, tokens_in = :tin,
                        tokens_out = :tout, settled_at = now()
                    WHERE id = :id
                    """
                ),
                {"usd": settled_usd, "tin": tokens_in, "tout": tokens_out, "id": str(ledger_id)},
            )

    async def release_cost(self, ledger_id: UUID) -> None:
        async with self._db.platform_session() as s:
            await s.execute(
                text("UPDATE ai_cost_ledger SET status = 'released', settled_usd = 0, settled_at = now() WHERE id = :id"),
                {"id": str(ledger_id)},
            )

    async def record_zero_cost(
        self,
        *,
        tenant_id: UUID,
        job_id: UUID | None,
        function: str,
        model_key: str,
        tokens_in: int,
        tokens_out: int,
    ) -> None:
        async with self._db.platform_session() as s:
            await s.execute(
                text(
                    """
                    INSERT INTO ai_cost_ledger
                        (id, tenant_id, job_id, function, model_key, status, reserved_usd, settled_usd, tokens_in, tokens_out, settled_at)
                    VALUES (:id, :tid, :jid, :fn, :mk, 'settled', 0, 0, :tin, :tout, now())
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "tid": str(tenant_id),
                    "jid": str(job_id) if job_id else None,
                    "fn": function,
                    "mk": model_key,
                    "tin": tokens_in,
                    "tout": tokens_out,
                },
            )

    async def get_telemetry_snapshot(self) -> dict[str, Any]:
        cfg = await self.get_ai_runtime_config()
        async with self._db.platform_session() as s:
            spend_month = float(
                (
                    await s.execute(
                        text(
                            "SELECT COALESCE(SUM(settled_usd), 0) FROM ai_cost_ledger WHERE status='settled' AND created_at >= date_trunc('month', now())"
                        )
                    )
                ).scalar()
                or 0.0
            )
            spend_day = float(
                (
                    await s.execute(
                        text(
                            "SELECT COALESCE(SUM(settled_usd), 0) FROM ai_cost_ledger WHERE status='settled' AND created_at >= date_trunc('day', now())"
                        )
                    )
                ).scalar()
                or 0.0
            )
            job_stats = (
                await s.execute(
                    text(
                        """
                        SELECT count(*) AS total,
                               count(*) FILTER (WHERE degraded = true) AS degraded_cnt,
                               COALESCE(percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms), 0) AS p95
                        FROM ai_job
                        WHERE created_at >= date_trunc('month', now())
                        """
                    )
                )
            ).mappings().one()
            breakers = (
                await s.execute(
                    text("SELECT model_key, state, consecutive_failures, open_until FROM circuit_breaker_state ORDER BY model_key")
                )
            ).mappings().all()
            recent = (
                await s.execute(text("SELECT * FROM ai_job ORDER BY created_at DESC LIMIT 25"))
            ).mappings().all()

        total_calls = int(job_stats["total"] or 0)
        degraded_cnt = int(job_stats["degraded_cnt"] or 0)
        fallback_rate = round((degraded_cnt * 100.0 / total_calls), 2) if total_calls > 0 else 0.0
        return {
            "spend_month_usd": round(spend_month, 6),
            "spend_day_usd": round(spend_day, 6),
            "monthly_budget_usd": float(cfg["monthly_budget_usd"]),
            "daily_budget_usd": float(cfg["daily_budget_usd"]),
            "total_calls_month": total_calls,
            "fallback_rate_pct": fallback_rate,
            "p95_latency_ms": int(round(float(job_stats["p95"] or 0))),
            "breakers": [
                {
                    "model_key": b["model_key"],
                    "state": b["state"],
                    "consecutive_failures": int(b["consecutive_failures"]),
                    "open_until": _iso(b["open_until"]),
                }
                for b in breakers
            ],
            "recent_jobs": [_row_to_job_status(dict(r)) for r in recent],
        }

    async def append_audit_log(
        self,
        *,
        tenant_id: UUID | None,
        actor_user_id: UUID | None,
        action: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        async with self._db.platform_session() as s:
            last = (
                await s.execute(text("SELECT entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1"))
            ).scalar()
            prev_hash = str(last) if last else GENESIS_PREV_HASH
            safe_payload, entry_hash = compute_audit_entry_hash(
                prev_hash=prev_hash,
                tenant_id=tenant_id,
                actor_user_id=actor_user_id,
                action=action,
                payload=payload,
            )
            res = await s.execute(
                text(
                    """
                    INSERT INTO audit_log (tenant_id, actor_user_id, action, payload, prev_hash, entry_hash)
                    VALUES (:tid, :uid, :act, CAST(:pay AS jsonb), :ph, :eh)
                    RETURNING seq, created_at
                    """
                ),
                {
                    "tid": str(tenant_id) if tenant_id else None,
                    "uid": str(actor_user_id) if actor_user_id else None,
                    "act": action,
                    "pay": json.dumps(safe_payload),
                    "ph": prev_hash,
                    "eh": entry_hash,
                },
            )
            row = res.mappings().one()
            return {
                "seq": int(row["seq"]),
                "action": action,
                "actor_user_id": str(actor_user_id) if actor_user_id else None,
                "payload": safe_payload,
                "prev_hash": prev_hash,
                "entry_hash": entry_hash,
                "created_at": _iso(row["created_at"]),
            }

    async def list_audit_log(self, limit: int = 50) -> dict[str, Any]:
        async with self._db.platform_session() as s:
            all_asc = (
                await s.execute(
                    text("SELECT seq, tenant_id, actor_user_id, action, payload, prev_hash, entry_hash, created_at FROM audit_log ORDER BY seq ASC")
                )
            ).mappings().all()
        entries_asc = [dict(r) for r in all_asc]
        chain_valid = verify_audit_chain(entries_asc)
        recent = list(reversed(entries_asc[-limit:]))
        return {
            "chain_valid": chain_valid,
            "items": [
                {
                    "seq": int(r["seq"]),
                    "action": r["action"],
                    "actor_user_id": str(r["actor_user_id"]) if r["actor_user_id"] else None,
                    "payload": r["payload"] or {},
                    "prev_hash": r["prev_hash"],
                    "entry_hash": r["entry_hash"],
                    "created_at": _iso(r["created_at"]),
                }
                for r in recent
            ],
        }
