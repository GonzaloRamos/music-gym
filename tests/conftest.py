"""Shared fixtures and helpers for Music Gym adversarial QA verification suites.

All tests execute live against the Stage 0 Docker Compose stack (http://localhost:8080)
and PostgreSQL 16 (127.0.0.1:5433) without mutating any production source files.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from jsonschema import Draft202012Validator

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTRACTS_DIR = REPO_ROOT / "contracts"
SCHEMAS_DIR = CONTRACTS_DIR / "schemas"
ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"
SCREENSHOTS_DIR = ARTIFACTS_DIR / "screenshots"

# Fixed deterministic demo UUIDs per contracts/db/schema_rls.sql
TENANT_PLATFORM_ID = "11111111-1111-4111-8111-111111111100"
TENANT_A_ID = "11111111-1111-4111-8111-111111111101"
TENANT_B_ID = "11111111-1111-4111-8111-111111111102"

USER_LUCIA_ID = "22222222-2222-4222-8222-222222222201"
USER_LAURA_ID = "22222222-2222-4222-8222-222222222202"
USER_TOMAS_ID = "22222222-2222-4222-8222-222222222203"
USER_ADMIN_ID = "22222222-2222-4222-8222-222222222204"

PERSONA_EMAILS = {
    "lucia": "lucia@musicgym.demo",
    "laura": "laura@musicgym.demo",
    "tomas": "tomas@musicgym.demo",
    "admin": "admin@musicgym.demo",
}

PERSONA_PASSWORDS = {
    "lucia": "Lucia2026!",
    "laura": "Laura2026!",
    "tomas": "Tomas2026!",
    "admin": "Admin2026!",
    "lucia@musicgym.demo": "Lucia2026!",
    "laura@musicgym.demo": "Laura2026!",
    "tomas@musicgym.demo": "Tomas2026!",
    "admin@musicgym.demo": "Admin2026!",
}

TENANT_RLS_TABLES = (
    "technical_profile",
    "exercise",
    "mei_piece",
    "routine",
    "routine_version",
    "routine_round",
    "assignment",
    "practice_session",
    "round_result",
    "ai_job",
    "ai_cost_ledger",
    "runtime_cache",
    "membership",
)


def _read_dotenv() -> dict[str, str]:
    """Read repo .env if present (never log values!)."""
    env_path = REPO_ROOT / ".env"
    data: dict[str, str] = {}
    if not env_path.is_file():
        return data
    for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip().strip('"').strip("'")
    return data


_DOTENV = _read_dotenv()


def _cfg(key: str, default: str) -> str:
    return os.environ.get(key) or _DOTENV.get(key) or default


BASE_URL = os.environ.get("MGYM_BASE_URL") or f"http://localhost:{_cfg('CADDY_HTTP_PORT', '8080')}"

PG_HOST = os.environ.get("MGYM_PG_HOST", "127.0.0.1")
PG_PORT = _cfg("POSTGRES_HOST_PORT", "5433")
PG_DB = _cfg("POSTGRES_DB", "music_gym")
PG_ADMIN_USER = _cfg("POSTGRES_USER", "mgym_admin")
PG_ADMIN_PASS = _cfg("POSTGRES_PASSWORD", "change-me-postgres-admin")
PG_APP_USER = _cfg("POSTGRES_APP_USER", "mgym_app")
PG_APP_PASS = _cfg("POSTGRES_APP_PASSWORD", "change-me-postgres-app")

PG_ADMIN_DSN = os.environ.get(
    "MGYM_PG_ADMIN_DSN",
    f"postgresql://{PG_ADMIN_USER}:{PG_ADMIN_PASS}@{PG_HOST}:{PG_PORT}/{PG_DB}",
)
PG_APP_DSN = os.environ.get(
    "MGYM_PG_APP_DSN",
    f"postgresql://{PG_APP_USER}:{PG_APP_PASS}@{PG_HOST}:{PG_PORT}/{PG_DB}",
)


def load_schema_validator(schema_name: str) -> Draft202012Validator:
    schema_path = SCHEMAS_DIR / schema_name
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def assert_matches_schema(payload: dict[str, Any], schema_name: str) -> None:
    validator = load_schema_validator(schema_name)
    errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    assert not errors, f"Schema validation failed for {schema_name}: " + "; ".join(
        f"{'.'.join(str(p) for p in err.path) or '$'}: {err.message}" for err in errors[:10]
    )


def login_persona(client: httpx.Client, persona_key: str, password: str | None = None) -> dict[str, Any]:
    email = PERSONA_EMAILS.get(persona_key, persona_key)
    pwd = password if password is not None else PERSONA_PASSWORDS[persona_key]
    resp = client.post("/v1/auth/login", json={"identifier": email, "password": pwd})
    assert resp.status_code == 200, f"Login failed for {email}: {resp.status_code} {resp.text}"
    body = resp.json()
    assert body.get("token_type") == "Bearer"
    assert body.get("access_token")
    return {
        "token": body["access_token"],
        "user": body["user"],
        "headers": {"Authorization": f"Bearer {body['access_token']}"},
    }


def wait_for_job(
    client: httpx.Client,
    headers: dict[str, str],
    job_id: str,
    timeout_s: float = 90.0,
) -> dict[str, Any]:
    """Poll GET /v1/jobs/{job_id} until terminal state."""
    deadline = time.monotonic() + timeout_s
    last_body: dict[str, Any] = {}
    while time.monotonic() < deadline:
        resp = client.get(f"/v1/jobs/{job_id}", headers=headers)
        assert resp.status_code == 200, f"Job poll failed: {resp.status_code} {resp.text}"
        last_body = resp.json()
        if last_body.get("status") in ("succeeded", "degraded", "failed", "cancelled"):
            return last_body
        time.sleep(0.5)
    raise TimeoutError(f"Job {job_id} did not finish within {timeout_s}s; last={last_body}")


@pytest.fixture(scope="session")
def http_client() -> httpx.Client:
    with httpx.Client(base_url=BASE_URL, timeout=60.0) as client:
        yield client


@pytest.fixture(scope="session")
def lucia_auth(http_client: httpx.Client) -> dict[str, Any]:
    return login_persona(http_client, "lucia")


@pytest.fixture(scope="session")
def laura_auth(http_client: httpx.Client) -> dict[str, Any]:
    return login_persona(http_client, "laura")


@pytest.fixture(scope="session")
def tomas_auth(http_client: httpx.Client) -> dict[str, Any]:
    return login_persona(http_client, "tomas")


@pytest.fixture(scope="session")
def admin_auth(http_client: httpx.Client) -> dict[str, Any]:
    return login_persona(http_client, "admin")


@pytest.fixture(scope="function")
def pg_admin_conn() -> psycopg.Connection:
    with psycopg.connect(PG_ADMIN_DSN, autocommit=False) as conn:
        yield conn
        conn.rollback()


@pytest.fixture(scope="function")
def pg_app_conn() -> psycopg.Connection:
    with psycopg.connect(PG_APP_DSN, autocommit=False) as conn:
        yield conn
        conn.rollback()
