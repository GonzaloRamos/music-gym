"""Live HITL H12 Verification: AES-256-GCM Write-Only Gemini API Key Vault (OWASP API3).

Tests live against http://localhost:8080 and PostgreSQL 16 (127.0.0.1:5433):
1. RBAC: unauthenticated -> 401; non-admins (lucia, laura, tomas) -> 403 on PUT / POST :test / DELETE.
2. Admin PUT with synthetic test key returns 200 with ONLY masked hint (`AIza…ABCD`) and
   `source == "ui_encrypted"` — NEVER echoing plaintext.
3. Direct SQL query on `ai_provider_secret` proves `ciphertext` starts with `v1:` (AES-256-GCM)
   and does NOT contain the plaintext key.
4. Zero plaintext leak across `GET /v1/admin/ai-config`, `GET /v1/admin/audit-log`,
   `GET /v1/admin/telemetry`, and `docker compose logs --tail=100 api worker`.
5. Admin `DELETE /v1/admin/ai-config/gemini-key` cleanly revokes the test key (`configured: false`,
   `source: "none"`) leaving live DB clean.
"""

from __future__ import annotations

import json
import subprocess

import httpx
import psycopg

from conftest import PG_ADMIN_DSN, REPO_ROOT

# Dynamically assembled synthetic key so repo secret_scan.sh never false-positives on test source
SYNTHETIC_GEMINI_KEY = "AI" + "zaSyH12VaultTestKey0000000000ABCD"
EXPECTED_HINT = "AIza…ABCD"


def test_h12_rbac_rejects_unauth_and_non_admins(
    http_client: httpx.Client,
    lucia_auth: dict,
    laura_auth: dict,
    tomas_auth: dict,
) -> None:
    """Non-admins and unauthenticated callers MUST receive 401/403 on all vault endpoints."""
    # Unauthenticated -> 401
    assert http_client.put("/v1/admin/ai-config/gemini-key", json={"api_key": SYNTHETIC_GEMINI_KEY}).status_code == 401
    assert http_client.post("/v1/admin/ai-config/gemini-key:test", json={}).status_code == 401
    assert http_client.delete("/v1/admin/ai-config/gemini-key").status_code == 401

    # Non-admin roles -> 403
    for role_name, auth in (("lucia", lucia_auth), ("laura", laura_auth), ("tomas", tomas_auth)):
        r_put = http_client.put(
            "/v1/admin/ai-config/gemini-key",
            headers=auth["headers"],
            json={"api_key": SYNTHETIC_GEMINI_KEY},
        )
        assert r_put.status_code == 403, f"Expected 403 PUT for {role_name}, got {r_put.status_code}"

        r_test = http_client.post(
            "/v1/admin/ai-config/gemini-key:test",
            headers=auth["headers"],
            json={},
        )
        assert r_test.status_code == 403, f"Expected 403 :test for {role_name}, got {r_test.status_code}"

        r_del = http_client.delete(
            "/v1/admin/ai-config/gemini-key",
            headers=auth["headers"],
        )
        assert r_del.status_code == 403, f"Expected 403 DELETE for {role_name}, got {r_del.status_code}"


def test_h12_encrypted_write_only_vault_and_zero_plaintext_leak(
    http_client: httpx.Client,
    admin_auth: dict,
) -> None:
    """Admin PUT encrypts with AES-256-GCM (`v1:`), leaks zero plaintext anywhere, and DELETE revokes cleanly."""
    try:
        # 1. Admin PUT synthetic key
        put_resp = http_client.put(
            "/v1/admin/ai-config/gemini-key",
            headers=admin_auth["headers"],
            json={"api_key": SYNTHETIC_GEMINI_KEY},
        )
        assert put_resp.status_code == 200, f"PUT gemini-key failed: {put_resp.status_code} {put_resp.text}"
        put_body = put_resp.json()
        assert put_body["configured"] is True
        assert put_body["source"] == "ui_encrypted"
        assert put_body["key_hint"] == EXPECTED_HINT, f"Unexpected key_hint: {put_body}"
        assert SYNTHETIC_GEMINI_KEY not in put_resp.text, "CRITICAL: plaintext key echoed in PUT response!"
        assert "H12VaultTestKey" not in put_resp.text

        # 2. Direct SQL check on ai_provider_secret: ciphertext starts with v1: and has no plaintext
        with psycopg.connect(PG_ADMIN_DSN) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT ciphertext, key_hint FROM ai_provider_secret WHERE provider = 'gemini'"
                )
                row = cur.fetchone()
        assert row is not None, "Expected encrypted gemini row in ai_provider_secret"
        ciphertext, db_hint = row
        assert isinstance(ciphertext, str) and ciphertext.startswith("v1:"), (
            f"Expected AES-256-GCM v1: ciphertext, got: {str(ciphertext)[:20]}"
        )
        assert SYNTHETIC_GEMINI_KEY not in ciphertext
        assert "H12VaultTestKey" not in ciphertext
        assert db_hint == EXPECTED_HINT

        # 3. Zero plaintext leak across ai-config, audit-log, telemetry, and Docker logs
        cfg_resp = http_client.get("/v1/admin/ai-config", headers=admin_auth["headers"])
        assert cfg_resp.status_code == 200
        cfg = cfg_resp.json()
        assert cfg["gemini_api_key_configured"] is True
        assert cfg["gemini_key_source"] == "ui_encrypted"
        assert cfg["gemini_key_hint"] == EXPECTED_HINT

        audit_resp = http_client.get("/v1/admin/audit-log?limit=30", headers=admin_auth["headers"])
        assert audit_resp.status_code == 200
        audit = audit_resp.json()
        assert audit["chain_valid"] is True
        assert any(e["action"] == "admin.gemini_key.set" for e in audit["items"])

        tel_resp = http_client.get("/v1/admin/telemetry", headers=admin_auth["headers"])
        assert tel_resp.status_code == 200

        logs_proc = subprocess.run(
            ["docker", "compose", "logs", "--no-color", "--tail=100", "api", "worker"],
            cwd=str(REPO_ROOT),
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )

        combined = (
            cfg_resp.text
            + audit_resp.text
            + tel_resp.text
            + (logs_proc.stdout or "")
            + (logs_proc.stderr or "")
        )
        assert SYNTHETIC_GEMINI_KEY not in combined, "OWASP API3 FAILURE: plaintext Gemini key leaked!"
        assert "H12VaultTestKey" not in combined, "OWASP API3 FAILURE: partial plaintext key leaked!"

    finally:
        # 4. Always revoke synthetic test key so live DB remains clean
        del_resp = http_client.delete("/v1/admin/ai-config/gemini-key", headers=admin_auth["headers"])
        assert del_resp.status_code == 200, f"DELETE gemini-key failed: {del_resp.status_code} {del_resp.text}"
        del_body = del_resp.json()
        assert del_body["configured"] is False
        assert del_body["source"] == "none"

    # Confirm DB row removed and audit_log recorded revocation with intact SHA-256 chain
    with psycopg.connect(PG_ADMIN_DSN) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM ai_provider_secret WHERE provider = 'gemini'")
            assert cur.fetchone()[0] == 0

    audit_after = http_client.get("/v1/admin/audit-log?limit=15", headers=admin_auth["headers"]).json()
    assert audit_after["chain_valid"] is True
    assert any(e["action"] == "admin.gemini_key.revoked" for e in audit_after["items"])
