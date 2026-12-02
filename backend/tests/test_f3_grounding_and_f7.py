"""Tests for F3 Numeric Grounding Guardrail and F7 Deterministic Theory Solver."""

from __future__ import annotations

import json

import httpx
import pytest

from app.ai.gateway import AIGateway
from app.ai.ollama_adapter import OllamaAdapter
from app.ai.pipeline import AIPipeline
from app.core.config import Settings
from app.db.memory_repo import MemoryRepository
from app.db.seed_data import TENANT_A_ID
from tests.conftest import login_as


@pytest.mark.asyncio
async def test_f3_coaching_accepts_grounded_numbers_and_rejects_hallucinated_numbers(
    test_settings: Settings, mem_repo: MemoryRepository
) -> None:
    await mem_repo.update_ai_runtime_config({"execution_mode": "full_local"}, updated_by="admin")

    # Case 1: Every number in LLM coaching matches solver metrics (4, 92, 103)
    def _grounded_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": "Completaste 4 rondas con 92% de precisión. Tu próximo objetivo sube a 103 BPM.",
                },
                "prompt_eval_count": 40,
                "eval_count": 25,
            },
        )

    gw_ok = AIGateway(
        mem_repo,
        settings=test_settings,
        ollama=OllamaAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_grounded_handler))),
    )
    out_ok = await AIPipeline(gw_ok).run_f3_coaching(
        tenant_id=TENANT_A_ID,
        trace_id="f3-ok",
        rounds_completed=4,
        avg_accuracy_pct=92,
        next_bpm=103,
        pain_semaphore="green",
        medical_advisory=False,
        weekly_sessions=2,
        weekly_goal=4,
    )
    assert out_ok.coaching_source == "ai"
    assert out_ok.degraded is False
    assert "103 BPM" in out_ok.coaching_text

    # Case 2: LLM hallucinates ungrounded number (185 BPM) -> must fall back to deterministic template!
    def _hallucinated_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": "Excelente sesión, mañana practicá 45 minutos a 185 BPM.",
                },
                "prompt_eval_count": 40,
                "eval_count": 25,
            },
        )

    gw_bad = AIGateway(
        mem_repo,
        settings=test_settings,
        ollama=OllamaAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_hallucinated_handler))),
    )
    out_bad = await AIPipeline(gw_bad).run_f3_coaching(
        tenant_id=TENANT_A_ID,
        trace_id="f3-bad",
        rounds_completed=4,
        avg_accuracy_pct=92,
        next_bpm=103,
        pain_semaphore="green",
        medical_advisory=False,
        weekly_sessions=2,
        weekly_goal=4,
    )
    assert out_bad.coaching_source == "template"
    assert out_bad.degraded is True
    assert out_bad.degraded_reason == "f3_numeric_grounding_failed"
    assert "185" not in out_bad.coaching_text
    assert "103" in out_bad.coaching_text


@pytest.mark.asyncio
async def test_f7_theory_query_structured_and_deterministic_fallback(client: httpx.AsyncClient) -> None:
    lucia_hdrs = await login_as(client, "lucia@musicgym.demo")

    # 1. Structured guided fallback (Gb ionian 7-letter heptatonic spelling)
    resp1 = await client.post(
        "/v1/theory:query",
        json={
            "question": "Notas de Gb mayor",
            "note_naming": "cde",
            "structured_fallback": {
                "schema_version": "consulta.v1",
                "op": "escala_notas",
                "acorde": None,
                "escala": {"raiz": "Gb", "tipo": "ionian"},
                "nota_origen": None,
                "nota_destino": None,
                "instrumento": "guitar_6",
                "afinacion": "E_standard",
                "unresolved": [],
            },
        },
        headers=lucia_hdrs,
    )
    assert resp1.status_code == 200
    d1 = resp1.json()
    assert d1["answer"]["notes_cde"] == ["Gb", "Ab", "Bb", "Cb", "Db", "Eb", "F"]
    assert d1["answer"]["distinct_letter_count"] == 7

    # 2. A7b9 vs A diminished_hw compatibility via natural language fallback
    resp2 = await client.post(
        "/v1/theory:query",
        json={"question": "¿Es compatible A7b9 sobre escala A diminished_hw?", "note_naming": "doremi"},
        headers=lucia_hdrs,
    )
    assert resp2.status_code == 200
    d2 = resp2.json()
    assert d2["source"] == "deterministic_parser"
    assert d2["answer"]["compatible"] is True
    assert "La" in d2["answer_text"] and "compatible" in d2["answer_text"].lower()
