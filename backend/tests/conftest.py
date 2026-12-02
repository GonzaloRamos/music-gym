"""Shared pytest fixtures for Music Gym backend tests."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.ai.gateway import AIGateway
from app.ai.ollama_manager import OllamaManager
from app.ai.pipeline import AIPipeline
from app.core.config import Settings, get_settings
from app.core.telemetry import telemetry
from app.db.memory_repo import MemoryRepository
from app.db.seed_data import DEMO_USER_PASSWORDS
from app.deps import get_ai_gateway, get_ai_pipeline, get_ollama_manager, get_repo
from app.main import create_app


@pytest.fixture
def test_settings() -> Settings:
    # Note: fake key deliberately does NOT match secret_scan.sh provider key regexes
    return Settings(
        app_env="test",
        auth_mode="local",
        jwt_secret=SecretStr("unit-test-hmac-signing-key-music-gym"),
        ai_execution_mode="hybrid_gemini",
        gemini_api_key=SecretStr("test-gemini-placeholder-not-real"),
        gemini_primary_model="gemini-2.5-flash",
        gemini_fallback_model="gemini-2.5-flash-lite",
        ollama_base_url="http://127.0.0.1:11434",
        ollama_default_model="qwen2.5:1.5b",
        monthly_ai_budget_usd=10.0,
        daily_ai_budget_usd=1.0,
        rate_limit_ai_rpm=20,
        inline_worker_fallback=False,
    )


@pytest.fixture
def mem_repo(test_settings: Settings) -> MemoryRepository:
    telemetry.clear()
    return MemoryRepository(settings=test_settings)


@pytest.fixture
def app_with_memory(test_settings: Settings, mem_repo: MemoryRepository):
    app = create_app(settings=test_settings)

    # Default mocked Ollama client that returns offline quickly so tests never hit live network
    async def _offline_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("mock offline")

    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(_offline_handler))
    gateway = AIGateway(mem_repo, settings=test_settings, retry_base_delay_s=0.001)
    gateway._gemini._client = mock_http
    gateway._ollama._client = mock_http
    pipeline = AIPipeline(gateway)
    ollama_mgr = OllamaManager(mem_repo, settings=test_settings, client=mock_http)

    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_repo] = lambda: mem_repo
    app.dependency_overrides[get_ai_gateway] = lambda: gateway
    app.dependency_overrides[get_ai_pipeline] = lambda: pipeline
    app.dependency_overrides[get_ollama_manager] = lambda: ollama_mgr
    return app


@pytest.fixture
async def client(app_with_memory) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app_with_memory)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac


async def login_as(client: httpx.AsyncClient, email: str, password: str | None = None) -> dict[str, str]:
    pw = password if password is not None else DEMO_USER_PASSWORDS[email]
    resp = await client.post("/v1/auth/login", json={"identifier": email, "password": pw})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
