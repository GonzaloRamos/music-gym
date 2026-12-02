"""Deterministic Stage 0 Demo Seed Constants (shared by PostgreSQL seed.py and test MemoryRepository)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from typing import Any
from uuid import UUID

# Fixed Deterministic UUIDs per contracts/db/schema_rls.sql
TENANT_PLATFORM_ID = UUID("11111111-1111-4111-8111-111111111100")
TENANT_A_ID = UUID("11111111-1111-4111-8111-111111111101")
TENANT_B_ID = UUID("11111111-1111-4111-8111-111111111102")

USER_LUCIA_ID = UUID("22222222-2222-4222-8222-222222222201")
USER_LAURA_ID = UUID("22222222-2222-4222-8222-222222222202")
USER_TOMAS_ID = UUID("22222222-2222-4222-8222-222222222203")
USER_ADMIN_ID = UUID("22222222-2222-4222-8222-222222222204")

SEED_NAMESPACE = UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


def deterministic_uuid(key: str) -> UUID:
    return uuid.uuid5(SEED_NAMESPACE, f"music-gym:{key}")


def hash_local_password(password: str, salt: str | None = None) -> str:
    salt_val = salt if salt else secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_val.encode("utf-8"), 100_000)
    return f"pbkdf2_sha256${salt_val}${dk.hex()}"


def verify_local_password(password: str | None, stored_hash: str | None) -> bool:
    if not password or not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "pbkdf2_sha256" or not parts[1] or not parts[2]:
        return False
    _, salt, expected_hex = parts
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return hmac.compare_digest(dk.hex(), expected_hex)


DEMO_USER_PASSWORDS: dict[str, str] = {
    "lucia@musicgym.demo": "Lucia2026!",
    "laura@musicgym.demo": "Laura2026!",
    "tomas@musicgym.demo": "Tomas2026!",
    "admin@musicgym.demo": "Admin2026!",
}


def seed_password_hash_for_user(email: str) -> str:
    raw_pw = DEMO_USER_PASSWORDS[email]
    user_salt = hashlib.sha256(f"mgym-user-salt:{email}".encode("utf-8")).hexdigest()[:32]
    return hash_local_password(raw_pw, salt=user_salt)


DEMO_TENANTS: list[dict[str, Any]] = [
    {
        "id": TENANT_PLATFORM_ID,
        "kind": "school",
        "name": "Music Gym Platform Ops",
        "plan": "school",
        "ai_budget_usd_month": 10.0,
        "monthly_ai_quota": 500,
    },
    {
        "id": TENANT_A_ID,
        "kind": "teacher",
        "name": "Estudio Prof. Laura Méndez",
        "plan": "teacher",
        "ai_budget_usd_month": 2.0,
        "monthly_ai_quota": 60,
    },
    {
        "id": TENANT_B_ID,
        "kind": "personal",
        "name": "Espacio Personal Tomás",
        "plan": "premium",
        "ai_budget_usd_month": 1.0,
        "monthly_ai_quota": 40,
    },
]

DEMO_USERS: list[dict[str, Any]] = [
    {
        "id": USER_LUCIA_ID,
        "oidc_subject": "local|lucia",
        "email": "lucia@musicgym.demo",
        "display_name": "Lucía Fernández",
        "tenant_id": TENANT_A_ID,
        "role": "student",
        "locale": "es-AR",
        "note_naming": "cde",
        "instrument": "guitar_6",
        "tuning": "E_standard",
        "level": "intermediate",
        "minutes_per_day": 30,
        "weekly_goal_sessions": 4,
    },
    {
        "id": USER_LAURA_ID,
        "oidc_subject": "local|laura",
        "email": "laura@musicgym.demo",
        "display_name": "Prof. Laura Méndez",
        "tenant_id": TENANT_A_ID,
        "role": "teacher",
        "locale": "es-AR",
        "note_naming": "cde",
        "instrument": "guitar_6",
        "tuning": "E_standard",
        "level": "advanced",
        "minutes_per_day": 45,
        "weekly_goal_sessions": 5,
    },
    {
        "id": USER_TOMAS_ID,
        "oidc_subject": "local|tomas",
        "email": "tomas@musicgym.demo",
        "display_name": "Tomás Ríos",
        "tenant_id": TENANT_B_ID,
        "role": "owner",
        "locale": "es-AR",
        "note_naming": "doremi",
        "instrument": "bass_4",
        "tuning": "bass_4_standard",
        "level": "intermediate",
        "minutes_per_day": 30,
        "weekly_goal_sessions": 3,
    },
    {
        "id": USER_ADMIN_ID,
        "oidc_subject": "local|admin",
        "email": "admin@musicgym.demo",
        "display_name": "Admin Gonzalo",
        "tenant_id": TENANT_PLATFORM_ID,
        "role": "platform_admin",
        "locale": "es-AR",
        "note_naming": "cde",
        "instrument": "guitar_6",
        "tuning": "E_standard",
        "level": "advanced",
        "minutes_per_day": 30,
        "weekly_goal_sessions": 3,
    },
]

DEFAULT_CLEAN_NPS: dict[str, float] = {
    "alt_picking": 5.5,
    "subdiv_switch": 5.0,
    "scales_3nps": 5.2,
    "intervals": 4.8,
    "chromatic": 5.5,
    "string_skipping": 4.5,
    "sweep": 4.5,
    "legato": 5.0,
    "chord_arpeggio": 3.5,
    "bass_fundamentals": 4.0,
}

SEED_MODEL_ENDPOINTS: list[dict[str, Any]] = [
    {
        "model_key": "gemini:gemini-2.5-flash",
        "provider": "gemini",
        "base_model": "gemini-2.5-flash",
        "license": "proprietary",
        "status": "active",
        "canary_pct": 100,
        "capabilities": {"structured_output": True, "embed": False},
        "pricing": {"input_per_mtok": 0.15, "output_per_mtok": 0.60},
        "eval_scores": {"plan_v1_valid": 0.99, "f7_accuracy": 0.98},
    },
    {
        "model_key": "gemini:gemini-2.5-flash-lite",
        "provider": "gemini",
        "base_model": "gemini-2.5-flash-lite",
        "license": "proprietary",
        "status": "active",
        "canary_pct": 100,
        "capabilities": {"structured_output": True, "embed": False},
        "pricing": {"input_per_mtok": 0.075, "output_per_mtok": 0.30},
        "eval_scores": {"plan_v1_valid": 0.97, "f7_accuracy": 0.95},
    },
    {
        "model_key": "ollama:qwen2.5:1.5b",
        "provider": "ollama",
        "base_model": "qwen2.5:1.5b",
        "license": "Apache-2.0",
        "status": "active",
        "canary_pct": 100,
        "capabilities": {"structured_output": True, "embed": False},
        "pricing": {"input_per_mtok": 0.0, "output_per_mtok": 0.0},
        "eval_scores": {"plan_v1_valid": 0.94, "f7_accuracy": 0.92},
    },
    {
        "model_key": "ollama:llama3.2:1b",
        "provider": "ollama",
        "base_model": "llama3.2:1b",
        "license": "Llama-3.2",
        "status": "canary",
        "canary_pct": 25,
        "capabilities": {"structured_output": True, "embed": False},
        "pricing": {"input_per_mtok": 0.0, "output_per_mtok": 0.0},
        "eval_scores": {"plan_v1_valid": 0.89, "f7_accuracy": 0.88},
    },
    {
        "model_key": "ollama:gemma3:1b",
        "provider": "ollama",
        "base_model": "gemma3:1b",
        "license": "Gemma",
        "status": "shadow",
        "canary_pct": 0,
        "capabilities": {"structured_output": True, "embed": False},
        "pricing": {"input_per_mtok": 0.0, "output_per_mtok": 0.0},
        "eval_scores": {"plan_v1_valid": 0.90, "f7_accuracy": 0.89},
    },
    {
        "model_key": "ollama:llama3.2:3b",
        "provider": "ollama",
        "base_model": "llama3.2:3b",
        "license": "Llama-3.2",
        "status": "shadow",
        "canary_pct": 0,
        "capabilities": {"structured_output": True, "embed": False},
        "pricing": {"input_per_mtok": 0.0, "output_per_mtok": 0.0},
        "eval_scores": {"plan_v1_valid": 0.95, "f7_accuracy": 0.93},
    },
    {
        "model_key": "ollama:qwen2.5:3b",
        "provider": "ollama",
        "base_model": "qwen2.5:3b",
        "license": "Apache-2.0",
        "status": "shadow",
        "canary_pct": 0,
        "capabilities": {"structured_output": True, "embed": False},
        "pricing": {"input_per_mtok": 0.0, "output_per_mtok": 0.0},
        "eval_scores": {"plan_v1_valid": 0.96, "f7_accuracy": 0.95},
    },
    {
        "model_key": "ollama:phi3:mini",
        "provider": "ollama",
        "base_model": "phi3:mini",
        "license": "MIT",
        "status": "shadow",
        "canary_pct": 0,
        "capabilities": {"structured_output": True, "embed": False},
        "pricing": {"input_per_mtok": 0.0, "output_per_mtok": 0.0},
        "eval_scores": {"plan_v1_valid": 0.93, "f7_accuracy": 0.92},
    },
    {
        "model_key": "deterministic:l2-template",
        "provider": "deterministic",
        "base_model": "music_engine-1.0.0",
        "license": "original",
        "status": "active",
        "canary_pct": 100,
        "capabilities": {"structured_output": True, "embed": False},
        "pricing": {"input_per_mtok": 0.0, "output_per_mtok": 0.0},
        "eval_scores": {"invariants_i1_i15": 1.0},
    },
]
