"""Tests for H8 Mandatory Password Auth (OWASP API2), Register, and H10 Full Round CRUD API."""

from __future__ import annotations

import httpx
import pytest

from app.db.seed_data import DEMO_USER_PASSWORDS, hash_local_password, verify_local_password
from app.security.mei_guard import validate_mei_safety
from tests.conftest import login_as


def test_h8_verify_local_password_hardening() -> None:
    assert verify_local_password("anything", None) is False
    assert verify_local_password("anything", "") is False
    assert verify_local_password("", hash_local_password("Secret123!")) is False
    assert verify_local_password(None, hash_local_password("Secret123!")) is False
    h1 = hash_local_password("Secret123!")
    h2 = hash_local_password("Secret123!")
    # Random per-call salt produces distinct hashes
    assert h1 != h2
    assert verify_local_password("Secret123!", h1) is True
    assert verify_local_password("WrongPass!", h1) is False


@pytest.mark.asyncio
async def test_h8_mandatory_password_username_email_login_and_anti_enumeration(
    client: httpx.AsyncClient,
) -> None:
    # 1. Missing or empty password rejected with 422
    r_no_pw = await client.post("/v1/auth/login", json={"identifier": "lucia"})
    assert r_no_pw.status_code == 422
    r_empty_pw = await client.post("/v1/auth/login", json={"identifier": "lucia", "password": ""})
    assert r_empty_pw.status_code == 422

    # 2. Uniform 401 on wrong password AND unknown user (anti-enumeration, OWASP API2)
    r_wrong = await client.post("/v1/auth/login", json={"identifier": "lucia", "password": "WrongPassword99!"})
    r_unknown = await client.post("/v1/auth/login", json={"identifier": "nobody", "password": "WrongPassword99!"})
    assert r_wrong.status_code == 401
    assert r_unknown.status_code == 401
    assert r_wrong.json()["detail"] == r_unknown.json()["detail"] == "Usuario o contraseña incorrectos."

    # 3. Login by username ("lucia") AND by full email ("laura@musicgym.demo")
    r_user = await client.post(
        "/v1/auth/login",
        json={"identifier": "lucia", "password": DEMO_USER_PASSWORDS["lucia@musicgym.demo"]},
    )
    assert r_user.status_code == 200
    assert r_user.json()["user"]["email"] == "lucia@musicgym.demo"
    assert r_user.json()["user"]["role"] == "student"

    r_email = await client.post(
        "/v1/auth/login",
        json={"email": "laura@musicgym.demo", "password": DEMO_USER_PASSWORDS["laura@musicgym.demo"]},
    )
    assert r_email.status_code == 200
    assert r_email.json()["user"]["role"] == "teacher"

    # 4. /v1/auth/personas locked down: 401 unauthenticated, 403 student, 200 admin
    assert (await client.get("/v1/auth/personas")).status_code == 401
    lucia_hdrs = {"Authorization": f"Bearer {r_user.json()['access_token']}"}
    assert (await client.get("/v1/auth/personas", headers=lucia_hdrs)).status_code == 403
    admin_hdrs = await login_as(client, "admin@musicgym.demo")
    assert (await client.get("/v1/auth/personas", headers=admin_hdrs)).status_code == 200


@pytest.mark.asyncio
async def test_h8_register_creates_isolated_tenant_and_rejects_duplicate_email(
    client: httpx.AsyncClient,
) -> None:
    reg = await client.post(
        "/v1/auth/register",
        json={
            "display_name": "Sofía Gómez",
            "email": "sofia@musicgym.app",
            "password": "SofiaPassword2026!",
            "instrument": "guitar_6",
            "level": "beginner",
        },
    )
    assert reg.status_code == 201, reg.text
    body = reg.json()
    assert body["token_type"] == "Bearer"
    assert body["user"]["email"] == "sofia@musicgym.app"
    assert body["user"]["role"] == "owner"

    sofia_hdrs = {"Authorization": f"Bearer {body['access_token']}"}
    # Starter routines seeded in Sofía's isolated personal tenant
    sofia_routines = (await client.get("/v1/routines", headers=sofia_hdrs)).json()["items"]
    assert len(sofia_routines) == 2

    # Cross-tenant isolation: Lucía gets 404 accessing Sofía's routine
    lucia_hdrs = await login_as(client, "lucia@musicgym.demo")
    assert (await client.get(f"/v1/routines/{sofia_routines[0]['id']}", headers=lucia_hdrs)).status_code == 404

    # Duplicate email returns 409 Conflict
    dup = await client.post(
        "/v1/auth/register",
        json={
            "display_name": "Sofía Duplicada",
            "email": "SOFIA@musicgym.app",
            "password": "AnotherPassword2026!",
        },
    )
    assert dup.status_code == 409


