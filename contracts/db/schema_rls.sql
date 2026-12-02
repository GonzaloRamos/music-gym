-- =============================================================================
-- Music Gym — Authoritative PostgreSQL 16 + pgvector Schema & RLS Contract
-- Stage 0 (Single-Host Docker Compose, zero Redis) — ADR-07, ADR-13, ADR-14, ADR-16
-- =============================================================================
-- Fixed Deterministic Demo Seed UUIDs (shared across backend, frontend, QA):
--   Tenants:
--     Platform Ops Tenant : 11111111-1111-4111-8111-111111111100  (kind='school',   plan='school')
--     Tenant A (Teacher)  : 11111111-1111-4111-8111-111111111101  (kind='teacher',  plan='teacher',  "Estudio Prof. Laura Méndez")
--     Tenant B (Personal) : 11111111-1111-4111-8111-111111111102  (kind='personal', plan='premium',  "Espacio Personal Tomás")
--
--   Demo Personas (app_user):
--     Lucía Fernández     : 22222222-2222-4222-8222-222222222201  (lucia@musicgym.demo  | Tenant A | role='student')
--     Prof. Laura Méndez  : 22222222-2222-4222-8222-222222222202  (laura@musicgym.demo  | Tenant A | role='teacher')
--     Tomás Ríos          : 22222222-2222-4222-8222-222222222203  (tomas@musicgym.demo  | Tenant B | role='owner')
--     Admin Gonzalo       : 22222222-2222-4222-8222-222222222204  (admin@musicgym.demo  | Platform | role='platform_admin')
--
--   RLS Proof Invariant (CI / QA mandatory):
--     Any request authenticated as Lucía or Prof. Laura (Tenant A) targeting a
--     routine, MEI piece, session, round_result, or ai_job owned by Tomás (Tenant B)
--     MUST return 404 Not Found because PostgreSQL RLS filters all rows via
--     set_config('app.tenant_id', <jwt_tenant_id>, true) under role mgym_app (NOBYPASSRLS).
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Ensure non-BYPASSRLS application role exists (idempotent with infra/postgres/00_init_roles.sql)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mgym_app') THEN
        CREATE ROLE mgym_app LOGIN PASSWORD 'mgym_app_local_dev'
            NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
    END IF;
END
$$;

-- Helper functions reading transaction-local GUCs set via set_config(..., true)
CREATE OR REPLACE FUNCTION mgym_current_tenant_id() RETURNS uuid
LANGUAGE sql STABLE AS $$
    SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid;
$$;

CREATE OR REPLACE FUNCTION mgym_is_platform_admin() RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT COALESCE(current_setting('app.role', true), '') = 'platform_admin';
$$;

-- =============================================================================
-- 1. TENANCY, IDENTITY & PROFILES
-- =============================================================================

CREATE TABLE IF NOT EXISTS tenant (
    id                    UUID PRIMARY KEY,
    kind                  TEXT NOT NULL CHECK (kind IN ('personal', 'teacher', 'school')),
    name                  TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 120),
    plan                  TEXT NOT NULL CHECK (plan IN ('free', 'premium', 'teacher', 'school')),
    ai_budget_usd_month   NUMERIC(10, 4) NOT NULL DEFAULT 0.0300 CHECK (ai_budget_usd_month >= 0),
    monthly_ai_quota      INTEGER NOT NULL DEFAULT 13 CHECK (monthly_ai_quota >= 0),
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS app_user (
    id                    UUID PRIMARY KEY,
    oidc_subject          TEXT NOT NULL UNIQUE,
    email                 TEXT NOT NULL UNIQUE,
    display_name          TEXT NOT NULL CHECK (char_length(display_name) BETWEEN 1 AND 120),
    password_hash         TEXT, -- Local dev auth only (PBKDF2/bcrypt); NULL in Cognito OIDC mode
    locale                TEXT NOT NULL DEFAULT 'es-AR' CHECK (locale IN ('es-AR', 'pt-BR', 'en')),
    note_naming           TEXT NOT NULL DEFAULT 'cde' CHECK (note_naming IN ('cde', 'doremi')),
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS membership (
    tenant_id             UUID NOT NULL REFERENCES tenant(id) ON DELETE CASCADE,
    user_id               UUID NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
    role                  TEXT NOT NULL CHECK (role IN ('owner', 'school_admin', 'teacher', 'student', 'tutor', 'platform_admin')),
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, user_id)
);

