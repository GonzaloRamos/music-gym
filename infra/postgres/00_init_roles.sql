-- =============================================================================
-- Music Gym — PostgreSQL 16 + pgvector Stage 0 Initialization
-- Executed automatically on fresh PGDATA by docker-entrypoint-initdb.d.
-- Creates required extensions and the non-BYPASSRLS runtime role `mgym_app`.
-- Schema DDL & RLS policies are applied subsequently via backend migrations or
-- `contracts/db/schema_rls.sql`.
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- Restrict default PUBLIC schema creation privileges
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

DO $$
DECLARE
    v_db TEXT := current_database();
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mgym_app') THEN
        CREATE ROLE mgym_app
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS
            PASSWORD 'change-me-postgres-app';
    ELSE
        ALTER ROLE mgym_app
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;

    EXECUTE format('GRANT CONNECT ON DATABASE %I TO mgym_app', v_db);
END
$$;

GRANT USAGE ON SCHEMA public TO mgym_app;

-- Ensure future tables & sequences created by the migration owner (`mgym_admin`)
-- grant least-privilege DML access to `mgym_app` (never DDL / ownership).
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO mgym_app;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO mgym_app;
