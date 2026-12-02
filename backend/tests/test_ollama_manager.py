"""Tests for H7 Dynamic Ollama Model Manager (catalog merge, strict allowlist, single-pull lock, SSE)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.ai.ollama_manager import CURATED_OLLAMA_CATALOG, OllamaManager
from app.core.config import Settings
from app.db.memory_repo import MemoryRepository
from app.deps import get_ollama_manager
from app.security.prompt_guard import validate_against_schema
from tests.conftest import login_as


@pytest.mark.asyncio
async def test_ollama_models_merges_live_tags_with_curated_catalog_and_matches_schema(
    app_with_memory, client: httpx.AsyncClient, test_settings: Settings, mem_repo: MemoryRepository
) -> None:
    def _tags_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "qwen2.5:1.5b",
                            "size": 1073741824,
                            "digest": "sha256:abc123",
                            "modified_at": "2026-12-01T10:00:00Z",
                        }
                    ]
                },
            )
        return httpx.Response(404)

    mgr = OllamaManager(
        mem_repo,
        settings=test_settings,
        client=httpx.AsyncClient(transport=httpx.MockTransport(_tags_handler)),
    )
    app_with_memory.dependency_overrides[get_ollama_manager] = lambda: mgr

    admin_hdrs = await login_as(client, "admin@musicgym.demo")
    resp = await client.get("/v1/admin/ollama/models", headers=admin_hdrs)
    assert resp.status_code == 200
    body = resp.json()
    assert validate_against_schema(body, "ollama_models.v1.json") == []
    assert body["ollama_reachable"] is True
    assert body["active_model"] == "qwen2.5:1.5b"
    assert len(body["models"]) == len(CURATED_OLLAMA_CATALOG)
    qwen = next(m for m in body["models"] if m["name"] == "qwen2.5:1.5b")
    assert qwen["installed"] is True
    assert qwen["active"] is True
    assert qwen["recommended"] is True
    gemma = next(m for m in body["models"] if m["name"] == "gemma3:1b")
    assert gemma["installed"] is False
    assert gemma["ram_badge"] == "ultra-light"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_model",
    [
        "../etc/passwd",
        "qwen2.5:1.5b;rm -rf /",
        "UPPERCASE:1b",
        "deepseek-r1:70b",  # Not in curated low-resource catalog
        "model with spaces",
    ],
)
async def test_ollama_pull_rejects_disallowed_or_non_curated_models(
    client: httpx.AsyncClient, bad_model: str
) -> None:
    admin_hdrs = await login_as(client, "admin@musicgym.demo")
    resp = await client.post("/v1/admin/ollama/pull", json={"model": bad_model}, headers=admin_hdrs)
    assert resp.status_code == 422
    assert resp.headers["content-type"].startswith("application/problem+json")
    assert resp.json()["code"] == "OLLAMA_MODEL_NOT_ALLOWED"


@pytest.mark.asyncio
async def test_ollama_pull_enforces_single_pull_lock_409(
    client: httpx.AsyncClient, mem_repo: MemoryRepository
) -> None:
    acquired, _ = await mem_repo.acquire_ollama_pull_lock("qwen2.5:1.5b")
    assert acquired is True

    admin_hdrs = await login_as(client, "admin@musicgym.demo")
    resp = await client.post("/v1/admin/ollama/pull", json={"model": "gemma3:1b"}, headers=admin_hdrs)
    assert resp.status_code == 409
    assert resp.headers["content-type"].startswith("application/problem+json")
    assert resp.json()["code"] == "OLLAMA_PULL_IN_PROGRESS"


@pytest.mark.asyncio
async def test_ollama_pull_streams_sse_writes_audit_log_and_releases_lock(
    app_with_memory, client: httpx.AsyncClient, test_settings: Settings, mem_repo: MemoryRepository
) -> None:
    ndjson_stream = (
        json.dumps({"status": "pulling manifest"}) + "\n"
        + json.dumps({"status": "downloading", "completed": 500, "total": 1000}) + "\n"
        + json.dumps({"status": "success", "completed": 1000, "total": 1000}) + "\n"
    )

    def _pull_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/pull":
            return httpx.Response(200, content=ndjson_stream.encode("utf-8"))
        return httpx.Response(200, json={"models": []})

    mgr = OllamaManager(
        mem_repo,
        settings=test_settings,
        client=httpx.AsyncClient(transport=httpx.MockTransport(_pull_handler)),
    )
    app_with_memory.dependency_overrides[get_ollama_manager] = lambda: mgr

    admin_hdrs = await login_as(client, "admin@musicgym.demo")
    resp = await client.post("/v1/admin/ollama/pull", json={"model": "gemma3:1b"}, headers=admin_hdrs)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    text = resp.text
    assert "event: progress" in text
    assert '"pct": 50.0' in text
    assert "event: completed" in text

    # Lock released after completion
    cfg = await mem_repo.get_ai_runtime_config()
    assert cfg["ollama_pull_lock_model"] is None

    # Audit log recorded start + completion with valid SHA-256 chain
    audit_resp = await client.get("/v1/admin/audit-log", headers=admin_hdrs)
    assert audit_resp.status_code == 200
    audit_data = audit_resp.json()
    assert audit_data["chain_valid"] is True
    actions = [item["action"] for item in audit_data["items"]]
    assert "ollama.pull.started" in actions
    assert "ollama.pull.completed" in actions


@pytest.mark.asyncio
async def test_non_admin_forbidden_on_admin_endpoints(client: httpx.AsyncClient) -> None:
    lucia_hdrs = await login_as(client, "lucia@musicgym.demo")
    for method, path in (
        ("GET", "/v1/admin/ai-config"),
        ("GET", "/v1/admin/ollama/models"),
        ("GET", "/v1/admin/telemetry"),
        ("GET", "/v1/admin/audit-log"),
    ):
        resp = await client.request(method, path, headers=lucia_hdrs)
        assert resp.status_code == 403
        assert resp.json()["code"] == "FORBIDDEN"
