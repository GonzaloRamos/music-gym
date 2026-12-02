"""Tests for H12 Encrypted Write-Only Gemini API Key Vault (AES-256-GCM, OWASP API3)."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr

from app.ai.gateway import AIGateway
from app.ai.gemini_adapter import GeminiAdapter
from app.core.config import Settings
from app.core.telemetry import telemetry
from app.db.memory_repo import MemoryRepository
from app.db.seed_data import TENANT_A_ID
from app.deps import get_ai_gateway
from app.security.secret_vault import (
    decrypt_secret,
    encrypt_secret,
    mask_api_key,
    resolve_gemini_api_key,
    scrub_secret,
)
from tests.conftest import login_as

# Safe synthetic keys (deliberately do NOT match secret_scan.sh provider regexes)
_UI_TEST_KEY = "gemkey-ui-vault-9988776655-8fQ2"
_ENV_TEST_KEY = "gemkey-env-server-1122334455-eNv9"


def test_h12_aes256_gcm_encrypt_decrypt_nonce_uniqueness_and_masking(test_settings: Settings) -> None:
    ct1 = encrypt_secret(_UI_TEST_KEY, settings=test_settings)
    ct2 = encrypt_secret(_UI_TEST_KEY, settings=test_settings)
    assert ct1.startswith("v1:")
    assert ct2.startswith("v1:")
    assert ct1 != ct2  # Random 12-byte nonce per write
    assert _UI_TEST_KEY not in ct1
    assert decrypt_secret(ct1, settings=test_settings) == _UI_TEST_KEY
    assert decrypt_secret(ct2, settings=test_settings) == _UI_TEST_KEY

    # Dedicated APP_SECRETS_KEY changes derived encryption key
    other_settings = test_settings.model_copy(
        update={"app_secrets_key": SecretStr("dedicated-master-vault-key-2026")}
    )
    ct_dedicated = encrypt_secret(_UI_TEST_KEY, settings=other_settings)
    assert decrypt_secret(ct_dedicated, settings=other_settings) == _UI_TEST_KEY
    with pytest.raises(Exception):
        decrypt_secret(ct_dedicated, settings=test_settings)

    assert mask_api_key(_UI_TEST_KEY) == "gemk…8fQ2"
    assert mask_api_key("short") == "****"
    assert scrub_secret(f"Upstream failed with {_UI_TEST_KEY}!", _UI_TEST_KEY) == "Upstream failed with [REDACTED]!"


@pytest.mark.asyncio
async def test_h12_dynamic_precedence_ui_over_env_over_none(
    test_settings: Settings, mem_repo: MemoryRepository
) -> None:
    no_env_settings = test_settings.model_copy(update={"gemini_api_key": SecretStr("")})
    k, src, hint, upd = await resolve_gemini_api_key(mem_repo, no_env_settings)
    assert (k, src, hint, upd) == (None, "none", None, None)

    env_settings = test_settings.model_copy(update={"gemini_api_key": SecretStr(_ENV_TEST_KEY)})
    k, src, hint, upd = await resolve_gemini_api_key(mem_repo, env_settings)
    assert k == _ENV_TEST_KEY
    assert src == "env"
    assert hint == mask_api_key(_ENV_TEST_KEY)
    assert upd is None

    # UI encrypted secret overrides env hot with zero restart
    ct = encrypt_secret(_UI_TEST_KEY, settings=env_settings)
    await mem_repo.upsert_provider_secret(
        provider="gemini", ciphertext=ct, key_hint=mask_api_key(_UI_TEST_KEY), actor_user_id=None
    )
    k, src, hint, upd = await resolve_gemini_api_key(mem_repo, env_settings)
    assert k == _UI_TEST_KEY
    assert src == "ui_encrypted"
    assert hint == "gemk…8fQ2"
    assert upd is not None


@pytest.mark.asyncio
async def test_h12_admin_endpoints_write_only_rbac_test_and_revoke(
    app_with_memory, client: httpx.AsyncClient, test_settings: Settings, mem_repo: MemoryRepository
) -> None:
    admin_hdrs = await login_as(client, "admin@musicgym.demo")
    lucia_hdrs = await login_as(client, "lucia@musicgym.demo")

    # 1. RBAC: unauthenticated 401, student 403
    for method, path, body in (
        ("PUT", "/v1/admin/ai-config/gemini-key", {"api_key": _UI_TEST_KEY}),
        ("POST", "/v1/admin/ai-config/gemini-key:test", {}),
        ("DELETE", "/v1/admin/ai-config/gemini-key", None),
    ):
        assert (await client.request(method, path, json=body)).status_code == 401
        assert (await client.request(method, path, json=body, headers=lucia_hdrs)).status_code == 403

    # 2. Invalid key (too short / whitespace) -> 422
    bad_short = await client.put("/v1/admin/ai-config/gemini-key", json={"api_key": "short"}, headers=admin_hdrs)
    assert bad_short.status_code == 422
    bad_space = await client.put(
        "/v1/admin/ai-config/gemini-key", json={"api_key": "gemkey with space 1234"}, headers=admin_hdrs
    )
    assert bad_space.status_code == 422

    # 3. Open Gemini circuit breaker first, then save key via PUT -> must reset breaker!
    await mem_repo.upsert_circuit_breaker(
        model_key="gemini:gemini-2.5-flash",
        state="open",
        total_calls_window=3,
        failed_calls_window=3,
        consecutive_failures=3,
        open_until=None,
        open_backoff_s=30,
        half_open_probes=0,
        half_open_successes=0,
    )

    put_resp = await client.put(
        "/v1/admin/ai-config/gemini-key",
        json={"api_key": _UI_TEST_KEY},
        headers=admin_hdrs,
    )
    assert put_resp.status_code == 200, put_resp.text
    put_data = put_resp.json()
    assert put_data["configured"] is True
    assert put_data["source"] == "ui_encrypted"
    assert put_data["key_hint"] == "gemk…8fQ2"
    assert _UI_TEST_KEY not in str(put_data)

    # Stored DB row is encrypted ciphertext != plaintext
    stored = await mem_repo.get_provider_secret("gemini")
    assert stored is not None
    assert stored["ciphertext"].startswith("v1:")
    assert _UI_TEST_KEY not in stored["ciphertext"]

    # Circuit breaker reset to closed
    cb = await mem_repo.get_circuit_breaker("gemini:gemini-2.5-flash")
    assert cb is not None and cb["state"] == "closed" and cb["consecutive_failures"] == 0

    # 4. Write-only invariant: GET ai-config, audit-log, telemetry NEVER contain plaintext key!
    cfg_resp = await client.get("/v1/admin/ai-config", headers=admin_hdrs)
    assert cfg_resp.status_code == 200
    cfg_data = cfg_resp.json()
    assert cfg_data["gemini_api_key_configured"] is True
    assert cfg_data["gemini_key_source"] == "ui_encrypted"
    assert cfg_data["gemini_key_hint"] == "gemk…8fQ2"
    assert _UI_TEST_KEY not in str(cfg_data)

    audit_resp = await client.get("/v1/admin/audit-log", headers=admin_hdrs)
    assert audit_resp.status_code == 200
    assert audit_resp.json()["chain_valid"] is True
    assert _UI_TEST_KEY not in audit_resp.text
    assert any(item["action"] == "admin.gemini_key.set" for item in audit_resp.json()["items"])

    telem_resp = await client.get("/v1/admin/telemetry", headers=admin_hdrs)
    assert telem_resp.status_code == 200
    assert _UI_TEST_KEY not in telem_resp.text
    assert _UI_TEST_KEY not in str(telemetry.recent(100))

    # 5. Live probe `:test` sends header x-goog-api-key (NEVER ?key=), returns ok=True
    seen_headers: list[str] = []
    seen_urls: list[str] = []

    def _gem_probe_ok(req: httpx.Request) -> httpx.Response:
        seen_headers.append(req.headers.get("x-goog-api-key", ""))
        seen_urls.append(str(req.url))
        return httpx.Response(
            200,
            json={
                "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "OK"}]}}],
                "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 1},
            },
        )

    gw = AIGateway(
        mem_repo,
        settings=test_settings,
        gemini=GeminiAdapter(test_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_gem_probe_ok))),
        retry_base_delay_s=0.001,
    )
    app_with_memory.dependency_overrides[get_ai_gateway] = lambda: gw

    test_resp = await client.post("/v1/admin/ai-config/gemini-key:test", json={}, headers=admin_hdrs)
    assert test_resp.status_code == 200
    td = test_resp.json()
    assert td["ok"] is True
    assert td["source"] == "ui_encrypted"
    assert seen_headers == [_UI_TEST_KEY]
    assert "?key=" not in seen_urls[0]
    assert _UI_TEST_KEY not in seen_urls[0]

    # Gateway hot-uses UI key on actual AI call
    dec = await gw.execute(
        function="F3",
        tenant_id=TENANT_A_ID,
        trace_id="h12-hot-key",
        system_prompt="sys",
        user_prompt="user",
        expect_json=False,
    )
    assert dec.succeeded is True
    assert dec.provider == "gemini"
    assert seen_headers[-1] == _UI_TEST_KEY

    # 6. DELETE revokes UI key, audits revocation, falls back cleanly to env
    del_resp = await client.delete("/v1/admin/ai-config/gemini-key", headers=admin_hdrs)
    assert del_resp.status_code == 200
    dd = del_resp.json()
    assert dd["source"] == "env"
    assert await mem_repo.get_provider_secret("gemini") is None
    audit2 = (await client.get("/v1/admin/audit-log", headers=admin_hdrs)).json()
    assert audit2["chain_valid"] is True
    assert any(item["action"] == "admin.gemini_key.revoked" for item in audit2["items"])
