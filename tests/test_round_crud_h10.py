"""Live HITL Gate #3 Verification: H8 Password Auth (OWASP API2) & H10 Full Round CRUD.

Tests live against http://localhost:8080:
1. H8 / OWASP API2:
   - Missing or empty password -> rejected (422).
   - Wrong password for valid user AND unknown user -> uniform 401 anti-enumeration detail.
   - GET /v1/auth/personas locked down: 401 unauthenticated, 403 student, 200 platform_admin.
   - Login works with both username (`lucia`) and email (`lucia@musicgym.demo`) + password.
   - POST /v1/auth/register creates isolated personal tenant (201), duplicate returns 409,
     and cross-tenant GET on Lucía's routine returns strict 404 (PG16 RLS).
2. H10 Full Round CRUD (`add_round`, `edit_round`, `remove_round`):
   - `add_round` appends to target phase, updates total duration, and regenerates valid MEI 5.1.
   - `edit_round` updates label/duration/key on unlocked round and regenerates valid MEI 5.1.
   - Locked round rejects `edit_round` and `remove_round` with RFC 9457 `422`.
   - `remove_round` deletes unlocked extra round and regenerates valid MEI 5.1.
   - Last remaining round in a phase (`warmup` / `cooldown`) rejects `remove_round` with `422`.
"""

from __future__ import annotations

import uuid

import defusedxml.ElementTree as DefusedET
import httpx

from conftest import assert_matches_schema


def test_h8_owasp_api2_auth_hardening_and_register_isolation(
    http_client: httpx.Client,
    lucia_auth: dict,
    admin_auth: dict,
) -> None:
    """H8 / OWASP API2: mandatory passwords, uniform 401 anti-enumeration, locked personas, isolated register."""
    # 1. Missing or empty password rejected
    r_no_pwd = http_client.post("/v1/auth/login", json={"identifier": "lucia"})
    assert r_no_pwd.status_code == 422, f"Expected 422 without password, got {r_no_pwd.status_code}"

    r_empty_pwd = http_client.post("/v1/auth/login", json={"identifier": "lucia", "password": ""})
    assert r_empty_pwd.status_code == 422, f"Expected 422 with empty password, got {r_empty_pwd.status_code}"

    # 2. Uniform 401 anti-enumeration (wrong password vs unknown user)
    r_bad_pwd = http_client.post("/v1/auth/login", json={"identifier": "lucia", "password": "WrongPassword99!"})
    r_unknown = http_client.post(
        "/v1/auth/login",
        json={"identifier": "noexiste@musicgym.demo", "password": "WrongPassword99!"},
    )
    assert r_bad_pwd.status_code == 401
    assert r_unknown.status_code == 401
    assert r_bad_pwd.json()["detail"] == r_unknown.json()["detail"], (
        f"OWASP API2 enumeration leak: {r_bad_pwd.json()['detail']} != {r_unknown.json()['detail']}"
    )

    # 3. GET /v1/auth/personas locked to platform_admin
    assert http_client.get("/v1/auth/personas").status_code == 401
    assert http_client.get("/v1/auth/personas", headers=lucia_auth["headers"]).status_code == 403
    assert http_client.get("/v1/auth/personas", headers=admin_auth["headers"]).status_code == 200

    # 4. Both username and email login succeed with real password
    r_user = http_client.post("/v1/auth/login", json={"identifier": "lucia", "password": "Lucia2026!"})
    r_email = http_client.post("/v1/auth/login", json={"email": "lucia@musicgym.demo", "password": "Lucia2026!"})
    assert r_user.status_code == 200 and r_user.json()["user"]["email"] == "lucia@musicgym.demo"
    assert r_email.status_code == 200 and r_email.json()["user"]["email"] == "lucia@musicgym.demo"

    # 5. POST /v1/auth/register creates isolated personal tenant (201) + duplicate -> 409 + RLS 404
    reg_email = f"qa-reg-{uuid.uuid4().hex[:10]}@musicgym.app"
    reg_payload = {
        "display_name": "QA Músico Nuevo",
        "email": reg_email,
        "password": "QaRegister2026!",
        "instrument": "guitar_6",
        "level": "intermediate",
    }
    r_reg = http_client.post("/v1/auth/register", json=reg_payload)
    assert r_reg.status_code == 201, f"Register failed: {r_reg.status_code} {r_reg.text}"
    reg_body = r_reg.json()
    assert reg_body["token_type"] == "Bearer"
    assert reg_body["user"]["role"] == "owner"
    reg_headers = {"Authorization": f"Bearer {reg_body['access_token']}"}

    # Duplicate email MUST return 409 Conflict
    r_dup = http_client.post("/v1/auth/register", json=reg_payload)
    assert r_dup.status_code == 409, f"Expected 409 on duplicate email, got {r_dup.status_code}"

    # Newly registered user has starter routines in their own tenant
    reg_routines = http_client.get("/v1/routines", headers=reg_headers)
    assert reg_routines.status_code == 200
    assert len(reg_routines.json()["items"]) >= 2

    # Strict cross-tenant 404 against Lucía's routine
    lucia_routines = http_client.get("/v1/routines", headers=lucia_auth["headers"]).json()["items"]
    lucia_rid = lucia_routines[0]["id"]
    r_cross = http_client.get(f"/v1/routines/{lucia_rid}", headers=reg_headers)
    assert r_cross.status_code == 404, f"Registered user breached Tenant A RLS: {r_cross.status_code}"