CREATE TABLE IF NOT EXISTS technical_profile (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id             UUID NOT NULL REFERENCES tenant(id) ON DELETE CASCADE,
    user_id               UUID NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
    instrument            TEXT NOT NULL DEFAULT 'guitar_6' CHECK (instrument IN ('guitar_6', 'bass_4')),
    tuning                TEXT NOT NULL DEFAULT 'E_standard' CHECK (tuning IN ('E_standard', 'Eb_standard', 'D_standard', 'drop_D', 'bass_4_standard')),
    scale_mm              INTEGER NOT NULL DEFAULT 648 CHECK (scale_mm BETWEEN 500 AND 950),
    frets                 INTEGER NOT NULL DEFAULT 22 CHECK (frets BETWEEN 18 AND 24),
    level                 TEXT NOT NULL DEFAULT 'intermediate' CHECK (level IN ('beginner', 'intermediate', 'advanced')),
    max_span_mm           INTEGER NOT NULL DEFAULT 110 CHECK (max_span_mm BETWEEN 70 AND 150),
    laterality            TEXT NOT NULL DEFAULT 'right' CHECK (laterality IN ('right', 'left')),
    minutes_per_day       INTEGER NOT NULL DEFAULT 30 CHECK (minutes_per_day BETWEEN 10 AND 120),
    weekly_goal_sessions  INTEGER NOT NULL DEFAULT 3 CHECK (weekly_goal_sessions BETWEEN 1 AND 7),
    -- Clean NPS (>=95% precision) keyed by technique name; engine derives BPM = round(NPS*60/subdiv)
    clean_nps_by_technique JSONB NOT NULL DEFAULT '{
      "alt_picking": 5.5,
      "subdiv_switch": 5.0,
      "scales_3nps": 5.2,
      "intervals": 4.8,
      "chromatic": 5.5,
      "string_skipping": 4.5,
      "sweep": 4.5,
      "legato": 5.0,
      "chord_arpeggio": 3.5,
      "bass_fundamentals": 4.0
    }'::jsonb,
    -- Ley 25.326: raw pain scores stay on device by default; server stores only derived safety state
    pain_restricted       BOOLEAN NOT NULL DEFAULT false,
    progression_frozen    BOOLEAN NOT NULL DEFAULT false,
    pain_events_7d        INTEGER NOT NULL DEFAULT 0 CHECK (pain_events_7d >= 0),
    pain_share_consent    BOOLEAN NOT NULL DEFAULT false,
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, user_id, instrument),
    FOREIGN KEY (tenant_id, user_id) REFERENCES membership(tenant_id, user_id) ON DELETE CASCADE
);

-- =============================================================================
-- 2. CATALOG, MEI PIECES & ROUTINES (ADR-13: TEXT + LZ4, PK (tenant_id, hash))
-- =============================================================================

