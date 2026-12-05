"""Idempotent Stage 0 & Managed-PaaS Schema Applier + Demo Seeder (`python -m app.db.seed`).

Compatible with BOTH:
  - Stage 0 Docker Compose (`mgym_admin` superuser + `mgym_app` `NOBYPASSRLS`)
  - Managed PaaS PostgreSQL 16 (e.g. Render Free Tier where the DB owner has
    `rolsuper=false`, `rolcreaterole=false`, `rolbypassrls=false` and all 13
    tenant tables enforce `FORCE ROW LEVEL SECURITY`).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path

import psycopg

from app.core.config import Settings, get_settings, normalize_raw_pg_dsn
from app.db.seed_data import (
    DEFAULT_CLEAN_NPS,
    DEMO_TENANTS,
    DEMO_USERS,
    SEED_MODEL_ENDPOINTS,
    TENANT_A_ID,
    TENANT_B_ID,
    TENANT_PLATFORM_ID,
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
)
from app.security.audit import GENESIS_PREV_HASH, compute_audit_entry_hash

logger = logging.getLogger("music_gym.seed")


def split_sql_statements(sql: str) -> list[str]:
    """Split a PostgreSQL script into top-level statements while preserving $$ / $tag$ blocks & strings."""
    statements: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(sql)
    in_single = False
    in_double = False
    in_line_comment = False
    in_block_comment = False
    dollar_tag: str | None = None

    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""

        if in_line_comment:
            buf.append(ch)
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue

        if in_block_comment:
            buf.append(ch)
            if ch == "*" and nxt == "/":
                buf.append(nxt)
                in_block_comment = False
                i += 2
            else:
                i += 1
            continue

        if dollar_tag is not None:
            if sql.startswith(dollar_tag, i):
                buf.append(dollar_tag)
                i += len(dollar_tag)
                dollar_tag = None
            else:
                buf.append(ch)
                i += 1
            continue

        if in_single:
            buf.append(ch)
            if ch == "'" and nxt == "'":
                buf.append(nxt)
                i += 2
            elif ch == "'":
                in_single = False
                i += 1
            else:
                i += 1
            continue

        if in_double:
            buf.append(ch)
            if ch == '"' and nxt == '"':
                buf.append(nxt)
                i += 2
            elif ch == '"':
                in_double = False
                i += 1
            else:
                i += 1
            continue

        # Normal state
        if ch == "-" and nxt == "-":
            buf.append("--")
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            buf.append("/*")
            in_block_comment = True
            i += 2
            continue
        if ch == "'":
            buf.append(ch)
            in_single = True
            i += 1
            continue
        if ch == '"':
            buf.append(ch)
            in_double = True
            i += 1
            continue
        if ch == "$":
            m = re.match(r"\$[A-Za-z_0-9]*\$", sql[i:])
            if m:
                dollar_tag = m.group(0)
                buf.append(dollar_tag)
                i += len(dollar_tag)
                continue
        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
            i += 1
            continue

        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def _strip_leading_comments(stmt: str) -> str:
    lines = []
    for line in stmt.splitlines():
        s = line.strip()
        if not s or s.startswith("--"):
            continue
        lines.append(s)
    return "\n".join(lines).strip()


async def _apply_schema_safely(conn: psycopg.AsyncConnection, schema_sql: str) -> bool:
    """Execute schema_rls.sql statement-by-statement with non-superuser PaaS resilience."""
    statements = split_sql_statements(schema_sql)
    has_vector = True

    async with conn.cursor() as cur:
        for raw_stmt in statements:
            clean = _strip_leading_comments(raw_stmt)
            if not clean:
                continue
            upper = clean.upper()

            # 1. Handle optional pgvector extension gracefully
            if "CREATE EXTENSION" in upper and "VECTOR" in upper:
                try:
                    await cur.execute(raw_stmt)
                except (
                    psycopg.errors.InsufficientPrivilege,
                    psycopg.errors.UndefinedFile,
                    psycopg.errors.FeatureNotSupported,
                ) as exc:
                    has_vector = False
                    logger.info("Skipping pgvector extension on managed Postgres: %s", exc.__class__.__name__)
                continue

            # 2. If pgvector is unavailable, degrade embedding column & skip HNSW index cleanly
            stmt_to_run = raw_stmt
            if not has_vector:
                if "IDX_EXERCISE_HNSW" in upper:
                    logger.info("Skipping HNSW index because pgvector extension is unavailable")
                    continue
                if "VECTOR(1024)" in upper:
                    stmt_to_run = re.sub(r"vector\(\s*1024\s*\)", "TEXT", raw_stmt, flags=re.IGNORECASE)

            # 3. Handle CREATE ROLE mgym_app / GRANT ... TO mgym_app gracefully on non-CREATEROLE hosts
            is_role_or_grant = (
                "CREATE ROLE" in upper
                or "MGYM_APP" in upper
                or upper.startswith("GRANT ")
            )
            try:
                await cur.execute(stmt_to_run)
            except (
                psycopg.errors.InsufficientPrivilege,
                psycopg.errors.UndefinedObject,
                psycopg.errors.DuplicateObject,
            ) as exc:
                if is_role_or_grant:
                    logger.info("Non-superuser managed Postgres skipped role/grant statement: %s", exc.__class__.__name__)
                    continue
                raise

        # 4. H12 Encrypted Write-Only AI Provider Secret Vault table (idempotent)
        await cur.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_provider_secret (
                provider    TEXT PRIMARY KEY,
                ciphertext  TEXT NOT NULL,
                key_hint    TEXT NOT NULL,
                updated_by  UUID REFERENCES app_user(id) ON DELETE SET NULL,
                updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        try:
            await cur.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ai_provider_secret TO mgym_app")
        except (psycopg.errors.InsufficientPrivilege, psycopg.errors.UndefinedObject) as exc:
            logger.info("Skipped GRANT on ai_provider_secret to mgym_app: %s", exc.__class__.__name__)

    return has_vector


async def run_seed(settings: Settings | None = None) -> dict[str, int]:
    st = settings or get_settings()
    schema_path: Path = st.contracts_dir / "db" / "schema_rls.sql"
    if not schema_path.is_file():
        raise FileNotFoundError(f"Schema SQL not found at {schema_path}")

    schema_sql = schema_path.read_text(encoding="utf-8")
    raw_url = st.database_admin_url or st.database_url
    dsn = normalize_raw_pg_dsn(raw_url)

    counts = {"tenants": 0, "users": 0, "exercises": 0, "routines": 0, "models": 0}

    # Phase 1: DDL in autocommit mode so gracefully ignored role/extension errors never abort a TX
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as ddl_conn:
        await _apply_schema_safely(ddl_conn, schema_sql)

    # Phase 2: Data seeding in explicit transactions with per-TX RLS GUCs (works under FORCE RLS + NOBYPASSRLS!)
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=False) as conn:
        # 2a. Global & platform_admin-scoped tables (tenant, app_user, membership, global exercise, models, config, audit)
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("SELECT set_config('app.role', 'platform_admin', true)")
                await cur.execute("SELECT set_config('app.tenant_id', '', true)")

                # Seed 3 Tenants
                for t in DEMO_TENANTS:
                    await cur.execute(
                        """
                        INSERT INTO tenant (id, kind, name, plan, ai_budget_usd_month, monthly_ai_quota)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, plan = EXCLUDED.plan
                        """,
                        (
                            str(t["id"]),
                            t["kind"],
                            t["name"],
                            t["plan"],
                            t["ai_budget_usd_month"],
                            t["monthly_ai_quota"],
                        ),
                    )
                    counts["tenants"] += 1

                # Seed 4 Personas + Memberships (distinct per-user salted PBKDF2-SHA256)
                for u in DEMO_USERS:
                    pw_hash = seed_password_hash_for_user(u["email"])
                    await cur.execute(
                        """
                        INSERT INTO app_user (id, oidc_subject, email, display_name, password_hash, locale, note_naming)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (id) DO UPDATE SET
                            display_name = EXCLUDED.display_name,
                            password_hash = EXCLUDED.password_hash
                        """,
                        (
                            str(u["id"]),
                            u["oidc_subject"],
                            u["email"],
                            u["display_name"],
                            pw_hash,
                            u["locale"],
                            u["note_naming"],
                        ),
                    )
                    await cur.execute(
                        """
                        INSERT INTO membership (tenant_id, user_id, role)
                        VALUES (%s, %s, %s)
                        ON CONFLICT (tenant_id, user_id) DO UPDATE SET role = EXCLUDED.role
                        """,
                        (str(u["tenant_id"]), str(u["id"]), u["role"]),
                    )
                    counts["users"] += 1

                # Seed Global Catalog Exercises (tenant_id IS NULL requires app.role='platform_admin')
                catalog_records = []
                for ex in get_seed_catalog_exercises():
                    ex_id = deterministic_uuid(f"exercise:{ex['template_id']}:v{ex['version']}")
                    await cur.execute(
                        """
                        INSERT INTO exercise
                            (id, tenant_id, template_id, version, label, phase_default, technique,
                             level, instrument, primary_hand, high_load, license, theory_spec)
                        VALUES (%s, NULL, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                        ON CONFLICT (id) DO NOTHING
                        """,
                        (
                            str(ex_id),
                            ex["template_id"],
                            ex["version"],
                            ex["label"],
                            ex["phase_default"],
                            ex["technique"],
                            ex["level"],
                            ex["instrument"],
                            ex["primary_hand"],
                            ex["high_load"],
                            ex["license"],
                            json.dumps(ex["theory_spec"]),
                        ),
                    )
                    catalog_records.append({"id": str(ex_id), **ex})
                    counts["exercises"] += 1

                # Seed Model Endpoints
                for me in SEED_MODEL_ENDPOINTS:
                    await cur.execute(
                        """
                        INSERT INTO model_endpoint
                            (model_key, provider, base_model, license, status, canary_pct, capabilities, pricing, eval_scores)
                        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb)
                        ON CONFLICT (model_key) DO NOTHING
                        """,
                        (
                            me["model_key"],
                            me["provider"],
                            me["base_model"],
                            me["license"],
                            me["status"],
                            me["canary_pct"],
                            json.dumps(me["capabilities"]),
                            json.dumps(me["pricing"]),
                            json.dumps(me["eval_scores"]),
                        ),
                    )
                    counts["models"] += 1

                # Seed Default Runtime AI Config aligned with env vars
                await cur.execute(
                    """
                    INSERT INTO ai_runtime_config
                        (id, execution_mode, active_ollama_model, gemini_primary_model,
                         gemini_fallback_model, monthly_budget_usd, daily_budget_usd, updated_by)
                    VALUES (1, %s, %s, %s, %s, %s, %s, 'seed')
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (
                        st.ai_execution_mode,
                        st.ollama_default_model,
                        st.gemini_primary_model,
                        st.gemini_fallback_model,
                        st.monthly_ai_budget_usd,
                        st.daily_ai_budget_usd,
                    ),
                )

        # 2b. Tenant-scoped tables under strict per-tenant RLS transactions (FORCE RLS safe!)
        users_by_tenant: dict[str, list[dict]] = {}
        for u in DEMO_USERS:
            users_by_tenant.setdefault(str(u["tenant_id"]), []).append(u)

        tenant_owners = (
            (TENANT_A_ID, USER_LAURA_ID),
            (TENANT_B_ID, USER_TOMAS_ID),
            (TENANT_PLATFORM_ID, USER_ADMIN_ID),
        )
        for tid, owner_id in tenant_owners:
            async with conn.transaction():
                async with conn.cursor() as cur:
                    await cur.execute("SELECT set_config('app.role', '', true)")
                    await cur.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tid),))

                    # Technical profiles for users in this tenant
                    for u in users_by_tenant.get(str(tid), []):
                        scale_mm = 864 if u["instrument"] == "bass_4" else 648
                        max_span = {"beginner": 100, "intermediate": 110, "advanced": 125}[u["level"]]
                        await cur.execute(
                            """
                            INSERT INTO technical_profile
                                (tenant_id, user_id, instrument, tuning, scale_mm, frets, level,
                                 max_span_mm, minutes_per_day, weekly_goal_sessions, clean_nps_by_technique)
                            VALUES (%s, %s, %s, %s, %s, 22, %s, %s, %s, %s, %s::jsonb)
                            ON CONFLICT (tenant_id, user_id, instrument) DO NOTHING
                            """,
                            (
                                str(tid),
                                str(u["id"]),
                                u["instrument"],
                                u["tuning"],
                                scale_mm,
                                u["level"],
                                max_span,
                                u["minutes_per_day"],
                                u["weekly_goal_sessions"],
                                json.dumps(DEFAULT_CLEAN_NPS),
                            ),
                        )

                    # 8 Preset Routines for this tenant
                    first_tenant_a_vid = None
                    base_profile = {"clean_nps_by_technique": dict(DEFAULT_CLEAN_NPS), "pain_restricted": False}
                    for preset in PRESET_ROUTINE_SPECS:
                        resolved = build_template_routine(
                            constraints={"total_minutes": preset["minutes"]},
                            profile=base_profile,
                            catalog_exercises=catalog_records,
                            slug=preset["slug"],
                        )
                        rid = deterministic_uuid(f"routine:{tid}:{preset['slug']}")
                        vid = deterministic_uuid(f"rv:{tid}:{preset['slug']}:v1")
                        if tid == TENANT_A_ID and first_tenant_a_vid is None:
                            first_tenant_a_vid = vid
                        etag = f'W/"{rid}:v1:{resolved.content_hash[7:19]}"'

                        await cur.execute(
                            """
                            INSERT INTO mei_piece (tenant_id, content_hash, mei_xml, manifest, engine_version)
                            VALUES (%s, %s, %s, %s::jsonb, %s)
                            ON CONFLICT (tenant_id, content_hash) DO NOTHING
                            """,
                            (
                                str(tid),
                                resolved.content_hash,
                                resolved.mei_xml,
                                json.dumps(resolved.manifest),
                                ENGINE_VERSION,
                            ),
                        )
                        await cur.execute(
                            """
                            INSERT INTO routine (id, tenant_id, owner_id, slug, title, description, is_catalog_preset, active_version_id)
                            VALUES (%s, %s, %s, %s, %s, %s, true, %s)
                            ON CONFLICT (id) DO NOTHING
                            """,
                            (str(rid), str(tid), str(owner_id), preset["slug"], preset["title"], preset["description"], str(vid)),
                        )
                        await cur.execute(
                            """
                            INSERT INTO routine_version
                                (id, tenant_id, routine_id, version, parent_version_id, etag, dsl, content_hash, source, degraded, created_by)
                            VALUES (%s, %s, %s, 1, NULL, %s, %s::jsonb, %s, 'template', false, %s)
                            ON CONFLICT (id) DO NOTHING
                            """,
                            (str(vid), str(tid), str(rid), etag, json.dumps(resolved.dsl), resolved.content_hash, str(owner_id)),
                        )
                        fallback_ex_id = catalog_records[0]["id"] if catalog_records else None
                        manifest_rounds = {int(mr["slot"]): mr for mr in (resolved.manifest.get("rounds") or [])}
                        for rd in resolved.dsl.get("rounds") or []:
                            slot = int(rd["slot"])
                            ex_uuid = rd.get("exercise_id") or fallback_ex_id
                            if not ex_uuid:
                                continue
                            secs = int(rd.get("seconds") or rd.get("duration_s") or 120)
                            passes = (manifest_rounds.get(slot) or {}).get("passes") or []
                            bs = int(rd.get("bpm_start") or (passes[0]["bpm"] if passes else 80))
                            be = int(rd.get("bpm_end") or (passes[-1]["bpm"] if passes else 100))
                            await cur.execute(
                                """
                                INSERT INTO routine_round
                                    (routine_version_id, tenant_id, slot, phase, exercise_id, seconds,
                                     bpm_start, bpm_end, tempo_profile, locked)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                                ON CONFLICT (routine_version_id, slot) DO NOTHING
                                """,
                                (
                                    str(vid),
                                    str(tid),
                                    slot,
                                    rd["phase"],
                                    str(ex_uuid),
                                    max(30, secs),
                                    max(30, min(300, bs)),
                                    max(30, min(300, be)),
                                    rd["tempo_profile"],
                                    bool(rd.get("locked", False)),
                                ),
                            )
                        counts["routines"] += 1

                    # Initial Teacher Assignment in Tenant A (Laura -> Lucía)
                    if tid == TENANT_A_ID and first_tenant_a_vid:
                        aid = deterministic_uuid("assignment:laura:lucia:1")
                        await cur.execute(
                            """
                            INSERT INTO assignment (id, tenant_id, routine_version_id, teacher_id, student_id, notes)
                            VALUES (%s, %s, %s, %s, %s, %s)
                            ON CONFLICT (id) DO NOTHING
                            """,
                            (
                                str(aid),
                                str(TENANT_A_ID),
                                str(first_tenant_a_vid),
                                str(USER_LAURA_ID),
                                str(USER_LUCIA_ID),
                                "Foco en limpieza en etapa lenta antes de subir velocidad.",
                            ),
                        )

        # 2c. Genesis hash-chained audit_log entry (only if table is empty)
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("SELECT count(*) FROM audit_log")
                row_cnt = (await cur.fetchone())[0]
                if row_cnt == 0:
                    safe_pay, entry_hash = compute_audit_entry_hash(
                        prev_hash=GENESIS_PREV_HASH,
                        tenant_id=None,
                        actor_user_id=USER_ADMIN_ID,
                        action="system.seed",
                        payload={"version": st.app_version, "counts": counts},
                    )
                    await cur.execute(
                        """
                        INSERT INTO audit_log (tenant_id, actor_user_id, action, payload, prev_hash, entry_hash)
                        VALUES (NULL, %s, 'system.seed', %s::jsonb, %s, %s)
                        """,
                        (str(USER_ADMIN_ID), json.dumps(safe_pay), GENESIS_PREV_HASH, entry_hash),
                    )

    return counts


seed_database = run_seed


def main() -> None:
    counts = asyncio.run(run_seed())
    print(json.dumps({"event": "seed_completed", "counts": counts}))


if __name__ == "__main__":
    main()
