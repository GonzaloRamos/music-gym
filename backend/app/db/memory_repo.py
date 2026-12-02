"""In-memory RLS-simulating repository strictly for isolated unit tests (parity with PostgresRepository)."""

from __future__ import annotations

import copy
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from app.core.config import Settings, get_settings
from app.db.seed_data import (
    DEFAULT_CLEAN_NPS,
    DEMO_TENANTS,
    DEMO_USERS,
    SEED_MODEL_ENDPOINTS,
    TENANT_A_ID,
    TENANT_B_ID,
    USER_ADMIN_ID,
    USER_LAURA_ID,
    USER_LUCIA_ID,
    USER_TOMAS_ID,
    deterministic_uuid,
    seed_password_hash_for_user,
)
from app.engine_bridge import (
    ENGINE_VERSION,
    PRESET_ROUTINE_SPECS,
    build_template_routine,
    get_seed_catalog_exercises,
    nps_from_bpm,
)
from app.security.audit import GENESIS_PREV_HASH, compute_audit_entry_hash, verify_audit_chain


def _iso(dt: Any) -> str | None:
    if dt is None:
        return None
    if isinstance(dt, datetime):
        return dt.astimezone(timezone.utc).isoformat()
    if isinstance(dt, date):
        return dt.isoformat()
    return str(dt)