CREATE TABLE IF NOT EXISTS exercise (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id             UUID REFERENCES tenant(id) ON DELETE CASCADE, -- NULL = global curated catalog
    template_id           TEXT NOT NULL,
    version               INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    label                 TEXT NOT NULL CHECK (
                              char_length(label) BETWEEN 1 AND 60
                              AND label ~ '^[A-Za-z0-9ÁÉÍÓÚáéíóúÑñÜü .,:/()\-+#]+$'
                          ),
    phase_default         TEXT NOT NULL CHECK (phase_default IN ('warmup', 'core', 'cooldown')),
    technique             TEXT NOT NULL CHECK (technique IN (
                              'alt_picking', 'subdiv_switch', 'scales_3nps', 'intervals',
                              'chromatic', 'string_skipping', 'sweep', 'legato',
                              'chord_arpeggio', 'bass_fundamentals'
                          )),
    level                 TEXT NOT NULL CHECK (level IN ('beginner', 'intermediate', 'advanced')),
    instrument            TEXT NOT NULL DEFAULT 'guitar_6' CHECK (instrument IN ('guitar_6', 'bass_4')),
    primary_hand          TEXT NOT NULL DEFAULT 'both' CHECK (primary_hand IN ('left', 'right', 'both')),
    high_load             BOOLEAN NOT NULL DEFAULT false,
    license               TEXT NOT NULL DEFAULT 'original' CHECK (license IN ('original', 'public_domain', 'licensed')),
    theory_spec           JSONB NOT NULL,
    embedding             vector(1024),
    search_tsv            tsvector GENERATED ALWAYS AS (
                              to_tsvector('spanish', coalesce(label, '') || ' ' || coalesce(technique, '') || ' ' || coalesce(template_id, ''))
                          ) STORED,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, template_id, version)
);

CREATE INDEX IF NOT EXISTS idx_exercise_tsv ON exercise USING GIN (search_tsv);
CREATE INDEX IF NOT EXISTS idx_exercise_hnsw ON exercise
    USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
CREATE INDEX IF NOT EXISTS idx_exercise_filter ON exercise (instrument, level, technique, phase_default);

CREATE TABLE IF NOT EXISTS mei_piece (
    tenant_id             UUID NOT NULL REFERENCES tenant(id) ON DELETE CASCADE,
    content_hash          TEXT NOT NULL CHECK (content_hash ~ '^sha256:[0-9a-f]{64}$'),
    mei_xml               TEXT COMPRESSION lz4 NOT NULL,
    manifest              JSONB NOT NULL,
    engine_version        TEXT NOT NULL,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, content_hash)
);

CREATE TABLE IF NOT EXISTS routine (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id             UUID NOT NULL REFERENCES tenant(id) ON DELETE CASCADE,
    owner_id              UUID NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
    slug                  TEXT,
    title                 TEXT NOT NULL CHECK (char_length(title) BETWEEN 1 AND 120),
    description           TEXT NOT NULL DEFAULT '',
    is_catalog_preset     BOOLEAN NOT NULL DEFAULT false,
    active_version_id     UUID,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id)
);

CREATE TABLE IF NOT EXISTS routine_version (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id             UUID NOT NULL REFERENCES tenant(id) ON DELETE CASCADE,
    routine_id            UUID NOT NULL,
    version               INTEGER NOT NULL CHECK (version >= 1),
    parent_version_id     UUID,
    etag                  TEXT NOT NULL,
    dsl                   JSONB NOT NULL,
    content_hash          TEXT NOT NULL,
    source                TEXT NOT NULL CHECK (source IN ('ai', 'template', 'manual', 'import')),
    degraded              BOOLEAN NOT NULL DEFAULT false,
    degraded_reason       TEXT,
    diff                  JSONB,
    rationale             TEXT CHECK (rationale IS NULL OR char_length(rationale) <= 280),
    created_by            UUID NOT NULL REFERENCES app_user(id),
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    UNIQUE (routine_id, version),
    FOREIGN KEY (tenant_id, routine_id) REFERENCES routine(tenant_id, id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, content_hash) REFERENCES mei_piece(tenant_id, content_hash)
);