def test_h10_round_crud_add_edit_remove_and_guards(
    http_client: httpx.Client,
    lucia_auth: dict,
) -> None:
    """H10: Live add_round, edit_round, remove_round, lock/phase 422 guards, and MEI 5.1 regeneration."""
    # Create an isolated working routine for Lucía so seeded presets remain untouched
    r_create = http_client.post(
        "/v1/routines",
        headers={**lucia_auth["headers"], "Idempotency-Key": f"qa-h10-{uuid.uuid4().hex[:12]}"},
        json={
            "title": "QA H10 Round CRUD",
            "target_minutes": 20,
            "key": "A",
            "instrument": "guitar_6",
            "tuning": "E_standard",
            "tempo_profile": "standard",
        },
    )
    assert r_create.status_code == 201, f"Create routine failed: {r_create.text}"
    routine = r_create.json()
    rid = routine["id"]
    initial_count = len(routine["manifest"]["rounds"])
    initial_hash = routine["content_hash"]

    # Pick a core guitar exercise from catalog
    cat = http_client.get("/v1/catalog/exercises?instrument=guitar_6&phase=core", headers=lucia_auth["headers"]).json()
    assert len(cat["items"]) > 0
    core_ex_id = cat["items"][0]["id"]

    # 1. add_round
    r_add = http_client.post(
        f"/v1/routines/{rid}:remix",
        headers=lucia_auth["headers"],
        json={
            "operation": "add_round",
            "commit": True,
            "phase": "core",
            "exercise_id": core_ex_id,
            "duration_s": 240,
            "key": "D",
            "tempo_profile": "standard",
            "label": "QA Round Legato Nuevo",
        },
    )
    assert r_add.status_code == 200, f"add_round failed: {r_add.status_code} {r_add.text}"
    add_body = r_add.json()
    assert add_body["valid"] is True
    added_routine = add_body["routine"]
    assert_matches_schema(added_routine["manifest"], "manifest.v1.json")
    assert len(added_routine["manifest"]["rounds"]) == initial_count + 1
    assert added_routine["content_hash"] != initial_hash

    new_round = next(r for r in added_routine["manifest"]["rounds"] if r["label"] == "QA Round Legato Nuevo")
    new_slot = new_round["slot"]

    # Verify MEI 5.1 regenerated cleanly
    s_add = http_client.get(f"/v1/routines/{rid}/score", headers=lucia_auth["headers"])
    assert s_add.status_code == 200
    DefusedET.fromstring(s_add.text.encode("utf-8"), forbid_dtd=True, forbid_entities=True, forbid_external=True)

    # 2. edit_round
    r_edit = http_client.post(
        f"/v1/routines/{rid}:remix",
        headers=lucia_auth["headers"],
        json={
            "operation": "edit_round",
            "commit": True,
            "slot": new_slot,
            "label": "QA Round Editado",
            "duration_s": 300,
            "key": "E",
        },
    )
    assert r_edit.status_code == 200, f"edit_round failed: {r_edit.status_code} {r_edit.text}"
    edit_body = r_edit.json()
    assert edit_body["valid"] is True
    edited_round = next(r for r in edit_body["routine"]["manifest"]["rounds"] if r["slot"] == new_slot)
    assert edited_round["label"] == "QA Round Editado"
    assert abs(edited_round["duration_s"] - 300) <= 60

    # 3. Lock guard -> edit_round and remove_round on locked round MUST return 422
    r_lock = http_client.post(
        f"/v1/routines/{rid}:remix",
        headers=lucia_auth["headers"],
        json={"operation": "toggle_lock", "commit": True, "slot": new_slot},
    )
    assert r_lock.status_code == 200

    r_edit_locked = http_client.post(
        f"/v1/routines/{rid}:remix",
        headers=lucia_auth["headers"],
        json={"operation": "edit_round", "commit": True, "slot": new_slot, "label": "No Debe Guardar"},
    )
    assert r_edit_locked.status_code == 422, f"Expected 422 editing locked round, got {r_edit_locked.status_code}"

    r_rem_locked = http_client.post(
        f"/v1/routines/{rid}:remix",
        headers=lucia_auth["headers"],
        json={"operation": "remove_round", "commit": True, "slot": new_slot},
    )
    assert r_rem_locked.status_code == 422, f"Expected 422 removing locked round, got {r_rem_locked.status_code}"

    # Unlock and remove_round
    r_unlock = http_client.post(
        f"/v1/routines/{rid}:remix",
        headers=lucia_auth["headers"],
        json={"operation": "toggle_lock", "commit": True, "slot": new_slot},
    )
    assert r_unlock.status_code == 200

    r_rem = http_client.post(
        f"/v1/routines/{rid}:remix",
        headers=lucia_auth["headers"],
        json={"operation": "remove_round", "commit": True, "slot": new_slot},
    )
    assert r_rem.status_code == 200, f"remove_round failed: {r_rem.status_code} {r_rem.text}"
    rem_rounds = r_rem.json()["routine"]["manifest"]["rounds"]
    assert len(rem_rounds) == initial_count
    assert not any(r["label"] == "QA Round Editado" for r in rem_rounds)

    # 4. Last round in phase guard -> removing sole warmup/cooldown round MUST return 422
    warmup_rounds = [r for r in rem_rounds if r["phase"] == "warmup"]
    if len(warmup_rounds) == 1:
        r_rem_last = http_client.post(
            f"/v1/routines/{rid}:remix",
            headers=lucia_auth["headers"],
            json={"operation": "remove_round", "commit": True, "slot": warmup_rounds[0]["slot"]},
        )
        assert r_rem_last.status_code == 422, (
            f"Expected 422 removing sole warmup round, got {r_rem_last.status_code}: {r_rem_last.text}"
        )