@pytest.mark.asyncio
async def test_h10_round_crud_add_edit_remove_and_guards(client: httpx.AsyncClient) -> None:
    lucia_hdrs = await login_as(client, "lucia@musicgym.demo")
    routines = (await client.get("/v1/routines", headers=lucia_hdrs)).json()["items"]
    rid = next(r for r in routines if r["instrument"] == "guitar_6")["id"]
    detail = (await client.get(f"/v1/routines/{rid}", headers=lucia_hdrs)).json()
    orig_count = len(detail["dsl"]["rounds"])

    exercises = (await client.get("/v1/catalog/exercises?instrument=guitar_6", headers=lucia_hdrs)).json()["items"]
    core_ex = next(ex for ex in exercises if ex["phase_default"] == "core")

    # 1. add_round
    add_resp = await client.post(
        f"/v1/routines/{rid}:remix",
        json={
            "operation": "add_round",
            "phase": "core",
            "exercise_id": core_ex["id"],
            "duration_s": 180,
            "key": "G",
            "tempo_profile": "standard",
            "label": "Round Extra de Prueba",
            "commit": True,
        },
        headers=lucia_hdrs,
    )
    assert add_resp.status_code == 200, add_resp.text
    after_add = add_resp.json()["routine"]
    assert len(after_add["dsl"]["rounds"]) == orig_count + 1
    added_round = next(r for r in after_add["dsl"]["rounds"] if r["label"] == "Round Extra de Prueba")

    # MEI score regenerated and safe
    mei_resp = await client.get(f"/v1/routines/{rid}/score", headers=lucia_hdrs)
    assert mei_resp.status_code == 200
    assert validate_mei_safety(mei_resp.text, verify_hash=True).valid is True

    # 2. edit_round on unlocked round
    edit_resp = await client.post(
        f"/v1/routines/{rid}:remix",
        json={
            "operation": "edit_round",
            "slot": added_round["slot"],
            "label": "Round Editado",
            "duration_s": 240,
            "tempo_profile": "conservative",
            "commit": True,
        },
        headers=lucia_hdrs,
    )
    assert edit_resp.status_code == 200, edit_resp.text
    after_edit = edit_resp.json()["routine"]
    edited = next(r for r in after_edit["dsl"]["rounds"] if r["slot"] == added_round["slot"])
    assert edited["label"] == "Round Editado"

    # 3. Lock the round, then verify edit_round & remove_round return 422 Problem Details
    lock_resp = await client.post(
        f"/v1/routines/{rid}:remix",
        json={"operation": "toggle_lock", "slot": added_round["slot"], "commit": True},
        headers=lucia_hdrs,
    )
    assert lock_resp.status_code == 200

    locked_edit = await client.post(
        f"/v1/routines/{rid}:remix",
        json={"operation": "edit_round", "slot": added_round["slot"], "label": "Bloqueado", "commit": True},
        headers=lucia_hdrs,
    )
    assert locked_edit.status_code == 422
    assert locked_edit.headers["content-type"].startswith("application/problem+json")

    locked_rm = await client.post(
        f"/v1/routines/{rid}:remix",
        json={"operation": "remove_round", "slot": added_round["slot"], "commit": True},
        headers=lucia_hdrs,
    )
    assert locked_rm.status_code == 422

    # 4. Unlock and remove_round cleanly
    await client.post(
        f"/v1/routines/{rid}:remix",
        json={"operation": "toggle_lock", "slot": added_round["slot"], "commit": True},
        headers=lucia_hdrs,
    )
    rm_resp = await client.post(
        f"/v1/routines/{rid}:remix",
        json={"operation": "remove_round", "slot": added_round["slot"], "commit": True},
        headers=lucia_hdrs,
    )
    assert rm_resp.status_code == 200, rm_resp.text
    assert len(rm_resp.json()["routine"]["dsl"]["rounds"]) == orig_count