CREATE TABLE IF NOT EXISTS routine_round (
    routine_version_id    UUID NOT NULL,
    tenant_id             UUID NOT NULL REFERENCES tenant(id) ON DELETE CASCADE,
    slot                  INTEGER NOT NULL CHECK (slot BETWEEN 1 AND 14),
    phase                 TEXT NOT NULL CHECK (phase IN ('warmup', 'core', 'cooldown')),
    exercise_id           UUID NOT NULL REFERENCES exercise(id),
    seconds               INTEGER NOT NULL CHECK (seconds >= 30),
    bpm_start             INTEGER NOT NULL CHECK (bpm_start BETWEEN 30 AND 300),
    bpm_end               INTEGER NOT NULL CHECK (bpm_end BETWEEN 30 AND 300),
    tempo_profile         TEXT NOT NULL CHECK (tempo_profile IN ('steady', 'conservative', 'standard', 'challenge')),
    locked                BOOLEAN NOT NULL DEFAULT false,
    PRIMARY KEY (routine_version_id, slot),
    FOREIGN KEY (tenant_id, routine_version_id) REFERENCES routine_version(tenant_id, id) ON DELETE CASCADE
);

-- =============================================================================
-- 3. ASSIGNMENTS, PRACTICE SESSIONS & PROGRESSION RESULTS
-- =============================================================================

CREATE TABLE IF NOT EXISTS assignment (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id             UUID NOT NULL REFERENCES tenant(id) ON DELETE CASCADE,
    routine_version_id    UUID NOT NULL,
    teacher_id            UUID NOT NULL REFERENCES app_user(id),
    student_id            UUID NOT NULL REFERENCES app_user(id),
    due_date              DATE,
    notes                 TEXT NOT NULL DEFAULT '' CHECK (char_length(notes) <= 280),
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, routine_version_id) REFERENCES routine_version(tenant_id, id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, student_id) REFERENCES membership(tenant_id, user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS practice_session (
    id                    UUID PRIMARY KEY, -- Client-generated UUIDv7 for offline-first sync
    tenant_id             UUID NOT NULL REFERENCES tenant(id) ON DELETE CASCADE,
    user_id               UUID NOT NULL REFERENCES app_user(id),
    routine_version_id    UUID NOT NULL,
    started_at            TIMESTAMPTZ NOT NULL,
    completed_at          TIMESTAMPTZ,
    -- Ley 25.326: server stores derived health status (green/amber/red); raw score optional only with consent
    pain_semaphore        TEXT NOT NULL DEFAULT 'green' CHECK (pain_semaphore IN ('green', 'amber', 'red')),
    pain_score_consented  INTEGER CHECK (pain_score_consented IS NULL OR pain_score_consented BETWEEN 0 AND 10),
    pain_body_area        TEXT CHECK (pain_body_area IS NULL OR char_length(pain_body_area) <= 40),
    coaching_text         TEXT CHECK (coaching_text IS NULL OR char_length(coaching_text) <= 600),
    coaching_source       TEXT CHECK (coaching_source IS NULL OR coaching_source IN ('ai', 'template')),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, routine_version_id) REFERENCES routine_version(tenant_id, id)
);

CREATE TABLE IF NOT EXISTS round_result (
    client_result_id      UUID PRIMARY KEY,
    session_id            UUID NOT NULL,
    tenant_id             UUID NOT NULL REFERENCES tenant(id) ON DELETE CASCADE,
    slot                  INTEGER NOT NULL CHECK (slot BETWEEN 1 AND 14),
    technique             TEXT NOT NULL,
    self_rating           TEXT CHECK (self_rating IS NULL OR self_rating IN ('clean', 'almost', 'dirty')),
    accuracy_score        NUMERIC(4, 3) NOT NULL CHECK (accuracy_score BETWEEN 0 AND 1),
    slow_stage_score      NUMERIC(4, 3) CHECK (slow_stage_score IS NULL OR slow_stage_score BETWEEN 0 AND 1),
    timing_dev_ms_p95     NUMERIC(6, 2),
    bpm_target            INTEGER NOT NULL CHECK (bpm_target BETWEEN 30 AND 300),
    bpm_reached           INTEGER NOT NULL CHECK (bpm_reached BETWEEN 30 AND 300),
    next_bpm_target       INTEGER NOT NULL CHECK (next_bpm_target BETWEEN 30 AND 300),
    progression_rule      TEXT NOT NULL,
    recorded_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, session_id) REFERENCES practice_session(tenant_id, id) ON DELETE CASCADE
);

