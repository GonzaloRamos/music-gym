"""Tests for ADR-16 Hybrid Gemini -> Fallback -> Local Ollama -> L2 Cascade, Circuit Breaker & FinOps."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.ai.gateway import AIGateway
from app.ai.gemini_adapter import GeminiAdapter
from app.ai.ollama_adapter import OllamaAdapter
from app.core.config import Settings
from app.db.memory_repo import MemoryRepository
from app.db.seed_data import TENANT_A_ID


def _gemini_ok_response(payload_dict: dict[str, Any], prompt_tokens: int = 120, out_tokens: int = 80) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {"parts": [{"text": json.dumps(payload_dict)}]},
                }
            ],
            "usageMetadata": {
                "promptTokenCount": prompt_tokens,
                "candidatesTokenCount": out_tokens,
            },
        },
    )


def _ollama_ok_response(payload_dict: dict[str, Any], prompt_tokens: int = 95, out_tokens: int = 60) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "qwen2.5:1.5b",
            "message": {"role": "assistant", "content": json.dumps(payload_dict)},
            "prompt_eval_count": prompt_tokens,
            "eval_count": out_tokens,
        },
    )


@pytest.mark.asyncio
async def test_full_local_mode_makes_zero_cloud_calls(test_settings: Settings, mem_repo: MemoryRepository) -> None:
    await mem_repo.update_ai_runtime_config({"execution_mode": "full_local"}, updated_by="admin@musicgym.demo")
    gemini_calls: list[str] = []
    ollama_calls: list[str] = []

    def _gem_handler(req: httpx.Request) -> httpx.Response:
        gemini_calls.append(str(req.url))
        return _gemini_ok_response({"ok": True})

    def _ol_handler(req: httpx.Request) -> httpx.Response:
        ollama_calls.append(str(req.url))
        return _ollama_ok_response({"ok": True})

    gw = AIGateway(
        mem_repo,
        settings=test_settings,
        gemini=GeminiAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_gem_handler))),
        ollama=OllamaAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_ol_handler))),
        retry_base_delay_s=0.001,
    )
    decision = await gw.execute(
        function="F7",
        tenant_id=TENANT_A_ID,
        trace_id="trace-full-local",
        system_prompt="sys",
        user_prompt="user",
    )
    assert decision.succeeded is True
    assert decision.provider == "ollama"
    assert decision.model == "qwen2.5:1.5b"
    assert decision.cost_usd == 0.0
    assert decision.data_egress is False
    assert decision.tokens_in == 95
    assert decision.tokens_out == 60
    assert len(gemini_calls) == 0  # STRICT INVARIANT: zero outbound cloud egress!
    assert len(ollama_calls) == 1


@pytest.mark.asyncio
async def test_hybrid_gemini_primary_fallback_to_ollama_cascade(
    test_settings: Settings, mem_repo: MemoryRepository
) -> None:
    gem_models_tried: list[str] = []

    def _gem_handler(req: httpx.Request) -> httpx.Response:
        gem_models_tried.append(req.url.path)
        if "gemini-2.5-flash-lite" in req.url.path:
            return httpx.Response(429, json={"error": "rate limited"})
        return httpx.Response(503, json={"error": "unavailable"})

    def _ol_handler(req: httpx.Request) -> httpx.Response:
        return _ollama_ok_response({"ok": True})

    gw = AIGateway(
        mem_repo,
        settings=test_settings,
        gemini=GeminiAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_gem_handler))),
        ollama=OllamaAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_ol_handler))),
        retry_base_delay_s=0.001,
    )
    decision = await gw.execute(
        function="F1",
        tenant_id=TENANT_A_ID,
        trace_id="trace-cascade",
        system_prompt="sys",
        user_prompt="user",
    )
    assert decision.succeeded is True
    assert decision.provider == "ollama"
    assert decision.degraded is True
    assert decision.cost_usd == 0.0
    assert decision.data_egress is False
    tiers = [step["tier"] for step in decision.fallback_chain_trace]
    assert tiers == [
        "gemini:gemini-2.5-flash",
        "gemini:gemini-2.5-flash-lite",
        "ollama:qwen2.5:1.5b",
    ]
    # Primary & fallback each tried initial + 1 retry on retryable 503/429
    assert len(gem_models_tried) == 4


@pytest.mark.asyncio
async def test_hybrid_cascade_all_fail_lands_on_deterministic_l2(
    test_settings: Settings, mem_repo: MemoryRepository
) -> None:
    def _fail_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network down")

    gw = AIGateway(
        mem_repo,
        settings=test_settings,
        gemini=GeminiAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_fail_handler))),
        ollama=OllamaAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_fail_handler))),
        retry_base_delay_s=0.001,
    )
    decision = await gw.execute(
        function="F1",
        tenant_id=TENANT_A_ID,
        trace_id="trace-all-fail",
        system_prompt="sys",
        user_prompt="user",
    )
    assert decision.succeeded is False
    assert decision.source == "template"
    assert decision.provider == "deterministic"
    assert decision.degradation_level == "L2"
    assert decision.degraded is True
    assert decision.cost_usd == 0.0
    assert decision.data_egress is False


@pytest.mark.asyncio
async def test_gemini_refusal_and_4xx_are_never_retried(test_settings: Settings, mem_repo: MemoryRepository) -> None:
    calls = {"primary": 0, "fallback": 0}

    def _gem_handler(req: httpx.Request) -> httpx.Response:
        if "gemini-2.5-flash-lite" in req.url.path:
            calls["fallback"] += 1
            return httpx.Response(400, json={"error": "bad request"})
        calls["primary"] += 1
        return httpx.Response(200, json={"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]})

    def _ol_handler(req: httpx.Request) -> httpx.Response:
        return _ollama_ok_response({"ok": True})

    gw = AIGateway(
        mem_repo,
        settings=test_settings,
        gemini=GeminiAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_gem_handler))),
        ollama=OllamaAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_ol_handler))),
        retry_base_delay_s=0.001,
    )
    decision = await gw.execute(
        function="F1",
        tenant_id=TENANT_A_ID,
        trace_id="trace-refusal",
        system_prompt="sys",
        user_prompt="user",
    )
    assert calls["primary"] == 1  # Refusal NOT retried
    assert calls["fallback"] == 1  # 400 NOT retried
    assert decision.provider == "ollama"


@pytest.mark.asyncio
async def test_kill_switch_short_circuits_immediately_to_l2(
    test_settings: Settings, mem_repo: MemoryRepository
) -> None:
    await mem_repo.update_ai_runtime_config(
        {"kill_switch_active": True, "kill_switch_reason": "Incident drill"},
        updated_by="admin@musicgym.demo",
    )
    called = False

    def _should_not_run(req: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return _gemini_ok_response({"ok": True})

    gw = AIGateway(
        mem_repo,
        settings=test_settings,
        gemini=GeminiAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_should_not_run))),
        ollama=OllamaAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_should_not_run))),
        retry_base_delay_s=0.001,
    )
    decision = await gw.execute(
        function="F1",
        tenant_id=TENANT_A_ID,
        trace_id="trace-ks",
        system_prompt="sys",
        user_prompt="user",
    )
    assert called is False
    assert decision.degradation_level == "L2"
    assert decision.degraded_reason == "kill_switch_active"
    assert decision.source == "template"


@pytest.mark.asyncio
async def test_circuit_breaker_opens_after_3_failures_and_skips_model(
    test_settings: Settings, mem_repo: MemoryRepository
) -> None:
    primary_hits = 0

    def _gem_handler(req: httpx.Request) -> httpx.Response:
        nonlocal primary_hits
        if "gemini-2.5-flash-lite" in req.url.path:
            return _gemini_ok_response({"ok": True})
        primary_hits += 1
        return httpx.Response(400, json={"error": "bad"})

    gw = AIGateway(
        mem_repo,
        settings=test_settings,
        gemini=GeminiAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_gem_handler))),
        ollama=OllamaAdapter(test_settings),
        retry_base_delay_s=0.001,
    )
    for i in range(3):
        dec = await gw.execute(
            function="F7", tenant_id=TENANT_A_ID, trace_id=f"cb-{i}", system_prompt="s", user_prompt="u"
        )
        assert dec.model == "gemini-2.5-flash-lite"

    assert primary_hits == 3
    cb_state = await mem_repo.get_circuit_breaker("gemini:gemini-2.5-flash")
    assert cb_state is not None and cb_state["state"] == "open"

    # 4th call must skip primary without calling it
    dec4 = await gw.execute(
        function="F7", tenant_id=TENANT_A_ID, trace_id="cb-4", system_prompt="s", user_prompt="u"
    )
    assert primary_hits == 3
    assert dec4.fallback_chain_trace[0]["outcome"] == "skipped"
    assert dec4.fallback_chain_trace[0]["reason"] == "circuit_open"


@pytest.mark.asyncio
async def test_finops_budget_cap_skips_cloud_and_uses_free_local_ollama(
    test_settings: Settings, mem_repo: MemoryRepository
) -> None:
    await mem_repo.update_ai_runtime_config(
        {"daily_budget_usd": 0.0, "monthly_budget_usd": 0.0},
        updated_by="admin@musicgym.demo",
    )
    gemini_called = False

    def _gem_handler(req: httpx.Request) -> httpx.Response:
        nonlocal gemini_called
        gemini_called = True
        return _gemini_ok_response({"ok": True})

    def _ol_handler(req: httpx.Request) -> httpx.Response:
        return _ollama_ok_response({"ok": True})

    gw = AIGateway(
        mem_repo,
        settings=test_settings,
        gemini=GeminiAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_gem_handler))),
        ollama=OllamaAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_ol_handler))),
        retry_base_delay_s=0.001,
    )
    dec = await gw.execute(
        function="F1", tenant_id=TENANT_A_ID, trace_id="budget-cap", system_prompt="s", user_prompt="u"
    )
    assert gemini_called is False
    assert dec.succeeded is True
    assert dec.provider == "ollama"
    assert dec.cost_usd == 0.0
    assert dec.fallback_chain_trace[0]["reason"] in {
        "global_monthly_budget_exceeded",
        "global_daily_budget_exceeded",
    }