class MemoryRepository:
    """Thread-safe async in-memory store mirroring PostgreSQL RLS isolation semantics for pytest."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self.tenants: dict[UUID, dict[str, Any]] = {}
        self.users: dict[UUID, dict[str, Any]] = {}
        self.memberships: dict[tuple[UUID, UUID], dict[str, Any]] = {}
        self.profiles: dict[tuple[UUID, UUID], dict[str, Any]] = {}
        self.exercises: dict[UUID, dict[str, Any]] = {}
        self.mei_pieces: dict[tuple[UUID, str], dict[str, Any]] = {}
        self.routines: dict[UUID, dict[str, Any]] = {}
        self.routine_versions: dict[UUID, dict[str, Any]] = {}
        self.assignments: dict[UUID, dict[str, Any]] = {}
        self.sessions: dict[UUID, dict[str, Any]] = {}
        self.round_results: dict[UUID, dict[str, Any]] = {}
        self.ai_jobs: dict[UUID, dict[str, Any]] = {}
        self.cost_ledger: dict[UUID, dict[str, Any]] = {}
        self.model_endpoints: dict[str, dict[str, Any]] = {}
        self.circuit_breakers: dict[str, dict[str, Any]] = {}
        self.rate_buckets: dict[str, dict[str, Any]] = {}
        self.runtime_cache: dict[tuple[UUID, str], tuple[dict[str, Any], datetime]] = {}
        self.provider_secrets: dict[str, dict[str, Any]] = {}
        self.audit_log: list[dict[str, Any]] = []
        self.ai_runtime_config: dict[str, Any] = {
            "execution_mode": self._settings.ai_execution_mode,
            "active_ollama_model": self._settings.ollama_default_model,
            "gemini_primary_model": self._settings.gemini_primary_model,
            "gemini_fallback_model": self._settings.gemini_fallback_model,
            "kill_switch_active": False,
            "kill_switch_reason": None,
            "degradation_override": "auto",
            "monthly_budget_usd": self._settings.monthly_ai_budget_usd,
            "daily_budget_usd": self._settings.daily_ai_budget_usd,
            "ollama_pull_lock_model": None,
            "ollama_pull_started_at": None,
            "updated_by": "system-init",
            "updated_at": datetime.now(timezone.utc),
        }
        self._seed()

    def _seed(self) -> None:
        now = datetime.now(timezone.utc)
        for t in DEMO_TENANTS:
            self.tenants[t["id"]] = dict(t)

        for u in DEMO_USERS:
            pw_hash = seed_password_hash_for_user(u["email"])
            self.users[u["id"]] = {
                "id": u["id"],
                "oidc_subject": u["oidc_subject"],
                "email": u["email"],
                "display_name": u["display_name"],
                "password_hash": pw_hash,
                "locale": u["locale"],
                "note_naming": u["note_naming"],
            }
            self.memberships[(u["tenant_id"], u["id"])] = {
                "tenant_id": u["tenant_id"],
                "user_id": u["id"],
                "role": u["role"],
            }
            self.profiles[(u["tenant_id"], u["id"])] = {
                "instrument": u["instrument"],
                "tuning": u["tuning"],
                "scale_mm": 864 if u["instrument"] == "bass_4" else 648,
                "frets": 22,
                "level": u["level"],
                "max_span_mm": {"beginner": 100, "intermediate": 110, "advanced": 125}[u["level"]],
                "laterality": "right",
                "minutes_per_day": u["minutes_per_day"],
                "weekly_goal_sessions": u["weekly_goal_sessions"],
                "clean_nps_by_technique": dict(DEFAULT_CLEAN_NPS),
                "pain_restricted": False,
                "progression_frozen": False,
                "pain_events_7d": 0,
                "pain_share_consent": False,
            }

        catalog_list: list[dict[str, Any]] = []
        for ex in get_seed_catalog_exercises():
            ex_id = deterministic_uuid(f"exercise:{ex['template_id']}:v{ex['version']}")
            rec = {"id": str(ex_id), "tenant_id": None, **ex}
            self.exercises[ex_id] = rec
            catalog_list.append(rec)

        for me in SEED_MODEL_ENDPOINTS:
            self.model_endpoints[me["model_key"]] = {
                "lora_adapter": None,
                "weights_uri": None,
                "weights_sha256": None,
                "updated_at": now,
                **me,
            }

        # Seed 8 presets for Tenant A (Laura) and Tenant B (Tomás)
        tenant_owners = [
            (TENANT_A_ID, USER_LAURA_ID),
            (TENANT_B_ID, USER_TOMAS_ID),
        ]
        first_tenant_a_vid: UUID | None = None
        for tid, owner_id in tenant_owners:
            prof = self.profiles[(tid, owner_id)]
            for preset in PRESET_ROUTINE_SPECS:
                resolved = build_template_routine(
                    constraints={"total_minutes": preset["minutes"]},
                    profile=prof,
                    catalog_exercises=catalog_list,
                    slug=preset["slug"],
                )
                rid = deterministic_uuid(f"routine:{tid}:{preset['slug']}")
                vid = deterministic_uuid(f"rv:{tid}:{preset['slug']}:v1")
                if tid == TENANT_A_ID and first_tenant_a_vid is None:
                    first_tenant_a_vid = vid
                etag = f'W/"{rid}:v1:{resolved.content_hash[7:19]}"'
                self.mei_pieces[(tid, resolved.content_hash)] = {
                    "tenant_id": tid,
                    "content_hash": resolved.content_hash,
                    "mei_xml": resolved.mei_xml,
                    "manifest": resolved.manifest,
                    "engine_version": ENGINE_VERSION,
                }
                self.routines[rid] = {
                    "id": rid,
                    "tenant_id": tid,
                    "owner_id": owner_id,
                    "slug": preset["slug"],
                    "title": preset["title"],
                    "description": preset["description"],
                    "is_catalog_preset": True,
                    "active_version_id": vid,
                    "updated_at": now,
                }
                self.routine_versions[vid] = {
                    "id": vid,
                    "tenant_id": tid,
                    "routine_id": rid,
                    "version": 1,
                    "parent_version_id": None,
                    "etag": etag,
                    "dsl": resolved.dsl,
                    "content_hash": resolved.content_hash,
                    "source": "template",
                    "degraded": False,
                    "degraded_reason": None,
                    "diff": None,
                    "rationale": None,
                    "created_by": owner_id,
                    "created_at": now,
                }

        if first_tenant_a_vid:
            aid = deterministic_uuid("assignment:laura:lucia:1")
            self.assignments[aid] = {
                "id": aid,
                "tenant_id": TENANT_A_ID,
                "routine_version_id": first_tenant_a_vid,
                "teacher_id": USER_LAURA_ID,
                "student_id": USER_LUCIA_ID,
                "due_date": None,
                "notes": "Foco en limpieza en etapa lenta antes de subir velocidad.",
                "created_at": now,
            }

        # Seed genesis audit entry
        safe_pay, h = compute_audit_entry_hash(
            prev_hash=GENESIS_PREV_HASH,
            tenant_id=None,
            actor_user_id=USER_ADMIN_ID,
            action="system.seed",
            payload={"version": "1.0.0"},
        )
        self.audit_log.append(
            {
                "seq": 1,
                "tenant_id": None,
                "actor_user_id": str(USER_ADMIN_ID),
                "action": "system.seed",
                "payload": safe_pay,
                "prev_hash": GENESIS_PREV_HASH,
                "entry_hash": h,
                "created_at": now,
            }
        )

    async def ping(self) -> bool:
        return True

    async def list_demo_personas(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for (tid, uid), mem in self.memberships.items():
            u = self.users[uid]
            t = self.tenants[tid]
            out.append(
                {
                    "user_id": str(uid),
                    "tenant_id": str(tid),
                    "tenant_name": t["name"],
                    "email": u["email"],
                    "display_name": u["display_name"],
                    "role": mem["role"],
                    "plan": t["plan"],
                }
            )
        return sorted(out, key=lambda x: x["user_id"])

    async def get_user_by_identifier(self, identifier: str) -> dict[str, Any] | None:
        ident = identifier.strip().lower()
        if not ident:
            return None
        fallback_match: dict[str, Any] | None = None
        for (tid, uid), mem in self.memberships.items():
            u = self.users[uid]
            email_l = u["email"].lower()
            username_l = email_l.split("@", 1)[0]
            if email_l == ident or username_l == ident:
                t = self.tenants[tid]
                rec = {
                    "user_id": uid,
                    "tenant_id": tid,
                    "tenant_name": t["name"],
                    "email": u["email"],
                    "display_name": u["display_name"],
                    "password_hash": u["password_hash"],
                    "locale": u["locale"],
                    "note_naming": u["note_naming"],
                    "role": mem["role"],
                    "plan": t["plan"],
                    "monthly_ai_quota": t["monthly_ai_quota"],
                }
                if email_l == ident:
                    return rec
                fallback_match = rec
        return fallback_match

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
        for existing in self.users.values():
            if existing["email"].lower() == clean_email:
                return None

        tid = uuid.uuid4()
        uid = uuid.uuid4()
        tenant_name = f"Espacio Personal {display_name}"[:120]
        tuning = "bass_4_standard" if instrument == "bass_4" else "E_standard"
        self.tenants[tid] = {
            "id": tid,
            "kind": "personal",
            "name": tenant_name,
            "plan": "free",
            "ai_budget_usd_month": 0.50,
            "monthly_ai_quota": 20,
        }
        self.users[uid] = {
            "id": uid,
            "oidc_subject": f"local|{uid.hex}",
            "email": clean_email,
            "display_name": display_name[:120],
            "password_hash": password_hash,
            "locale": "es-AR",
            "note_naming": "cde",
        }
        self.memberships[(tid, uid)] = {"tenant_id": tid, "user_id": uid, "role": "owner"}
        self.profiles[(tid, uid)] = {
            "instrument": instrument,
            "tuning": tuning,
            "scale_mm": 864 if instrument == "bass_4" else 648,
            "frets": 22,
            "level": level,
            "max_span_mm": {"beginner": 100, "intermediate": 110, "advanced": 125}.get(level, 110),
            "laterality": "right",
            "minutes_per_day": 30,
            "weekly_goal_sessions": 3,
            "clean_nps_by_technique": dict(DEFAULT_CLEAN_NPS),
            "pain_restricted": False,
            "progression_frozen": False,
            "pain_events_7d": 0,
            "pain_share_consent": False,
        }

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
        mem = self.memberships.get((tenant_id, user_id))
        if not mem:
            return None
        u = self.users[user_id]
        t = self.tenants[tenant_id]
        used, limit = await self.get_tenant_ai_quota(tenant_id)
        return {
            "user_id": str(user_id),
            "tenant_id": str(tenant_id),
            "tenant_name": t["name"],
            "email": u["email"],
            "display_name": u["display_name"],
            "role": mem["role"],
            "plan": t["plan"],
            "locale": u["locale"],
            "note_naming": u["note_naming"],
            "ai_quota_used": used,
            "ai_quota_limit": limit,
        }

    async def get_tenant_ai_quota(self, tenant_id: UUID) -> tuple[int, int]:
        t = self.tenants.get(tenant_id)
        limit = int(t["monthly_ai_quota"]) if t else 13
        used = sum(
            1
            for j in self.ai_jobs.values()
            if j["tenant_id"] == tenant_id
            and j["status"] in ("succeeded", "degraded", "running", "queued")
            and j.get("source") != "template"
        )
        return used, limit

    async def get_technical_profile(self, tenant_id: UUID, user_id: UUID) -> dict[str, Any]:
        key = (tenant_id, user_id)
        if key not in self.profiles:
            self.profiles[key] = {
                "instrument": "guitar_6",
                "tuning": "E_standard",
                "scale_mm": 648,
                "frets": 22,
                "level": "intermediate",
                "max_span_mm": 110,
                "laterality": "right",
                "minutes_per_day": 30,
                "weekly_goal_sessions": 3,
                "clean_nps_by_technique": dict(DEFAULT_CLEAN_NPS),
                "pain_restricted": False,
                "progression_frozen": False,
                "pain_events_7d": 0,
                "pain_share_consent": False,
            }
        return copy.deepcopy(self.profiles[key])

    async def update_technical_profile(
        self, tenant_id: UUID, user_id: UUID, updates: dict[str, Any]
    ) -> dict[str, Any]:
        prof = await self.get_technical_profile(tenant_id, user_id)
        if updates.get("note_naming") and user_id in self.users:
            self.users[user_id]["note_naming"] = updates["note_naming"]
        for k in ("instrument", "tuning", "level", "minutes_per_day", "weekly_goal_sessions", "pain_share_consent"):
            if k in updates and updates[k] is not None:
                prof[k] = updates[k]
        if updates.get("instrument") == "bass_4":
            prof["scale_mm"] = 864
            if "tuning" not in updates:
                prof["tuning"] = "bass_4_standard"
        elif updates.get("instrument") == "guitar_6":
            prof["scale_mm"] = 648
        if updates.get("level") in ("beginner", "intermediate", "advanced"):
            prof["max_span_mm"] = {"beginner": 100, "intermediate": 110, "advanced": 125}[updates["level"]]
        self.profiles[(tenant_id, user_id)] = prof
        return copy.deepcopy(prof)

    async def commit_calibration(
        self, tenant_id: UUID, user_id: UUID, technique: str, clean_nps: float
    ) -> dict[str, Any]:
        prof = await self.get_technical_profile(tenant_id, user_id)
        prof["clean_nps_by_technique"][technique] = clean_nps
        self.profiles[(tenant_id, user_id)] = prof
        return dict(prof["clean_nps_by_technique"])

    async def update_profile_pain_state(
        self,
        tenant_id: UUID,
        user_id: UUID,
        *,
        pain_restricted: bool,
        progression_frozen: bool,
        increment_pain_events: bool = False,
    ) -> None:
        prof = await self.get_technical_profile(tenant_id, user_id)
        prof["pain_restricted"] = pain_restricted
        prof["progression_frozen"] = progression_frozen
        if increment_pain_events:
            prof["pain_events_7d"] = int(prof.get("pain_events_7d", 0)) + 1
        self.profiles[(tenant_id, user_id)] = prof

    async def list_exercises(
        self,
        tenant_id: UUID,
        *,
        instrument: str | None = None,
        technique: str | None = None,
        phase: str | None = None,
        level: str | None = None,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for ex in self.exercises.values():
            if ex["tenant_id"] is not None and ex["tenant_id"] != tenant_id:
                continue
            if instrument and ex["instrument"] != instrument:
                continue
            if technique and ex["technique"] != technique:
                continue
            if phase and ex["phase_default"] != phase:
                continue
            if level and ex["level"] != level:
                continue
            out.append(copy.deepcopy(ex))
        return sorted(out, key=lambda x: (x["phase_default"], x["technique"], x["label"]))

    async def search_exercises(
        self,
        tenant_id: UUID,
        *,
        query: str,
        instrument: str | None = None,
        level: str | None = None,
        limit: int = 20,
    ) -> tuple[str, list[dict[str, Any]]]:
        all_ex = await self.list_exercises(tenant_id, instrument=instrument, level=level)
        tokens = [t.lower() for t in query.split() if t.strip()]
        scored: list[tuple[int, dict[str, Any]]] = []
        for ex in all_ex:
            hay = f"{ex['label']} {ex['technique']} {ex['template_id']}".lower()
            score = sum(1 for tok in tokens if tok in hay)
            if score > 0:
                scored.append((score, ex))
        scored.sort(key=lambda x: (-x[0], x[1]["label"]))
        return "fulltext_fallback", [
            {k: v for k, v in ex.items() if k not in ("tenant_id", "theory_spec")}
            for _, ex in scored[:limit]
        ]

    async def list_routines(self, tenant_id: UUID) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for r in self.routines.values():
            if r["tenant_id"] != tenant_id:
                continue
            rv = self.routine_versions[r["active_version_id"]]
            dsl = rv["dsl"]
            inst_val = dsl.get("instrument", "guitar_6")
            inst_str = inst_val.get("type", "guitar_6") if isinstance(inst_val, dict) else str(inst_val)
            tot_s = int(dsl.get("total_seconds") or dsl.get("target_s") or 1800)
            out.append(
                {
                    "id": str(r["id"]),
                    "slug": r["slug"],
                    "title": r["title"],
                    "version": rv["version"],
                    "total_seconds": tot_s,
                    "key": str(dsl.get("key", "A")),
                    "instrument": inst_str,
                    "source": rv["source"],
                    "degraded": bool(rv["degraded"]),
                    "is_catalog_preset": bool(r["is_catalog_preset"]),
                    "updated_at": _iso(r["updated_at"]),
                }
            )
        return sorted(out, key=lambda x: (not x["is_catalog_preset"], x["title"]))

    async def get_routine_detail(self, tenant_id: UUID, routine_id: UUID) -> dict[str, Any] | None:
        r = self.routines.get(routine_id)
        if not r or r["tenant_id"] != tenant_id:
            return None
        rv = self.routine_versions[r["active_version_id"]]
        mp = self.mei_pieces[(tenant_id, rv["content_hash"])]
        return {
            "id": str(r["id"]),
            "version_id": str(rv["id"]),
            "version": rv["version"],
            "etag": rv["etag"],
            "title": r["title"],
            "source": rv["source"],
            "degraded": bool(rv["degraded"]),
            "degraded_reason": rv["degraded_reason"],
            "rationale": rv["rationale"],
            "content_hash": rv["content_hash"],
            "score_url": f"/v1/routines/{r['id']}/score",
            "dsl": copy.deepcopy(rv["dsl"]),
            "manifest": copy.deepcopy(mp["manifest"]),
        }

    async def get_routine_score(self, tenant_id: UUID, routine_id: UUID) -> tuple[str, str] | None:
        r = self.routines.get(routine_id)
        if not r or r["tenant_id"] != tenant_id:
            return None
        rv = self.routine_versions[r["active_version_id"]]
        mp = self.mei_pieces[(tenant_id, rv["content_hash"])]
        return rv["content_hash"], mp["mei_xml"]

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
        now = datetime.now(timezone.utc)
        self.mei_pieces[(tenant_id, content_hash)] = {
            "tenant_id": tenant_id,
            "content_hash": content_hash,
            "mei_xml": mei_xml,
            "manifest": copy.deepcopy(manifest),
            "engine_version": ENGINE_VERSION,
        }
        self.routines[rid] = {
            "id": rid,
            "tenant_id": tenant_id,
            "owner_id": owner_id,
            "slug": slug,
            "title": title[:120],
            "description": description,
            "is_catalog_preset": is_catalog_preset,
            "active_version_id": vid,
            "updated_at": now,
        }
        self.routine_versions[vid] = {
            "id": vid,
            "tenant_id": tenant_id,
            "routine_id": rid,
            "version": 1,
            "parent_version_id": None,
            "etag": etag,
            "dsl": copy.deepcopy(dsl),
            "content_hash": content_hash,
            "source": source,
            "degraded": degraded,
            "degraded_reason": degraded_reason,
            "diff": None,
            "rationale": rationale[:280] if rationale else None,
            "created_by": owner_id,
            "created_at": now,
        }
        return await self.get_routine_detail(tenant_id, rid)  # type: ignore[return-value]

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
        r = self.routines.get(routine_id)
        if not r or r["tenant_id"] != tenant_id:
            return None
        prev_rv = self.routine_versions[r["active_version_id"]]
        new_ver = prev_rv["version"] + 1
        vid = uuid.uuid4()
        etag = f'W/"{routine_id}:v{new_ver}:{content_hash[7:19]}"'
        now = datetime.now(timezone.utc)
        self.mei_pieces[(tenant_id, content_hash)] = {
            "tenant_id": tenant_id,
            "content_hash": content_hash,
            "mei_xml": mei_xml,
            "manifest": copy.deepcopy(manifest),
            "engine_version": ENGINE_VERSION,
        }
        self.routine_versions[vid] = {
            "id": vid,
            "tenant_id": tenant_id,
            "routine_id": routine_id,
            "version": new_ver,
            "parent_version_id": prev_rv["id"],
            "etag": etag,
            "dsl": copy.deepcopy(dsl),
            "content_hash": content_hash,
            "source": source,
            "degraded": degraded,
            "degraded_reason": degraded_reason,
            "diff": diff,
            "rationale": rationale[:280] if rationale else None,
            "created_by": actor_user_id,
            "created_at": now,
        }
        r["active_version_id"] = vid
        if title:
            r["title"] = title[:120]
        r["updated_at"] = now
        return await self.get_routine_detail(tenant_id, routine_id)

    def _job_to_status(self, j: dict[str, Any]) -> dict[str, Any]:
        return {
            "job_id": str(j["id"]),
            "function": j["function"],
            "status": j["status"],
            "stage": j["stage"],
            "progress_pct": int(j["progress_pct"]),
            "model_key": j.get("model_key"),
            "execution_mode": j["execution_mode"],
            "degradation_level": j["degradation_level"],
            "source": j.get("source"),
            "degraded": bool(j["degraded"]),
            "degraded_reason": j.get("degraded_reason"),
            "tokens_in": int(j["tokens_in"]),
            "tokens_out": int(j["tokens_out"]),
            "latency_ms": int(j["latency_ms"]),
            "cost_usd": float(j["cost_usd"]),
            "result": copy.deepcopy(j.get("result")),
            "created_at": _iso(j["created_at"]),
        }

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
        for j in self.ai_jobs.values():
            if j["tenant_id"] == tenant_id and j["idempotency_key"] == idempotency_key:
                if j["request_body_hash"] != request_body_hash:
                    return copy.deepcopy(j), "conflict"
                return copy.deepcopy(j), "replayed"
        jid = uuid.uuid4()
        now = datetime.now(timezone.utc)
        job = {
            "id": jid,
            "tenant_id": tenant_id,
            "user_id": user_id,
            "function": function,
            "status": "queued",
            "stage": "queued",
            "progress_pct": 5,
            "idempotency_key": idempotency_key,
            "request_body_hash": request_body_hash,
            "traceparent": traceparent,
            "model_key": None,
            "execution_mode": execution_mode,
            "degradation_level": "L0",
            "source": None,
            "degraded": False,
            "degraded_reason": None,
            "tokens_in": 0,
            "tokens_out": 0,
            "latency_ms": 0,
            "cost_usd": 0.0,
            "payload": copy.deepcopy(payload),
            "result": None,
            "routine_version_id": None,
            "attempts": 0,
            "deadline_at": now + timedelta(minutes=3),
            "lease_until": None,
            "created_at": now,
            "updated_at": now,
        }
        self.ai_jobs[jid] = job
        return copy.deepcopy(job), "created"

    async def get_ai_job(
        self, tenant_id: UUID, job_id: UUID, *, is_platform_admin: bool = False
    ) -> dict[str, Any] | None:
        j = self.ai_jobs.get(job_id)
        if not j:
            return None
        if not is_platform_admin and j["tenant_id"] != tenant_id:
            return None
        return self._job_to_status(j)

    async def cancel_ai_job(self, tenant_id: UUID, job_id: UUID) -> dict[str, Any] | None:
        j = self.ai_jobs.get(job_id)
        if not j or j["tenant_id"] != tenant_id:
            return None
        if j["status"] in ("queued", "running"):
            j["status"] = "cancelled"
            j["stage"] = "cancelled"
            j["updated_at"] = datetime.now(timezone.utc)
        return self._job_to_status(j)

    async def claim_next_queued_job(self, lease_seconds: int = 60) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc)
        queued = sorted(
            [
                j
                for j in self.ai_jobs.values()
                if j["status"] == "queued"
                or (j["status"] == "running" and j["lease_until"] and j["lease_until"] < now)
            ],
            key=lambda x: x["created_at"],
        )
        if not queued:
            return None
        j = queued[0]
        j["status"] = "running"
        j["stage"] = "preparing"
        j["progress_pct"] = 15
        j["attempts"] += 1
        j["lease_until"] = now + timedelta(seconds=lease_seconds)
        j["updated_at"] = now
        return copy.deepcopy(j)

    async def update_job_stage(
        self, tenant_id: UUID, job_id: UUID, *, stage: str, progress_pct: int
    ) -> None:
        j = self.ai_jobs.get(job_id)
        if j and j["tenant_id"] == tenant_id and j["status"] == "running":
            j["stage"] = stage
            j["progress_pct"] = progress_pct
            j["updated_at"] = datetime.now(timezone.utc)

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
        j = self.ai_jobs.get(job_id)
        if not j or j["tenant_id"] != tenant_id:
            return
        j.update(
            {
                "status": status,
                "stage": stage,
                "progress_pct": 100,
                "model_key": model_key,
                "execution_mode": execution_mode,
                "degradation_level": degradation_level,
                "source": source,
                "degraded": degraded,
                "degraded_reason": degraded_reason,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "latency_ms": latency_ms,
                "cost_usd": cost_usd,
                "result": copy.deepcopy(result),
                "routine_version_id": routine_version_id,
                "lease_until": None,
                "updated_at": datetime.now(timezone.utc),
            }
        )

    async def cache_get(self, tenant_id: UUID, cache_key: str) -> dict[str, Any] | None:
        entry = self.runtime_cache.get((tenant_id, cache_key))
        if not entry:
            return None
        val, exp = entry
        if exp <= datetime.now(timezone.utc):
            self.runtime_cache.pop((tenant_id, cache_key), None)
            return None
        return copy.deepcopy(val)

    async def cache_set(
        self, tenant_id: UUID, cache_key: str, value: dict[str, Any], ttl_seconds: int = 300
    ) -> None:
        exp = datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)
        self.runtime_cache[(tenant_id, cache_key)] = (copy.deepcopy(value), exp)

    async def store_sse_ticket(
        self, tenant_id: UUID, jti: str, job_id: UUID, ttl_seconds: int = 60
    ) -> None:
        await self.cache_set(tenant_id, f"sse:{jti}", {"job_id": str(job_id)}, ttl_seconds=ttl_seconds)

    async def consume_sse_ticket(self, tenant_id: UUID, jti: str) -> bool:
        entry = self.runtime_cache.pop((tenant_id, f"sse:{jti}"), None)
        if not entry:
            return False
        _, exp = entry
        return exp > datetime.now(timezone.utc)

    async def upsert_practice_session(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        session_id: UUID,
        routine_version_id: UUID,
        started_at: datetime,
    ) -> dict[str, Any] | None:
        rv = self.routine_versions.get(routine_version_id)
        if not rv or rv["tenant_id"] != tenant_id:
            return None
        if session_id not in self.sessions:
            self.sessions[session_id] = {
                "id": session_id,
                "tenant_id": tenant_id,
                "user_id": user_id,
                "routine_version_id": routine_version_id,
                "started_at": started_at,
                "completed_at": None,
                "pain_semaphore": "green",
                "pain_score_consented": None,
                "pain_body_area": None,
                "coaching_text": None,
                "coaching_source": None,
            }
        cnt = sum(1 for rr in self.round_results.values() if rr["session_id"] == session_id)
        return {
            "session_id": str(session_id),
            "routine_version_id": str(routine_version_id),
            "started_at": _iso(started_at),
            "rounds_recorded": cnt,
        }

    async def get_recent_technique_scores(
        self, tenant_id: UUID, user_id: UUID, technique: str, limit: int = 2
    ) -> tuple[list[float], int | None]:
        matching = sorted(
            [
                rr
                for rr in self.round_results.values()
                if rr["tenant_id"] == tenant_id
                and self.sessions[rr["session_id"]]["user_id"] == user_id
                and rr["technique"] == technique
            ],
            key=lambda x: x["recorded_at"],
        )
        scores = [float(rr["accuracy_score"]) for rr in matching[-limit:]]
        week_ago = datetime.now(timezone.utc) - timedelta(days=7)
        week_rows = [rr for rr in matching if rr["recorded_at"] >= week_ago]
        week_bpm = int(week_rows[0]["bpm_target"]) if week_rows else None
        return scores, week_bpm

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
        rv = self.routine_versions.get(routine_version_id)
        if not rv or rv["tenant_id"] != tenant_id:
            return None, "not_found"
        rounds_total = max(1, len((rv["dsl"] or {}).get("rounds") or []))
        if session_id not in self.sessions:
            await self.upsert_practice_session(
                tenant_id=tenant_id,
                user_id=user_id,
                session_id=session_id,
                routine_version_id=routine_version_id,
                started_at=datetime.now(timezone.utc),
            )
        existing = self.round_results.get(client_result_id)
        if existing:
            if (
                existing["tenant_id"] != tenant_id
                or existing["session_id"] != session_id
                or existing["slot"] != slot
                or existing["technique"] != technique
            ):
                return None, "conflict"
            cnt = sum(1 for rr in self.round_results.values() if rr["session_id"] == session_id)
            return {
                "client_result_id": str(client_result_id),
                "duplicate": True,
                "progression": {
                    "next_bpm_target": existing["next_bpm_target"],
                    "rule": existing["progression_rule"],
                    "explanation": explanation,
                },
                "session": {"rounds_recorded": cnt, "rounds_total": rounds_total},
            }, "duplicate"

        self.round_results[client_result_id] = {
            "client_result_id": client_result_id,
            "session_id": session_id,
            "tenant_id": tenant_id,
            "slot": slot,
            "technique": technique,
            "self_rating": self_rating,
            "accuracy_score": accuracy_score,
            "slow_stage_score": slow_stage_score,
            "timing_dev_ms_p95": timing_dev_ms_p95,
            "bpm_target": bpm_target,
            "bpm_reached": bpm_reached,
            "next_bpm_target": next_bpm_target,
            "progression_rule": progression_rule,
            "recorded_at": datetime.now(timezone.utc),
        }
        cnt = sum(1 for rr in self.round_results.values() if rr["session_id"] == session_id)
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
        s = self.sessions.get(session_id)
        if not s or s["tenant_id"] != tenant_id:
            return None
        rounds = sorted(
            [rr for rr in self.round_results.values() if rr["session_id"] == session_id],
            key=lambda x: x["slot"],
        )
        return copy.deepcopy(s), copy.deepcopy(rounds)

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
        s = self.sessions.get(session_id)
        if s and s["tenant_id"] == tenant_id:
            s.update(
                {
                    "completed_at": completed_at,
                    "pain_semaphore": pain_semaphore,
                    "pain_score_consented": pain_score_consented,
                    "pain_body_area": pain_body_area[:40] if pain_body_area else None,
                    "coaching_text": coaching_text[:600],
                    "coaching_source": coaching_source,
                }
            )

    async def get_progress_summary(self, tenant_id: UUID, user_id: UUID) -> dict[str, Any]:
        prof = await self.get_technical_profile(tenant_id, user_id)
        weekly_goal = int(prof.get("weekly_goal_sessions", 3))
        week_ago = datetime.now(timezone.utc) - timedelta(days=7)
        wk_cnt = sum(
            1
            for s in self.sessions.values()
            if s["tenant_id"] == tenant_id
            and s["user_id"] == user_id
            and s["completed_at"] is not None
            and s["completed_at"] >= week_ago
        )
        rounds = sorted(
            [
                rr
                for rr in self.round_results.values()
                if rr["tenant_id"] == tenant_id and self.sessions[rr["session_id"]]["user_id"] == user_id
            ],
            key=lambda x: x["recorded_at"],
        )
        history = [
            {
                "date": _iso(r["recorded_at"])[:10],
                "technique": r["technique"],
                "clean_nps": nps_from_bpm(int(r["bpm_target"]), 4),
                "bpm_target": int(r["bpm_target"]),
            }
            for r in rounds[-40:]
        ]
        practiced = {r["technique"] for r in rounds}
        all_families = ["alt_picking", "scales_3nps", "legato", "string_skipping", "intervals", "sweep", "chord_arpeggio"]
        return {
            "weekly_sessions_completed": wk_cnt,
            "weekly_goal": weekly_goal,
            "wildcard_available": True,
            "consistency_weeks": max(1, wk_cnt // max(1, weekly_goal)),
            "clean_nps_by_technique": dict(prof["clean_nps_by_technique"]),
            "history": history,
            "missing_families": [f for f in all_families if f not in practiced],
        }

    async def list_assignments(self, tenant_id: UUID, user_id: UUID, role: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for a in self.assignments.values():
            if a["tenant_id"] != tenant_id:
                continue
            if role == "student" and a["student_id"] != user_id:
                continue
            rv = self.routine_versions[a["routine_version_id"]]
            r = self.routines[rv["routine_id"]]
            stu = self.users[a["student_id"]]
            out.append(
                {
                    "id": str(a["id"]),
                    "routine_version_id": str(a["routine_version_id"]),
                    "routine_title": r["title"],
                    "teacher_id": str(a["teacher_id"]),
                    "student_id": str(a["student_id"]),
                    "student_name": stu["display_name"],
                    "due_date": _iso(a["due_date"]),
                    "notes": a["notes"],
                    "created_at": _iso(a["created_at"]),
                }
            )
        return out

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
        rv = self.routine_versions.get(routine_version_id)
        if not rv or rv["tenant_id"] != tenant_id:
            return None
        if (tenant_id, student_id) not in self.memberships:
            return None
        aid = uuid.uuid4()
        now = datetime.now(timezone.utc)
        self.assignments[aid] = {
            "id": aid,
            "tenant_id": tenant_id,
            "routine_version_id": routine_version_id,
            "teacher_id": teacher_id,
            "student_id": student_id,
            "due_date": due_date,
            "notes": notes[:280],
            "created_at": now,
        }
        r = self.routines[rv["routine_id"]]
        stu = self.users[student_id]
        return {
            "id": str(aid),
            "routine_version_id": str(routine_version_id),
            "routine_title": r["title"],
            "teacher_id": str(teacher_id),
            "student_id": str(student_id),
            "student_name": stu["display_name"],
            "due_date": _iso(due_date),
            "notes": notes[:280],
            "created_at": _iso(now),
        }

    async def get_teacher_students_progress(self, tenant_id: UUID) -> dict[str, Any]:
        """Ley 25.326: STRICTLY health semaphore only — NEVER raw pain score."""
        students: list[dict[str, Any]] = []
        alerts: list[dict[str, Any]] = []
        week_ago = datetime.now(timezone.utc) - timedelta(days=7)
        for (tid, uid), mem in self.memberships.items():
            if tid != tenant_id or mem["role"] not in ("student", "owner"):
                continue
            u = self.users[uid]
            prof = await self.get_technical_profile(tid, uid)
            goal = max(1, int(prof["weekly_goal_sessions"]))
            user_sessions = sorted(
                [s for s in self.sessions.values() if s["tenant_id"] == tid and s["user_id"] == uid],
                key=lambda x: x["started_at"],
            )
            sess_7d = sum(1 for s in user_sessions if s["completed_at"] and s["completed_at"] >= week_ago)
            adh = min(100.0, round(sess_7d * 100.0 / goal, 1))
            sem = user_sessions[-1]["pain_semaphore"] if user_sessions else "green"
            if prof["progression_frozen"]:
                sem = "red"
            elif prof["pain_restricted"] and sem == "green":
                sem = "amber"
            asg = [a for a in self.assignments.values() if a["tenant_id"] == tid and a["student_id"] == uid]
            r_title = self.routines[self.routine_versions[asg[-1]["routine_version_id"]]["routine_id"]]["title"] if asg else "Sin rutina asignada"
            students.append(
                {
                    "student_id": str(uid),
                    "display_name": u["display_name"],
                    "routine_title": r_title,
                    "adherence_7d_pct": adh,
                    "sessions_7d": sess_7d,
                    "weekly_goal": goal,
                    "trend": "+3%" if sess_7d >= goal else "estable",
                    "pain_semaphore": sem,
                }
            )
            if sem in ("amber", "red"):
                alerts.append(
                    {
                        "severity": "health",
                        "kind": f"semaphore_{sem}",
                        "student_id": str(uid),
                        "student_name": u["display_name"],
                        "message": "Alerta de cuidado físico activa (semáforo sin dato clínico crudo — Ley 25.326).",
                    }
                )
        avg = round(sum(s["adherence_7d_pct"] for s in students) / len(students), 1) if students else 0.0
        return {"average_adherence_pct": avg, "alerts": alerts, "students": students}

    async def get_ai_runtime_config(self) -> dict[str, Any]:
        return copy.deepcopy(self.ai_runtime_config)

    async def update_ai_runtime_config(self, updates: dict[str, Any], updated_by: str) -> dict[str, Any]:
        self.ai_runtime_config.update(updates)
        self.ai_runtime_config["updated_by"] = updated_by[:120]
        self.ai_runtime_config["updated_at"] = datetime.now(timezone.utc)
        return copy.deepcopy(self.ai_runtime_config)

    async def acquire_ollama_pull_lock(self, model: str) -> tuple[bool, str | None]:
        cur = self.ai_runtime_config.get("ollama_pull_lock_model")
        if cur is not None:
            return False, str(cur)
        self.ai_runtime_config["ollama_pull_lock_model"] = model
        self.ai_runtime_config["ollama_pull_started_at"] = datetime.now(timezone.utc)
        return True, model

    async def release_ollama_pull_lock(self, model: str) -> None:
        if self.ai_runtime_config.get("ollama_pull_lock_model") in (model, None):
            self.ai_runtime_config["ollama_pull_lock_model"] = None
            self.ai_runtime_config["ollama_pull_started_at"] = None

    async def upsert_provider_secret(
        self,
        *,
        provider: str,
        ciphertext: str,
        key_hint: str,
        actor_user_id: UUID | None,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        rec = {
            "provider": provider,
            "ciphertext": ciphertext,
            "key_hint": key_hint,
            "updated_by": str(actor_user_id) if actor_user_id else None,
            "updated_at": _iso(now),
        }
        self.provider_secrets[provider] = rec
        return dict(rec)

    async def get_provider_secret(self, provider: str) -> dict[str, Any] | None:
        rec = self.provider_secrets.get(provider)
        return dict(rec) if rec else None

    async def delete_provider_secret(self, provider: str) -> bool:
        return self.provider_secrets.pop(provider, None) is not None

    async def reset_provider_circuit_breakers(self, provider_prefix: str) -> None:
        prefix = f"{provider_prefix}:"
        for mk, cb in self.circuit_breakers.items():
            if mk.startswith(prefix):
                cb["state"] = "closed"
                cb["consecutive_failures"] = 0
                cb["failed_calls_window"] = 0
                cb["open_until"] = None
                cb["half_open_probes"] = 0
                cb["half_open_successes"] = 0
                cb["updated_at"] = datetime.now(timezone.utc)

    async def list_model_endpoints(self) -> list[dict[str, Any]]:
        out = []
        for me in self.model_endpoints.values():
            rec = copy.deepcopy(me)
            rec["updated_at"] = _iso(rec["updated_at"])
            out.append(rec)
        return sorted(out, key=lambda x: (x["provider"], x["model_key"]))

    async def ensure_model_endpoint(
        self,
        *,
        model_key: str,
        provider: str,
        base_model: str,
        license_name: str = "proprietary",
        status: str = "active",
    ) -> None:
        if model_key not in self.model_endpoints:
            self.model_endpoints[model_key] = {
                "model_key": model_key,
                "provider": provider,
                "base_model": base_model,
                "lora_adapter": None,
                "weights_uri": None,
                "weights_sha256": None,
                "license": license_name,
                "status": status,
                "canary_pct": 100,
                "capabilities": {"structured_output": True, "embed": False},
                "pricing": {"input_per_mtok": 0.0, "output_per_mtok": 0.0},
                "eval_scores": {},
                "updated_at": datetime.now(timezone.utc),
            }

    async def create_model_endpoint(self, payload: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        rec = {
            "model_key": payload["model_key"],
            "provider": payload["provider"],
            "base_model": payload["base_model"],
            "lora_adapter": payload.get("lora_adapter"),
            "weights_uri": payload.get("weights_uri"),
            "weights_sha256": payload.get("weights_sha256"),
            "license": payload["license"],
            "status": "shadow",
            "canary_pct": 0,
            "capabilities": payload.get("capabilities") or {"structured_output": True, "embed": False},
            "pricing": payload.get("pricing") or {"input_per_mtok": 0.0, "output_per_mtok": 0.0},
            "eval_scores": {},
            "updated_at": now,
        }
        self.model_endpoints[payload["model_key"]] = rec
        out = copy.deepcopy(rec)
        out["updated_at"] = _iso(now)
        return out

    async def promote_model_endpoint(
        self, model_key: str, target_status: str, canary_pct: int
    ) -> dict[str, Any] | None:
        rec = self.model_endpoints.get(model_key)
        if not rec:
            return None
        rec["status"] = target_status
        rec["canary_pct"] = canary_pct
        rec["updated_at"] = datetime.now(timezone.utc)
        out = copy.deepcopy(rec)
        out["updated_at"] = _iso(out["updated_at"])
        return out

    async def get_circuit_breaker(self, model_key: str) -> dict[str, Any] | None:
        cb = self.circuit_breakers.get(model_key)
        return copy.deepcopy(cb) if cb else None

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
        self.circuit_breakers[model_key] = {
            "model_key": model_key,
            "state": state,
            "total_calls_window": total_calls_window,
            "failed_calls_window": failed_calls_window,
            "consecutive_failures": consecutive_failures,
            "open_until": open_until,
            "open_backoff_s": open_backoff_s,
            "half_open_probes": half_open_probes,
            "half_open_successes": half_open_successes,
            "updated_at": datetime.now(timezone.utc),
        }

    async def hit_rate_limit(
        self, *, bucket_key: str, tenant_id: UUID | None, limit: int, window_seconds: int
    ) -> tuple[int, int]:
        now = datetime.now(timezone.utc)
        bucket = self.rate_buckets.get(bucket_key)
        if not bucket or bucket["expires_at"] <= now:
            bucket = {
                "bucket_key": bucket_key,
                "tenant_id": tenant_id,
                "window_start": now,
                "hit_count": 1,
                "expires_at": now + timedelta(seconds=window_seconds),
            }
            self.rate_buckets[bucket_key] = bucket
        else:
            bucket["hit_count"] += 1
        retry_after = max(1, int((bucket["expires_at"] - now).total_seconds()))
        return int(bucket["hit_count"]), retry_after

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
        t = self.tenants.get(tenant_id)
        t_budget = float(t["ai_budget_usd_month"]) if t else 0.0
        t_spend = sum(
            e["reserved_usd"] if e["status"] == "reserved" else (e["settled_usd"] if e["status"] == "settled" else 0.0)
            for e in self.cost_ledger.values()
            if e["tenant_id"] == tenant_id
        )
        if t_budget > 0 and t_spend + estimated_usd > t_budget:
            return None, False, "tenant_budget_exceeded"
        g_spend = sum(
            e["reserved_usd"] if e["status"] == "reserved" else (e["settled_usd"] if e["status"] == "settled" else 0.0)
            for e in self.cost_ledger.values()
        )
        if g_spend + estimated_usd > global_monthly_budget:
            return None, False, "global_monthly_budget_exceeded"
        if g_spend + estimated_usd > global_daily_budget:
            return None, False, "global_daily_budget_exceeded"

        lid = uuid.uuid4()
        self.cost_ledger[lid] = {
            "id": lid,
            "tenant_id": tenant_id,
            "job_id": job_id,
            "function": function,
            "model_key": model_key,
            "status": "reserved",
            "reserved_usd": estimated_usd,
            "settled_usd": 0.0,
            "tokens_in": 0,
            "tokens_out": 0,
            "created_at": datetime.now(timezone.utc),
        }
        return lid, True, None

    async def settle_cost(
        self, ledger_id: UUID, *, settled_usd: float, tokens_in: int, tokens_out: int
    ) -> None:
        e = self.cost_ledger.get(ledger_id)
        if e:
            e.update(
                {
                    "status": "settled",
                    "settled_usd": settled_usd,
                    "tokens_in": tokens_in,
                    "tokens_out": tokens_out,
                    "settled_at": datetime.now(timezone.utc),
                }
            )

    async def release_cost(self, ledger_id: UUID) -> None:
        e = self.cost_ledger.get(ledger_id)
        if e:
            e.update({"status": "released", "settled_usd": 0.0, "settled_at": datetime.now(timezone.utc)})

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
        lid = uuid.uuid4()
        self.cost_ledger[lid] = {
            "id": lid,
            "tenant_id": tenant_id,
            "job_id": job_id,
            "function": function,
            "model_key": model_key,
            "status": "settled",
            "reserved_usd": 0.0,
            "settled_usd": 0.0,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "created_at": datetime.now(timezone.utc),
        }

    async def get_telemetry_snapshot(self) -> dict[str, Any]:
        spend = sum(e["settled_usd"] for e in self.cost_ledger.values() if e["status"] == "settled")
        jobs = sorted(self.ai_jobs.values(), key=lambda x: x["created_at"], reverse=True)
        total = len(jobs)
        degraded_cnt = sum(1 for j in jobs if j["degraded"])
        latencies = sorted(int(j["latency_ms"]) for j in jobs)
        p95 = latencies[int(0.95 * (len(latencies) - 1))] if latencies else 0
        return {
            "spend_month_usd": round(spend, 6),
            "spend_day_usd": round(spend, 6),
            "monthly_budget_usd": float(self.ai_runtime_config["monthly_budget_usd"]),
            "daily_budget_usd": float(self.ai_runtime_config["daily_budget_usd"]),
            "total_calls_month": total,
            "fallback_rate_pct": round((degraded_cnt * 100.0 / total), 2) if total else 0.0,
            "p95_latency_ms": p95,
            "breakers": [
                {
                    "model_key": cb["model_key"],
                    "state": cb["state"],
                    "consecutive_failures": int(cb["consecutive_failures"]),
                    "open_until": _iso(cb["open_until"]),
                }
                for cb in self.circuit_breakers.values()
            ],
            "recent_jobs": [self._job_to_status(j) for j in jobs[:25]],
        }

    async def append_audit_log(
        self,
        *,
        tenant_id: UUID | None,
        actor_user_id: UUID | None,
        action: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        prev_hash = self.audit_log[-1]["entry_hash"] if self.audit_log else GENESIS_PREV_HASH
        safe_payload, entry_hash = compute_audit_entry_hash(
            prev_hash=prev_hash,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action=action,
            payload=payload,
        )
        seq = (self.audit_log[-1]["seq"] + 1) if self.audit_log else 1
        now = datetime.now(timezone.utc)
        rec = {
            "seq": seq,
            "tenant_id": str(tenant_id) if tenant_id else None,
            "actor_user_id": str(actor_user_id) if actor_user_id else None,
            "action": action,
            "payload": safe_payload,
            "prev_hash": prev_hash,
            "entry_hash": entry_hash,
            "created_at": now,
        }
        self.audit_log.append(rec)
        return {**rec, "created_at": _iso(now)}

    async def list_audit_log(self, limit: int = 50) -> dict[str, Any]:
        valid = verify_audit_chain(self.audit_log)
        recent = list(reversed(self.audit_log[-limit:]))
        return {
            "chain_valid": valid,
            "items": [
                {
                    "seq": r["seq"],
                    "action": r["action"],
                    "actor_user_id": r["actor_user_id"],
                    "payload": r["payload"],
                    "prev_hash": r["prev_hash"],
                    "entry_hash": r["entry_hash"],
                    "created_at": _iso(r["created_at"]),
                }
                for r in recent
            ],
        }
