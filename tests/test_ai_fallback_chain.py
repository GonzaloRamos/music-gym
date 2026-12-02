"""Live ADR-16 Hybrid/Local AI Fallback Chain & H7 Ollama Model Manager Verification Suite.

Tests live against http://localhost:8080:
1. Full-Local mode (`execution_mode: "full_local"`):
   - Zero cloud egress (`gemini` never in active_fallback_chain or trace), `$0.00` cost.
   - Real Ollama (`qwen2.5:1.5b`) inference on F7 & F1 (or clean L2 fallback if unreachable).
2. Hybrid Gemini mode (`execution_mode: "hybrid_gemini"`, without live Gemini API key):
   - Graceful cascade `gemini_primary -> gemini_fallback -> ollama_local -> deterministic_l2`.
   - Returns HTTP 2xx with complete fallback_chain_trace & live telemetry snapshot.
3. Kill Switch ON:
   - Instant deterministic L2 (`degraded: true`, `kill_switch` reason, `$0.00` cost).
   - Hash-chained `audit_log` integrity (`chain_valid == True`).
   - Restores original runtime AI configuration cleanly in `finally`.
4. H7 Dynamic Ollama Model Manager:
   - `GET /v1/admin/ollama/models` conforms to `ollama_models.v1.json` and contains all 6 curated SLMs.
   - `POST /v1/admin/ollama/pull` rejects invalid/disallowed/injection model names with `422`.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from conftest import assert_matches_schema, wait_for_job

CURATED_6_MODELS = {
    "qwen2.5:1.5b",
    "llama3.2:1b",
    "gemma3:1b",
    "llama3.2:3b",
    "qwen2.5:3b",
    "phi3:mini",
}


@pytest.fixture(scope="module")
def restore_ai_config(http_client: httpx.Client, admin_auth: dict) -> Any:
    """Snapshot original /v1/admin/ai-config and guarantee clean restoration after module."""
    orig = http_client.get("/v1/admin/ai-config", headers=admin_auth["headers"]).json()
    yield orig
    http_client.put(
        "/v1/admin/ai-config",
        headers=admin_auth["headers"],
        json={
            "execution_mode": orig["execution_mode"],
            "active_ollama_model": orig["active_ollama_model"],
            "gemini_primary_model": orig["gemini_primary_model"],
            "gemini_fallback_model": orig["gemini_fallback_model"],
            "kill_switch_active": orig["kill_switch_active"],
            "kill_switch_reason": orig["kill_switch_reason"],
            "degradation_override": orig["degradation_override"],
            "monthly_budget_usd": orig["monthly_budget_usd"],
            "daily_budget_usd": orig["daily_budget_usd"],
        },
    )


def test_adr16_full_local_zero_egress_f7_and_f1(
    http_client: httpx.Client,
    admin_auth: dict,
    restore_ai_config: dict,
) -> None:
    """Switch to full_local -> verify zero cloud egress, $0.00 cost, and F7 + F1 execution."""
    put_resp = http_client.put(
        "/v1/admin/ai-config",
        headers=admin_auth["headers"],
        json={
            "execution_mode": "full_local",
            "active_ollama_model": "qwen2.5:1.5b",
            "kill_switch_active": False,
            "kill_switch_reason": None,
            "degradation_override": "auto",
        },
    )
    assert put_resp.status_code == 200, f"Switch to full_local failed: {put_resp.text}"
    cfg = put_resp.json()
    assert_matches_schema(cfg, "ai_config.v1.json")
    assert cfg["execution_mode"] == "full_local"
    assert cfg["active_fallback_chain"] == ["ollama:qwen2.5:1.5b", "deterministic:l2-template"]
    assert not any("gemini" in tier for tier in cfg["active_fallback_chain"])

    # F7 Theory Query in full_local
    f7_resp = http_client.post(
        "/v1/theory:query",
        headers=admin_auth["headers"],
        json={
            "question": "¿Qué enarmonías y acordes equivalentes tiene Dm7?",
            "note_naming": "cde",
        },
    )
    assert f7_resp.status_code == 200, f"F7 in full_local failed: {f7_resp.text}"
    f7 = f7_resp.json()
    assert f7["execution_mode"] == "full_local"
    assert not f7["model_key"].startswith("gemini:"), f"Cloud tier leaked in full_local F7: {f7}"
    assert_matches_schema(f7["consulta"], "consulta.v1.json")
    assert "D" in f7["answer_text"] and "F" in f7["answer_text"]

    # F1 Routine Generation in full_local
    f1_resp = http_client.post(
        "/v1/routines:generate",
        headers={**admin_auth["headers"], "Idempotency-Key": f"qa-fl-f1-{uuid.uuid4().hex[:12]}"},
        json={
            "prompt": f"Rutina de guitarra de 20 min enfocada en legato limpio ({uuid.uuid4().hex[:6]})",
            "instrument": "guitar_6",
            "tuning": "E_standard",
            "strategy": "auto",
        },
    )
    assert f1_resp.status_code == 202, f"Expected 202 for F1 full_local, got {f1_resp.status_code}: {f1_resp.text}"
    job = wait_for_job(http_client, admin_auth["headers"], f1_resp.json()["job_id"], timeout_s=90.0)
    assert job["status"] in ("succeeded", "degraded"), f"F1 full_local failed: {job}"
    assert job["execution_mode"] == "full_local"
    assert float(job["cost_usd"]) == 0.0, f"Expected $0.00 cost in full_local, got {job['cost_usd']}"

    trace = (job.get("result") or {}).get("fallback_chain_trace") or []
    assert len(trace) >= 1, f"Expected non-empty fallback_chain_trace, got {job}"
    assert not any("gemini" in str(step.get("tier", "")) for step in trace), (
        f"CRITICAL ADR-16 VIOLATION: cloud tier invoked in full_local mode! trace={trace}"
    )

    if cfg["ollama_reachable"]:
        assert any("ollama:qwen2.5:1.5b" in str(step.get("tier", "")) for step in trace), (
            f"Expected Ollama qwen2.5:1.5b attempted when reachable; trace={trace}"
        )

    routine = job["result"]["routine"]
    assert_matches_schema(routine["manifest"], "manifest.v1.json")


def test_adr16_hybrid_gemini_graceful_cascade_and_telemetry(
    http_client: httpx.Client,
    admin_auth: dict,
    restore_ai_config: dict,
) -> None:
    """Switch to hybrid_gemini (without Gemini key) -> verify full graceful cascade & telemetry."""
    put_resp = http_client.put(
        "/v1/admin/ai-config",
        headers=admin_auth["headers"],
        json={
            "execution_mode": "hybrid_gemini",
            "active_ollama_model": "qwen2.5:1.5b",
            "kill_switch_active": False,
            "kill_switch_reason": None,
            "degradation_override": "auto",
        },
    )
    assert put_resp.status_code == 200
    cfg = put_resp.json()
    assert_matches_schema(cfg, "ai_config.v1.json")
    assert cfg["execution_mode"] == "hybrid_gemini"
    assert cfg["active_fallback_chain"] == [
        f"gemini:{cfg['gemini_primary_model']}",
        f"gemini:{cfg['gemini_fallback_model']}",
        "ollama:qwen2.5:1.5b",
        "deterministic:l2-template",
    ]

    # Run F1 and inspect full cascade trace
    f1_resp = http_client.post(
        "/v1/routines:generate",
        headers={**admin_auth["headers"], "Idempotency-Key": f"qa-hyb-f1-{uuid.uuid4().hex[:12]}"},
        json={
            "prompt": f"Rutina guitarra 25 min de púa alternada y escalas 3NPS ({uuid.uuid4().hex[:6]})",
            "instrument": "guitar_6",
            "tuning": "E_standard",
            "strategy": "auto",
        },
    )
    assert f1_resp.status_code == 202
    job = wait_for_job(http_client, admin_auth["headers"], f1_resp.json()["job_id"], timeout_s=90.0)
    assert job["status"] in ("succeeded", "degraded"), f"Hybrid F1 failed: {job}"
    assert job["execution_mode"] == "hybrid_gemini"

    trace = (job.get("result") or {}).get("fallback_chain_trace") or []
    tiers = [str(step.get("tier", "")) for step in trace]
    assert f"gemini:{cfg['gemini_primary_model']}" in tiers, f"Primary Gemini tier missing from trace: {trace}"

    if not cfg["gemini_api_key_configured"]:
        assert f"gemini:{cfg['gemini_fallback_model']}" in tiers, f"Fallback Gemini tier missing from trace: {trace}"
        assert "ollama:qwen2.5:1.5b" in tiers, f"Ollama tier missing from hybrid cascade trace: {trace}"
        assert job["degraded"] is True, "Expected degraded=True when Gemini tiers fell back"
        assert float(job["cost_usd"]) == 0.0

    assert_matches_schema(job["result"]["routine"]["manifest"], "manifest.v1.json")

    # Verify live telemetry reflects jobs, latency, tokens, and status
    tel_resp = http_client.get("/v1/admin/telemetry", headers=admin_auth["headers"])
    assert tel_resp.status_code == 200
    tel = tel_resp.json()
    assert tel["total_calls_month"] >= 1
    assert isinstance(tel["p95_latency_ms"], int) and tel["p95_latency_ms"] >= 0
    recent = tel["recent_jobs"]
    assert any(j["job_id"] == job["job_id"] for j in recent), "F1 job missing from /v1/admin/telemetry recent_jobs"
    recorded = next(j for j in recent if j["job_id"] == job["job_id"])
    assert recorded["status"] == job["status"]
    assert isinstance(recorded["latency_ms"], int)
    assert isinstance(recorded["tokens_in"], int)
    assert isinstance(recorded["tokens_out"], int)


def test_adr16_kill_switch_instant_deterministic_l2_and_audit_chain(
    http_client: httpx.Client,
    admin_auth: dict,
    restore_ai_config: dict,
) -> None:
    """Kill Switch ON -> instant deterministic L2 (`degraded: true`, reason mentions kill_switch) + valid audit log."""
    ks_resp = http_client.put(
        "/v1/admin/ai-config",
        headers=admin_auth["headers"],
        json={
            "kill_switch_active": True,
            "kill_switch_reason": "QA kill switch verification",
        },
    )
    assert ks_resp.status_code == 200
    ks_cfg = ks_resp.json()
    assert_matches_schema(ks_cfg, "ai_config.v1.json")
    assert ks_cfg["kill_switch_active"] is True
    assert ks_cfg["effective_level"] == "L2"
    assert ks_cfg["active_fallback_chain"] == ["deterministic:l2-template"]

    # F1 under Kill Switch -> instant L2
    f1_resp = http_client.post(
        "/v1/routines:generate",
        headers={**admin_auth["headers"], "Idempotency-Key": f"qa-ks-f1-{uuid.uuid4().hex[:12]}"},
        json={
            "prompt": f"Rutina 15 min bajo kill switch ({uuid.uuid4().hex[:6]})",
            "instrument": "guitar_6",
            "tuning": "E_standard",
            "strategy": "auto",
        },
    )
    assert f1_resp.status_code == 202
    job = wait_for_job(http_client, admin_auth["headers"], f1_resp.json()["job_id"], timeout_s=30.0)
    assert job["status"] == "degraded"
    assert job["degraded"] is True
    assert "kill_switch" in str(job.get("degraded_reason") or "")
    assert job["degradation_level"] == "L2"
    assert job["model_key"] == "deterministic:l2-template"
    assert float(job["cost_usd"]) == 0.0

    # F7 under Kill Switch -> deterministic parser, degraded=True, mathematically exact
    f7_resp = http_client.post(
        "/v1/theory:query",
        headers=admin_auth["headers"],
        json={"question": "¿Qué notas tiene la escala de Sol bemol mayor?", "note_naming": "cde"},
    )
    assert f7_resp.status_code == 200
    f7 = f7_resp.json()
    assert f7["degraded"] is True
    assert f7["source"] == "deterministic_parser"
    assert f7["model_key"] == "deterministic:l2-template"

    # Verify hash-chained audit log integrity
    audit_resp = http_client.get("/v1/admin/audit-log?limit=50", headers=admin_auth["headers"])
    assert audit_resp.status_code == 200
    audit = audit_resp.json()
    assert audit["chain_valid"] is True, "Hash-chained audit_log integrity check FAILED!"
    assert any(item["action"] == "admin.ai_config.updated" for item in audit["items"])


def test_h7_ollama_model_manager_catalog_and_allowlist_422(
    http_client: httpx.Client,
    admin_auth: dict,
    lucia_auth: dict,
) -> None:
    """H7: GET /v1/admin/ollama/models returns 6 curated models; POST pull rejects bad names with 422."""
    # RBAC: non-admin rejected
    assert http_client.get("/v1/admin/ollama/models", headers=lucia_auth["headers"]).status_code == 403
    assert http_client.post(
        "/v1/admin/ollama/pull",
        headers=lucia_auth["headers"],
        json={"model": "qwen2.5:1.5b"},
    ).status_code == 403

    # Valid admin catalog fetch
    resp = http_client.get("/v1/admin/ollama/models", headers=admin_auth["headers"])
    assert resp.status_code == 200, f"GET /v1/admin/ollama/models failed: {resp.text}"
    body = resp.json()
    assert_matches_schema(body, "ollama_models.v1.json")

    curated_returned = {m["name"] for m in body["models"] if m["curated"]}
    assert curated_returned == CURATED_6_MODELS, (
        f"Expected curated 6-model catalog {CURATED_6_MODELS}, got {curated_returned}"
    )

    # Disallowed / injection model names MUST be rejected with 422
    bad_models = [
        "evil;rm -rf /",
        "../etc/passwd",
        "deepseek-r1:671b",
        "llama3:70b",
        "UPPERCASE:TAG",
        "model with spaces",
        "",
    ]
    for bad in bad_models:
        r = http_client.post(
            "/v1/admin/ollama/pull",
            headers=admin_auth["headers"],
            json={"model": bad},
        )
        assert r.status_code == 422, f"Expected 422 for disallowed Ollama model '{bad}', got {r.status_code}: {r.text}"
        assert "application/problem+json" in r.headers.get("content-type", "")
