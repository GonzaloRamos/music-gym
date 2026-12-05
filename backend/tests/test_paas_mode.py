"""Tests for H18 Unified Single-Service PaaS Mode (Render Free Tier readiness)."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import httpx
import pytest

from app.ai.gemini_adapter import AdapterError
from app.ai.ollama_adapter import OllamaAdapter
from app.ai.ollama_manager import OllamaManager
from app.core.config import Settings, normalize_psycopg_url, normalize_raw_pg_dsn
from app.db.memory_repo import MemoryRepository
from app.db.seed import split_sql_statements
from app.deps import get_repo
from app.main import create_app


def test_h18_managed_postgres_url_normalization_and_sql_splitter(test_settings: Settings) -> None:
    render_url = "postgres://render_user:pass@dpg-abc.oregon-postgres.render.com/music_gym"
    assert normalize_psycopg_url(render_url) == (
        "postgresql+psycopg://render_user:pass@dpg-abc.oregon-postgres.render.com/music_gym"
    )
    assert normalize_raw_pg_dsn(render_url) == (
        "postgresql://render_user:pass@dpg-abc.oregon-postgres.render.com/music_gym"
    )
    assert normalize_raw_pg_dsn(normalize_psycopg_url(render_url)) == (
        "postgresql://render_user:pass@dpg-abc.oregon-postgres.render.com/music_gym"
    )

    # Verify schema_rls.sql splits cleanly without breaking $$ dollar-quoted functions/DO blocks
    schema_sql = (test_settings.contracts_dir / "db" / "schema_rls.sql").read_text(encoding="utf-8")
    stmts = split_sql_statements(schema_sql)
    assert len(stmts) > 40
    assert any("CREATE ROLE mgym_app" in s and "END $$" in s.replace("\n", " ") for s in stmts)
    assert any("mgym_audit_log_immutable" in s and "RAISE EXCEPTION" in s for s in stmts)


@pytest.mark.asyncio
async def test_h18_empty_ollama_base_url_fast_fails_without_timeout(
    test_settings: Settings, mem_repo: MemoryRepository
) -> None:
    paas_settings = test_settings.model_copy(update={"ollama_base_url": ""})
    mgr = OllamaManager(mem_repo, settings=paas_settings)
    adapter = OllamaAdapter(settings=paas_settings)

    t0 = time.perf_counter()
    reachable, tags = await mgr.probe_tags()
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert reachable is False
    assert tags == []
    assert elapsed_ms < 100

    with pytest.raises(AdapterError) as exc_info:
        await adapter.generate(model="qwen2.5:1.5b", system_prompt="s", user_prompt="u")
    assert exc_info.value.reason == "ollama_not_configured"
    assert exc_info.value.retryable is False


@pytest.mark.asyncio
async def test_h18_serve_static_dir_spa_strict_csp_and_docs_csp(
    tmp_path: Path, test_settings: Settings, mem_repo: MemoryRepository
) -> None:
    # Build a synthetic Vite dist/ tree
    (tmp_path / "assets").mkdir()
    (tmp_path / "audio").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><html><body>Music Gym SPA</body></html>", encoding="utf-8")
    (tmp_path / "assets" / "app-abc123.js").write_text("console.log('mgym');", encoding="utf-8")
    (tmp_path / "audio" / "metronome.worklet.js").write_text("// worklet", encoding="utf-8")
    (tmp_path / "sw.js").write_text("// sw", encoding="utf-8")

    paas_settings = test_settings.model_copy(
        update={"serve_static_dir": str(tmp_path), "ollama_base_url": ""}
    )
    app = create_app(settings=paas_settings)
    app.dependency_overrides[get_repo] = lambda: mem_repo

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        # 1. Root SPA HTML with strict CSP (zero 'unsafe-inline' in script-src!)
        r_root = await ac.get("/")
        assert r_root.status_code == 200
        assert "Music Gym SPA" in r_root.text
        assert r_root.headers.get("cache-control") == "no-cache"
        csp = r_root.headers.get("content-security-policy", "")
        assert "script-src 'self' 'wasm-unsafe-eval'" in csp
        assert "worker-src 'self' blob:" in csp
        assert r_root.headers.get("x-content-type-options") == "nosniff"
        assert r_root.headers.get("x-frame-options") == "DENY"

        # 2. Immutable asset cache header
        r_asset = await ac.get("/assets/app-abc123.js")
        assert r_asset.status_code == 200
        assert "immutable" in r_asset.headers.get("cache-control", "")

        # 3. AudioWorklet file served directly
        r_worklet = await ac.get("/audio/metronome.worklet.js")
        assert r_worklet.status_code == 200
        assert "// worklet" in r_worklet.text

        # 4. SPA fallback for non-API client routes
        r_spa = await ac.get("/atril/sesion")
        assert r_spa.status_code == 200
        assert "Music Gym SPA" in r_spa.text

        # 5. API reserved paths return RFC 9457 404, NOT index.html
        r_api_404 = await ac.get("/v1/nonexistent-endpoint")
        assert r_api_404.status_code == 404
        assert r_api_404.headers["content-type"].startswith("application/problem+json")

        # 6. /docs gets Swagger-compatible CSP and /healthz works
        r_docs = await ac.get("/docs")
        assert r_docs.status_code == 200
        assert "cdn.jsdelivr.net" in r_docs.headers.get("content-security-policy", "")

        r_health = await ac.get("/healthz")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_h18_embedded_worker_starts_and_stops_cleanly(
    monkeypatch: pytest.MonkeyPatch, test_settings: Settings
) -> None:
    started = asyncio.Event()
    stopped = asyncio.Event()

    async def _fake_worker_loop(stop_event: asyncio.Event | None = None, **_kwargs) -> None:
        started.set()
        assert stop_event is not None
        await stop_event.wait()
        stopped.set()

    monkeypatch.setattr("app.main.run_worker_loop", _fake_worker_loop)

    paas_settings = test_settings.model_copy(
        update={"embedded_worker": True, "auto_seed_on_boot": False}
    )
    app = create_app(settings=paas_settings)

    async with app.router.lifespan_context(app):
        await asyncio.wait_for(started.wait(), timeout=2.0)
        assert hasattr(app.state, "embedded_worker_task")
        assert not app.state.embedded_worker_task.done()

    await asyncio.wait_for(stopped.wait(), timeout=2.0)
    assert app.state.embedded_worker_task.done()