-- =============================================================================
-- 4. AI MODEL REGISTRY, TRANSACTIONAL JOB QUEUE, COST LEDGER & AUDIT LOG
-- =============================================================================

CREATE TABLE IF NOT EXISTS model_endpoint (
    model_key             TEXT PRIMARY KEY CHECK (model_key ~ '^[a-z0-9._:/-]+$'),
    provider              TEXT NOT NULL CHECK (provider IN ('gemini', 'ollama', 'anthropic', 'vllm', 'deterministic')),
    base_model            TEXT NOT NULL,
    lora_adapter          TEXT,
    weights_uri           TEXT,
    weights_sha256        TEXT,
    license               TEXT NOT NULL DEFAULT 'proprietary',
    status                TEXT NOT NULL DEFAULT 'shadow' CHECK (status IN ('shadow', 'canary', 'active', 'retired')),
    canary_pct            INTEGER NOT NULL DEFAULT 0 CHECK (canary_pct BETWEEN 0 AND 100),
    capabilities          JSONB NOT NULL DEFAULT '{"structured_output": true, "embed": false}'::jsonb,
    pricing               JSONB NOT NULL DEFAULT '{"input_per_mtok": 0.0, "output_per_mtok": 0.0}'::jsonb,
    eval_scores           JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ai_job (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id             UUID NOT NULL REFERENCES tenant(id) ON DELETE CASCADE,
    user_id               UUID NOT NULL REFERENCES app_user(id),
    function              TEXT NOT NULL CHECK (function IN ('F1', 'F2', 'F3', 'F4', 'F5', 'F6', 'F7')),
    status                TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'succeeded', 'degraded', 'failed', 'cancelled')),
    stage                 TEXT NOT NULL DEFAULT 'queued',
    progress_pct          INTEGER NOT NULL DEFAULT 0 CHECK (progress_pct BETWEEN 0 AND 100),
    idempotency_key       TEXT NOT NULL,
    request_body_hash     TEXT NOT NULL,
    traceparent           TEXT,
    model_key             TEXT REFERENCES model_endpoint(model_key),
    execution_mode        TEXT NOT NULL DEFAULT 'hybrid_gemini' CHECK (execution_mode IN ('full_local', 'hybrid_gemini')),
    degradation_level     TEXT NOT NULL DEFAULT 'L0' CHECK (degradation_level IN ('L0', 'L1', 'L2')),
    source                TEXT CHECK (source IS NULL OR source IN ('ai', 'template')),
    degraded              BOOLEAN NOT NULL DEFAULT false,
    degraded_reason       TEXT,
    tokens_in             INTEGER NOT NULL DEFAULT 0 CHECK (tokens_in >= 0),
    tokens_out            INTEGER NOT NULL DEFAULT 0 CHECK (tokens_out >= 0),
    latency_ms            INTEGER NOT NULL DEFAULT 0 CHECK (latency_ms >= 0),
    cost_usd              NUMERIC(12, 6) NOT NULL DEFAULT 0 CHECK (cost_usd >= 0),
    payload               JSONB NOT NULL,
    result                JSONB,
    routine_version_id    UUID,
    attempts              INTEGER NOT NULL DEFAULT 0,
    deadline_at           TIMESTAMPTZ NOT NULL,
    lease_until           TIMESTAMPTZ,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, idempotency_key),
    FOREIGN KEY (tenant_id, routine_version_id) REFERENCES routine_version(tenant_id, id)
);

-- Fast transactional queue polling with FOR UPDATE SKIP LOCKED (ADR-08)
CREATE INDEX IF NOT EXISTS idx_ai_job_queue ON ai_job (created_at)
    WHERE status = 'queued';
CREATE INDEX IF NOT EXISTS idx_ai_job_tenant_created ON ai_job (tenant_id, created_at DESC);

