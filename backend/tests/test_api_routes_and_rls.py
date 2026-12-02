"""End-to-end API Route Coverage (all 34 OpenAPI paths), Worker, and Cross-Tenant 404 Isolation tests."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
import yaml

from app.ai.pipeline import AIPipeline
from app.core.config import Settings
from app.db.memory_repo import MemoryRepository
from app.db.seed_data import USER_LUCIA_ID
from app.deps import get_ai_pipeline
from app.security.prompt_guard import validate_against_schema
from app.workers.runner import process_claimed_job
from tests.conftest import login_as


def test_all_34_openapi_paths_are_registered(app_with_memory, test_settings: Settings) -> None:
    spec_path: Path = test_settings.contracts_dir / "openapi.yaml"
    contract_spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    expected_paths = set(contract_spec["paths"].keys())
    actual_paths = set(app_with_memory.openapi()["paths"].keys())

    assert len(expected_paths) == 34
    missing = expected_paths - actual_paths
    assert not missing, f"Missing OpenAPI routes: {sorted(missing)}"


@pytest.mark.asyncio
async def test_health_ready_auth_profile_calibration_and_catalog(client: httpx.AsyncClient) -> None:
    assert (await client.get("/healthz")).json()["status"] == "ok"
    ready = await client.get("/readyz")
    assert ready.status_code == 200
    assert ready.json()["db"] == "ok"

    # Unauthenticated /v1/auth/personas is locked down (OWASP API2)
    assert (await client.get("/v1/auth/personas")).status_code == 401
    admin_hdrs = await login_as(client, "admin@musicgym.demo")
    personas = (await client.get("/v1/auth/personas", headers=admin_hdrs)).json()
    assert personas["auth_mode"] == "local"
    assert len(personas["personas"]) == 4

    lucia_hdrs = await login_as(client, "lucia@musicgym.demo")
    me = (await client.get("/v1/auth/me", headers=lucia_hdrs)).json()
    assert me["email"] == "lucia@musicgym.demo"
    assert me["role"] == "student"

    prof = (await client.get("/v1/profile/technical", headers=lucia_hdrs)).json()
    assert prof["instrument"] == "guitar_6"

    upd = (
        await client.put(
            "/v1/profile/technical",
            json={"minutes_per_day": 40, "note_naming": "doremi"},
            headers=lucia_hdrs,
        )
    ).json()
    assert upd["minutes_per_day"] == 40

    cal = (
        await client.post(
            "/v1/profile/calibration",
            json={"technique": "alt_picking", "cutoff_bpm": 124, "subdiv": 4},
            headers=lucia_hdrs,
        )
    ).json()
    assert cal["clean_bpm"] == 120
    assert cal["clean_nps"] == 8.0

    cat = await client.get("/v1/catalog/exercises", headers=lucia_hdrs)
    assert cat.status_code == 200
    assert "etag" in cat.headers
    assert cat.json()["total"] >= 9

    srch = (
        await client.post("/v1/catalog:search", json={"query": "legato"}, headers=lucia_hdrs)
    ).json()
    assert len(srch["items"]) >= 1


@pytest.mark.asyncio
async def test_cross_tenant_rls_404_isolation(client: httpx.AsyncClient) -> None:
    lucia_hdrs = await login_as(client, "lucia@musicgym.demo")  # Tenant A
    tomas_hdrs = await login_as(client, "tomas@musicgym.demo")  # Tenant B

    tomas_routines = (await client.get("/v1/routines", headers=tomas_hdrs)).json()["items"]
    assert len(tomas_routines) == 8
    tomas_rid = tomas_routines[0]["id"]

    # Tomás can access his own routine and MEI score
    assert (await client.get(f"/v1/routines/{tomas_rid}", headers=tomas_hdrs)).status_code == 200
    score_ok = await client.get(f"/v1/routines/{tomas_rid}/score", headers=tomas_hdrs)
    assert score_ok.status_code == 200
    assert score_ok.headers["content-type"].startswith("application/mei+xml")
    assert 'meiversion="5.1"' in score_ok.text

    # 304 Not Modified on matching ETag
    score_304 = await client.get(
        f"/v1/routines/{tomas_rid}/score",
        headers={**tomas_hdrs, "If-None-Match": score_ok.headers["etag"]},
    )
    assert score_304.status_code == 304

    # Lucía (Tenant A) targeting Tomás's (Tenant B) routine/score/remix/propose-edit MUST get 404!
    for method, path, payload in (
        ("GET", f"/v1/routines/{tomas_rid}", None),
        ("GET", f"/v1/routines/{tomas_rid}/score", None),
        ("POST", f"/v1/routines/{tomas_rid}:remix", {"operation": "transpose", "key": "G"}),
        ("POST", f"/v1/routines/{tomas_rid}:propose-edit", {"prompt": "Cambiar a 20 minutos"}),
    ):
        resp = await client.request(method, path, json=payload, headers=lucia_hdrs)
        assert resp.status_code == 404, f"Expected 404 on cross-tenant {method} {path}, got {resp.status_code}"
        assert resp.headers["content-type"].startswith("application/problem+json")
        assert resp.json()["code"] == "NOT_FOUND"

    # Cross-tenant job isolation: Tomás creates a job, Lucía gets 404
    t_job = await client.post(
        "/v1/routines:generate",
        json={"prompt": "Rutina bajo 25 min", "instrument": "bass_4", "tuning": "bass_4_standard"},
        headers={**tomas_hdrs, "Idempotency-Key": "tomas-job-rls-1"},
    )
    assert t_job.status_code == 202
    jid = t_job.json()["job_id"]
    assert (await client.get(f"/v1/jobs/{jid}", headers=lucia_hdrs)).status_code == 404
    assert (await client.post(f"/v1/jobs/{jid}:cancel", headers=lucia_hdrs)).status_code == 404
    assert (await client.post(f"/v1/jobs/{jid}/sse-ticket", headers=lucia_hdrs)).status_code == 404


@pytest.mark.asyncio
async def test_routines_crud_remix_async_worker_propose_edit_and_commit_version(
    app_with_memory, client: httpx.AsyncClient, mem_repo: MemoryRepository
) -> None:
    lucia_hdrs = await login_as(client, "lucia@musicgym.demo")

    # Create manual routine
    created = await client.post(
        "/v1/routines",
        json={
            "title": "Mi Rutina Manual",
            "target_minutes": 25,
            "key": "E",
            "instrument": "guitar_6",
            "tuning": "E_standard",
        },
        headers={**lucia_hdrs, "Idempotency-Key": "create-manual-01"},
    )
    assert created.status_code == 201
    detail = created.json()
    assert validate_against_schema(detail["manifest"], "manifest.v1.json") == []
    rid = detail["id"]

    # Optimistic locking If-Match mismatch -> 412
    stale = await client.post(
        f"/v1/routines/{rid}:remix",
        json={"operation": "transpose", "key": "D"},
        headers={**lucia_hdrs, "If-Match": 'W/"wrong-etag"'},
    )
    assert stale.status_code == 412
    assert stale.json()["code"] == "VERSION_CONFLICT"

    # Valid remix commit bumps version to 2
    remixed = await client.post(
        f"/v1/routines/{rid}:remix",
        json={"operation": "transpose", "key": "D", "commit": True},
        headers={**lucia_hdrs, "If-Match": detail["etag"]},
    )
    assert remixed.status_code == 200
    assert remixed.json()["valid"] is True
    assert remixed.json()["routine"]["version"] == 2
    v2_etag = remixed.json()["routine"]["etag"]

    # F2 Propose Edit (async 202) -> worker produces reviewable diff WITHOUT auto-committing (ADR-04)
    prop = await client.post(
        f"/v1/routines/{rid}:propose-edit",
        json={"prompt": "Pasala a 20 minutos en tonalidad G"},
        headers={**lucia_hdrs, "Idempotency-Key": "propose-edit-01"},
    )
    assert prop.status_code == 202
    job_id = prop.json()["job_id"]

    # Run worker claim & execution
    claimed = await mem_repo.claim_next_queued_job()
    assert claimed is not None
    pipeline: AIPipeline = app_with_memory.dependency_overrides[get_ai_pipeline]()
    await process_claimed_job(mem_repo, claimed, pipeline)

    job_status = (await client.get(f"/v1/jobs/{job_id}", headers=lucia_hdrs)).json()
    assert job_status["status"] in ("succeeded", "degraded")
    assert job_status["result"]["committed"] is False
    ops = job_status["result"]["ops"]
    assert len(ops) >= 1

    # Confirm routine version is STILL 2 before human approval
    still_v2 = (await client.get(f"/v1/routines/{rid}", headers=lucia_hdrs)).json()
    assert still_v2["version"] == 2

    # Human approves diff -> POST /versions commits version 3
    committed = await client.post(
        f"/v1/routines/{rid}/versions",
        json={"job_id": job_id, "source": "ai", "rationale": "Aprobado por Lucía", "accepted_ops": ops},
        headers={**lucia_hdrs, "If-Match": v2_etag, "Idempotency-Key": "commit-v3-01"},
    )
    assert committed.status_code == 201
    assert committed.json()["version"] == 3


@pytest.mark.asyncio
async def test_sessions_idempotent_round_results_assignments_and_admin_models(
    client: httpx.AsyncClient,
) -> None:
    lucia_hdrs = await login_as(client, "lucia@musicgym.demo")
    laura_hdrs = await login_as(client, "laura@musicgym.demo")
    admin_hdrs = await login_as(client, "admin@musicgym.demo")

    routines = (await client.get("/v1/routines", headers=lucia_hdrs)).json()["items"]
    r_detail = (await client.get(f"/v1/routines/{routines[0]['id']}", headers=lucia_hdrs)).json()

    # Round result 201 -> replay 200 duplicate=True -> conflict 409
    sess_id = str(uuid.uuid4())
    crid = str(uuid.uuid4())
    rr_payload = {
        "client_result_id": crid,
        "routine_version_id": r_detail["version_id"],
        "technique": "alt_picking",
        "self_rating": "clean",
        "bpm_target": 100,
        "bpm_reached": 100,
    }
    r_new = await client.post(f"/v1/sessions/{sess_id}/rounds/1/results", json=rr_payload, headers=lucia_hdrs)
    assert r_new.status_code == 201
    assert r_new.json()["duplicate"] is False

    r_dup = await client.post(f"/v1/sessions/{sess_id}/rounds/1/results", json=rr_payload, headers=lucia_hdrs)
    assert r_dup.status_code == 200
    assert r_dup.json()["duplicate"] is True

    r_conf = await client.post(
        f"/v1/sessions/{sess_id}/rounds/2/results",
        json={**rr_payload, "technique": "legato"},
        headers=lucia_hdrs,
    )
    assert r_conf.status_code == 409

    # Progress summary
    prog = await client.get("/v1/progress/summary", headers=lucia_hdrs)
    assert prog.status_code == 200
    assert "clean_nps_by_technique" in prog.json()

    # Assignments: student forbidden to create (403), teacher succeeds (201)
    asg_body = {
        "routine_version_id": r_detail["version_id"],
        "student_id": str(USER_LUCIA_ID),
        "notes": "Practicar 3 veces esta semana",
    }
    assert (await client.post("/v1/assignments", json=asg_body, headers=lucia_hdrs)).status_code == 403
    created_asg = await client.post("/v1/assignments", json=asg_body, headers=laura_hdrs)
    assert created_asg.status_code == 201
    assert len((await client.get("/v1/assignments", headers=lucia_hdrs)).json()["items"]) >= 1

    # Admin: Model Registry create + promote with colons in model_key + telemetry + ai-config PUT
    models_resp = await client.get("/v1/admin/models", headers=admin_hdrs)
    assert models_resp.status_code == 200
    assert len(models_resp.json()["items"]) >= 5

    reg = await client.post(
        "/v1/admin/models",
        json={
            "model_key": "ollama:qwen2.5:1.5b-ft",
            "provider": "ollama",
            "base_model": "qwen2.5:1.5b",
            "license": "Apache-2.0",
        },
        headers=admin_hdrs,
    )
    assert reg.status_code == 201
    assert reg.json()["status"] == "shadow"

    prom = await client.post(
        "/v1/admin/models/ollama:qwen2.5:1.5b-ft:promote",
        json={"target_status": "canary", "canary_pct": 20, "reason": "Offline eval >95%"},
        headers=admin_hdrs,
    )
    assert prom.status_code == 200
    assert prom.json()["status"] == "canary"
    assert prom.json()["canary_pct"] == 20

    cfg_put = await client.put(
        "/v1/admin/ai-config",
        json={"execution_mode": "full_local", "active_ollama_model": "qwen2.5:1.5b"},
        headers=admin_hdrs,
    )
    assert cfg_put.status_code == 200
    assert cfg_put.json()["execution_mode"] == "full_local"
    assert cfg_put.json()["active_fallback_chain"] == ["ollama:qwen2.5:1.5b", "deterministic:l2-template"]

    telem = await client.get("/v1/admin/telemetry", headers=admin_hdrs)
    assert telem.status_code == 200
    assert "spend_month_usd" in telem.json()
    assert "breakers" in telem.json()
