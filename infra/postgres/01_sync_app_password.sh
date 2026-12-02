#!/usr/bin/env bash
# ==============================================================================
# Syncs the `mgym_app` role password with POSTGRES_APP_PASSWORD during initial
# container bootstrap (safe parameterized SQL via psql variables).
# ==============================================================================
set -euo pipefail

if [[ -n "${POSTGRES_APP_PASSWORD:-}" ]]; then
    psql -v ON_ERROR_STOP=1 \
         --username "${POSTGRES_USER:-mgym_admin}" \
         --dbname "${POSTGRES_DB:-music_gym}" \
         -v app_pw="${POSTGRES_APP_PASSWORD}" <<'EOSQL'
SELECT format('ALTER ROLE mgym_app WITH PASSWORD %L', :'app_pw') \gexec
EOSQL
fi