CREATE TABLE IF NOT EXISTS ai_cost_ledger (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id             UUID NOT NULL REFERENCES tenant(id) ON DELETE CASCADE,
    job_id                UUID REFERENCES ai_job(id) ON DELETE SET NULL,
    function              TEXT NOT NULL CHECK (function IN ('F1', 'F2', 'F3', 'F4', 'F5', 'F6', 'F7')),
    model_key             TEXT NOT NULL,
    status                TEXT NOT NULL CHECK (status IN ('reserved', 'settled', 'released')),
    reserved_usd          NUMERIC(12, 6) NOT NULL DEFAULT 0 CHECK (reserved_usd >= 0),
    settled_usd           NUMERIC(12, 6) NOT NULL DEFAULT 0 CHECK (settled_usd >= 0),
    tokens_in             INTEGER NOT NULL DEFAULT 0 CHECK (tokens_in >= 0),
    tokens_out            INTEGER NOT NULL DEFAULT 0 CHECK (tokens_out >= 0),
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    settled_at            TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_ai_cost_ledger_tenant_month ON ai_cost_ledger (tenant_id, created_at DESC);

-- Append-only hash-chained audit log (tamper-evident governance)
CREATE TABLE IF NOT EXISTS audit_log (
    seq                   BIGSERIAL PRIMARY KEY,
    tenant_id             UUID REFERENCES tenant(id),
    actor_user_id         UUID REFERENCES app_user(id),
    action                TEXT NOT NULL,
    payload               JSONB NOT NULL DEFAULT '{}'::jsonb,
    prev_hash             TEXT NOT NULL,
    entry_hash            TEXT NOT NULL UNIQUE,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE OR REPLACE FUNCTION mgym_audit_log_immutable() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only; UPDATE and DELETE are forbidden';
END;
$$;

DROP TRIGGER IF EXISTS trg_audit_log_no_mutate ON audit_log;
CREATE TRIGGER trg_audit_log_no_mutate
    BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION mgym_audit_log_immutable();

-- =============================================================================
-- 5. STAGE 0 UNLOGGED RUNTIME TABLES (Replaces Redis in Stage 0 — ADR-14, ADR-16)
-- =============================================================================

CREATE UNLOGGED TABLE IF NOT EXISTS ai_runtime_config (
    id                    SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    execution_mode        TEXT NOT NULL DEFAULT 'hybrid_gemini' CHECK (execution_mode IN ('full_local', 'hybrid_gemini')),
    active_ollama_model   TEXT NOT NULL DEFAULT 'qwen2.5:1.5b' CHECK (active_ollama_model ~ '^[a-z0-9._-]+(:[a-z0-9._-]+)?$'),
    gemini_primary_model  TEXT NOT NULL DEFAULT 'gemini-2.5-flash',
    gemini_fallback_model TEXT NOT NULL DEFAULT 'gemini-2.5-flash-lite',
    kill_switch_active    BOOLEAN NOT NULL DEFAULT false,
    kill_switch_reason    TEXT,
    degradation_override  TEXT NOT NULL DEFAULT 'auto' CHECK (degradation_override IN ('auto', 'L0', 'L1', 'L2')),
    monthly_budget_usd    NUMERIC(10, 4) NOT NULL DEFAULT 10.0000 CHECK (monthly_budget_usd >= 0),
    daily_budget_usd      NUMERIC(10, 4) NOT NULL DEFAULT 1.0000 CHECK (daily_budget_usd >= 0),
    ollama_pull_lock_model TEXT,
    ollama_pull_started_at TIMESTAMPTZ,
    updated_by            TEXT NOT NULL DEFAULT 'system-init',
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO ai_runtime_config (id) VALUES (1) ON CONFLICT (id) DO NOTHING;

CREATE UNLOGGED TABLE IF NOT EXISTS runtime_cache (
    cache_key             TEXT PRIMARY KEY,
    tenant_id             UUID NOT NULL,
    value                 JSONB NOT NULL,
    expires_at            TIMESTAMPTZ NOT NULL,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_runtime_cache_expires ON runtime_cache (expires_at);

CREATE UNLOGGED TABLE IF NOT EXISTS rate_limit_bucket (
    bucket_key            TEXT PRIMARY KEY,
    tenant_id             UUID,
    window_start          TIMESTAMPTZ NOT NULL,
    hit_count             INTEGER NOT NULL DEFAULT 1,
    expires_at            TIMESTAMPTZ NOT NULL
);

CREATE UNLOGGED TABLE IF NOT EXISTS circuit_breaker_state (
    model_key             TEXT PRIMARY KEY,
    state                 TEXT NOT NULL DEFAULT 'closed' CHECK (state IN ('closed', 'open', 'half_open')),
    total_calls_window    INTEGER NOT NULL DEFAULT 0,
    failed_calls_window   INTEGER NOT NULL DEFAULT 0,
    consecutive_failures  INTEGER NOT NULL DEFAULT 0,
    window_started_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    open_until            TIMESTAMPTZ,
    open_backoff_s        INTEGER NOT NULL DEFAULT 30,
    half_open_probes      INTEGER NOT NULL DEFAULT 0,
    half_open_successes   INTEGER NOT NULL DEFAULT 0,
    cooldown_until        TIMESTAMPTZ,
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- =============================================================================
-- 6. ROW LEVEL SECURITY (ENABLE + FORCE ON ALL TENANT TABLES)
-- =============================================================================

-- Tenant-scoped business tables: strict tenant_id == mgym_current_tenant_id()
ALTER TABLE technical_profile ENABLE ROW LEVEL SECURITY;
ALTER TABLE technical_profile FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_technical_profile ON technical_profile;
CREATE POLICY rls_technical_profile ON technical_profile
    USING (tenant_id = mgym_current_tenant_id())
    WITH CHECK (tenant_id = mgym_current_tenant_id());

-- Exercise: global catalog (tenant_id IS NULL) readable by all; tenant-private isolated
ALTER TABLE exercise ENABLE ROW LEVEL SECURITY;
ALTER TABLE exercise FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_exercise_select ON exercise;
CREATE POLICY rls_exercise_select ON exercise FOR SELECT
    USING (tenant_id IS NULL OR tenant_id = mgym_current_tenant_id());
DROP POLICY IF EXISTS rls_exercise_write ON exercise;
CREATE POLICY rls_exercise_write ON exercise FOR INSERT
    WITH CHECK (tenant_id = mgym_current_tenant_id() OR (tenant_id IS NULL AND mgym_is_platform_admin()));
DROP POLICY IF EXISTS rls_exercise_update ON exercise;
CREATE POLICY rls_exercise_update ON exercise FOR UPDATE
    USING (tenant_id = mgym_current_tenant_id() OR (tenant_id IS NULL AND mgym_is_platform_admin()))
    WITH CHECK (tenant_id = mgym_current_tenant_id() OR (tenant_id IS NULL AND mgym_is_platform_admin()));
DROP POLICY IF EXISTS rls_exercise_delete ON exercise;
CREATE POLICY rls_exercise_delete ON exercise FOR DELETE
    USING (tenant_id = mgym_current_tenant_id() OR (tenant_id IS NULL AND mgym_is_platform_admin()));

ALTER TABLE mei_piece ENABLE ROW LEVEL SECURITY;
ALTER TABLE mei_piece FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_mei_piece ON mei_piece;
CREATE POLICY rls_mei_piece ON mei_piece
    USING (tenant_id = mgym_current_tenant_id())
    WITH CHECK (tenant_id = mgym_current_tenant_id());

ALTER TABLE routine ENABLE ROW LEVEL SECURITY;
ALTER TABLE routine FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_routine ON routine;
CREATE POLICY rls_routine ON routine
    USING (tenant_id = mgym_current_tenant_id())
    WITH CHECK (tenant_id = mgym_current_tenant_id());

ALTER TABLE routine_version ENABLE ROW LEVEL SECURITY;
ALTER TABLE routine_version FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_routine_version ON routine_version;
CREATE POLICY rls_routine_version ON routine_version
    USING (tenant_id = mgym_current_tenant_id())
    WITH CHECK (tenant_id = mgym_current_tenant_id());

ALTER TABLE routine_round ENABLE ROW LEVEL SECURITY;
ALTER TABLE routine_round FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_routine_round ON routine_round;
CREATE POLICY rls_routine_round ON routine_round
    USING (tenant_id = mgym_current_tenant_id())
    WITH CHECK (tenant_id = mgym_current_tenant_id());

ALTER TABLE assignment ENABLE ROW LEVEL SECURITY;
ALTER TABLE assignment FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_assignment ON assignment;
CREATE POLICY rls_assignment ON assignment
    USING (tenant_id = mgym_current_tenant_id())
    WITH CHECK (tenant_id = mgym_current_tenant_id());

ALTER TABLE practice_session ENABLE ROW LEVEL SECURITY;
ALTER TABLE practice_session FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_practice_session ON practice_session;
CREATE POLICY rls_practice_session ON practice_session
    USING (tenant_id = mgym_current_tenant_id())
    WITH CHECK (tenant_id = mgym_current_tenant_id());

ALTER TABLE round_result ENABLE ROW LEVEL SECURITY;
ALTER TABLE round_result FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_round_result ON round_result;
CREATE POLICY rls_round_result ON round_result
    USING (tenant_id = mgym_current_tenant_id())
    WITH CHECK (tenant_id = mgym_current_tenant_id());

ALTER TABLE ai_job ENABLE ROW LEVEL SECURITY;
ALTER TABLE ai_job FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_ai_job ON ai_job;
CREATE POLICY rls_ai_job ON ai_job
    USING (tenant_id = mgym_current_tenant_id() OR mgym_is_platform_admin())
    WITH CHECK (tenant_id = mgym_current_tenant_id() OR mgym_is_platform_admin());

ALTER TABLE ai_cost_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE ai_cost_ledger FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_ai_cost_ledger ON ai_cost_ledger;
CREATE POLICY rls_ai_cost_ledger ON ai_cost_ledger
    USING (tenant_id = mgym_current_tenant_id() OR mgym_is_platform_admin())
    WITH CHECK (tenant_id = mgym_current_tenant_id() OR mgym_is_platform_admin());

ALTER TABLE runtime_cache ENABLE ROW LEVEL SECURITY;
ALTER TABLE runtime_cache FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_runtime_cache ON runtime_cache;
CREATE POLICY rls_runtime_cache ON runtime_cache
    USING (tenant_id = mgym_current_tenant_id())
    WITH CHECK (tenant_id = mgym_current_tenant_id());

ALTER TABLE membership ENABLE ROW LEVEL SECURITY;
ALTER TABLE membership FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_membership ON membership;
CREATE POLICY rls_membership ON membership
    USING (tenant_id = mgym_current_tenant_id() OR mgym_is_platform_admin())
    WITH CHECK (tenant_id = mgym_current_tenant_id() OR mgym_is_platform_admin());

-- =============================================================================
-- 7. LEAST-PRIVILEGE GRANTS FOR NON-BYPASSRLS APP ROLE (mgym_app)
-- =============================================================================

GRANT USAGE ON SCHEMA public TO mgym_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON
    tenant, app_user, membership, technical_profile,
    exercise, mei_piece, routine, routine_version, routine_round,
    assignment, practice_session, round_result,
    model_endpoint, ai_job, ai_cost_ledger,
    ai_runtime_config, runtime_cache, rate_limit_bucket, circuit_breaker_state
TO mgym_app;

-- audit_log is strictly append-only even at privilege level
GRANT SELECT, INSERT ON audit_log TO mgym_app;
GRANT USAGE, SELECT ON SEQUENCE audit_log_seq_seq TO mgym_app;
