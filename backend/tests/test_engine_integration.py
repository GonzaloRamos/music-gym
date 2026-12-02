"""Integration tests verifying direct backend <-> canonical `music_engine` integration (ADR-15)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.ai.gateway import AIGateway
from app.ai.ollama_adapter import OllamaAdapter
from app.ai.pipeline import AIPipeline
from app.core.config import Settings
from app.db.memory_repo import MemoryRepository
from app.db.seed_data import TENANT_A_ID, USER_LUCIA_ID
from app.engine_bridge import HAS_REAL_ENGINE, PRESET_ROUTINE_SPECS, build_template_routine
from app.security.mei_guard import validate_mei_safety
from app.security.prompt_guard import validate_against_schema
from tests.conftest import login_as


def test_real_music_engine_is_active_and_all_8_presets_validate(mem_repo: MemoryRepository) -> None:
    assert HAS_REAL_ENGINE is True, "music_engine should be installed in backend/.venv"
    profile = mem_repo.profiles[(TENANT_A_ID, USER_LUCIA_ID)]
    catalog = list(mem_repo.exercises.values())

    for preset in PRESET_ROUTINE_SPECS:
        resolved = build_template_routine(
            constraints={"total_minutes": preset["minutes"]},
            profile=profile,
            catalog_exercises=catalog,
            slug=preset["slug"],
        )
        assert resolved.violations == [], f"Violations in {preset['slug']}: {resolved.violations}"
        assert validate_mei_safety(resolved.mei_xml, verify_hash=True).valid is True
        assert validate_against_schema(resolved.manifest, "manifest.v1.json") == []


@pytest.mark.asyncio
async def test_f1_pipeline_plan_v1_resolves_through_real_music_engine(
    test_settings: Settings, mem_repo: MemoryRepository
) -> None:
    await mem_repo.update_ai_runtime_config({"execution_mode": "full_local"}, updated_by="admin")
    plan_v1_payload = {
        "schema_version": "plan.v1",
        "intent": "generate",
        "constraints": {
            "total_minutes": 30,
            "level": "intermediate",
            "focus": ["alt_picking", "scales_3nps"],
            "key": "A",
        },
        "rounds": [
            {"slot": 1, "phase": "warmup", "candidate": "c01", "weight": 2, "tempo_profile": "steady", "key": "A", "label": None},
            {"slot": 2, "phase": "core", "candidate": "c03", "weight": 3, "tempo_profile": "standard", "key": "A", "label": None},
            {"slot": 3, "phase": "core", "candidate": "c04", "weight": 3, "tempo_profile": "standard", "key": "A", "label": None},
            {"slot": 4, "phase": "cooldown", "candidate": "c08", "weight": 1, "tempo_profile": "steady", "key": "A", "label": None},
        ],
        "ops": [],
        "unresolved": [],
        "rationale": "Sesión balanceada de púa alternada y escalas 3NPS en La.",
    }

    def _ol_plan_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "qwen2.5:1.5b",
                "message": {"role": "assistant", "content": json.dumps(plan_v1_payload)},
                "prompt_eval_count": 210,
                "eval_count": 140,
            },
        )

    gw = AIGateway(
        mem_repo,
        settings=test_settings,
        ollama=OllamaAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_ol_plan_handler))),
    )
    profile = await mem_repo.get_technical_profile(TENANT_A_ID, USER_LUCIA_ID)
    catalog = await mem_repo.list_exercises(TENANT_A_ID)
    out = await AIPipeline(gw).run_f1_generate(
        tenant_id=TENANT_A_ID,
        trace_id="f1-real-engine",
        raw_prompt="Quiero 30 minutos de púa alternada y escalas 3NPS en A",
        instrument="guitar_6",
        tuning="E_standard",
        profile=profile,
        catalog_exercises=catalog,
    )
    assert out.decision.succeeded is True
    assert out.decision.provider == "ollama"
    assert out.resolved.violations == []
    assert validate_mei_safety(out.resolved.mei_xml, verify_hash=True).valid is True
    assert validate_against_schema(out.resolved.manifest, "manifest.v1.json") == []


@pytest.mark.asyncio
async def test_url_encoded_model_key_promote_matches_frontend_client(client: httpx.AsyncClient) -> None:
    admin_hdrs = await login_as(client, "admin@musicgym.demo")
    resp = await client.post(
        "/v1/admin/models/ollama%3Aqwen2.5%3A1.5b:promote",
        json={"target_status": "active", "canary_pct": 100, "reason": "Frontend URL encoding parity check"},
        headers=admin_hdrs,
    )
    assert resp.status_code == 200
    assert resp.json()["model_key"] == "ollama:qwen2.5:1.5b"
    assert resp.json()["status"] == "active"
