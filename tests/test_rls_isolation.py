"""Live PostgreSQL 16 RLS Isolation & Ley 25.326 Health Privacy Verification Suite.

Verifies:
1. Role `mgym_app` has `rolbypassrls = false` (NOBYPASSRLS) and least privileges.
2. All 13 tenant tables have `relrowsecurity = true` AND `relforcerowsecurity = true`.
3. Direct SQL queries as `mgym_app` strictly enforce `app.tenant_id` isolation.
4. Immutable hash-chained `audit_log` rejects UPDATE and DELETE at DB trigger level.
5. Cross-tenant HTTP GET/POST/PUT between Lucía (Tenant A) and Tomás (Tenant B)
   on routines, scores, sessions, jobs, assignments, and profile return strict `404`
   (never `200`, never `403` leaking resource existence).
6. Teacher dashboard (`GET /v1/teachers/me/students/progress`) as Prof. Laura returns
   ONLY `pain_semaphore` (`green|amber|red`) and NEVER raw pain scores (Ley 25.326).
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import httpx
import psycopg
import pytest

from conftest import (
    PG_ADMIN_DSN,
    TENANT_A_ID,
    TENANT_B_ID,
    TENANT_RLS_TABLES,
    USER_TOMAS_ID,
    wait_for_job,
)


def test_pg_role_mgym_app_nobypassrls(pg_admin_conn: psycopg.Connection) -> None:
    """DB role `mgym_app` must have rolbypassrls=false and non-superuser attributes."""
    with pg_admin_conn.cursor() as cur:
        cur.execute(
            """
            SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls
            FROM pg_roles
            WHERE rolname = 'mgym_app'
            """
        )
        row = cur.fetchone()
    assert row is not None, "Role mgym_app not found in pg_roles"
    rolname, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls = row
    assert rolname == "mgym_app"
    assert rolsuper is False, "mgym_app must NOT be superuser"
    assert rolcreatedb is False, "mgym_app must NOT have CREATEDB"
    assert rolcreaterole is False, "mgym_app must NOT have CREATEROLE"
    assert rolbypassrls is False, "CRITICAL: mgym_app MUST have rolbypassrls = false"


def test_all_13_tenant_tables_enable_and_force_rls(pg_admin_conn: psycopg.Connection) -> None:
    """All 13 tenant tables must have relrowsecurity=true AND relforcerowsecurity=true."""
    assert len(TENANT_RLS_TABLES) == 13
    with pg_admin_conn.cursor() as cur:
        cur.execute(
            """
            SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relname = ANY(%s)
            """,
            (list(TENANT_RLS_TABLES),),
        )
        rows = {r[0]: (r[1], r[2]) for r in cur.fetchall()}

    missing = set(TENANT_RLS_TABLES) - set(rows.keys())
    assert not missing, f"Missing tenant tables in public schema: {sorted(missing)}"

    for table_name in TENANT_RLS_TABLES:
        rls_enabled, rls_forced = rows[table_name]
        assert rls_enabled is True, f"Table {table_name} missing ENABLE ROW LEVEL SECURITY"
        assert rls_forced is True, f"Table {table_name} missing FORCE ROW LEVEL SECURITY"


def test_direct_sql_rls_enforcement_as_mgym_app(pg_app_conn: psycopg.Connection) -> None:
    """Direct SQL queries as mgym_app see zero rows without GUC and only own tenant with GUC."""
    with pg_app_conn.cursor() as cur:
        # 1. No tenant context -> 0 routines visible
        cur.execute("SELECT count(*) FROM routine")
        assert cur.fetchone()[0] == 0, "mgym_app must see 0 routines when app.tenant_id is unset"

        # 2. Tenant A context -> only Tenant A rows
        cur.execute("SELECT set_config('app.tenant_id', %s, true)", (TENANT_A_ID,))
        cur.execute("SELECT DISTINCT tenant_id::text FROM routine")
        tenant_ids_a = {r[0] for r in cur.fetchall()}
        assert tenant_ids_a == {TENANT_A_ID}, f"Expected only Tenant A rows, got {tenant_ids_a}"

        cur.execute("SELECT id::text FROM routine LIMIT 1")
        tenant_a_routine_id = cur.fetchone()[0]

    pg_app_conn.rollback()

    with pg_app_conn.cursor() as cur:
        # 3. Tenant B context -> cannot see Tenant A's routine ID
        cur.execute("SELECT set_config('app.tenant_id', %s, true)", (TENANT_B_ID,))
        cur.execute("SELECT id::text FROM routine WHERE id = %s", (tenant_a_routine_id,))
        assert cur.fetchone() is None, "Tenant B must NEVER see Tenant A routine via SQL"

        cur.execute("SELECT DISTINCT tenant_id::text FROM routine")
        tenant_ids_b = {r[0] for r in cur.fetchall()}
        assert tenant_ids_b == {TENANT_B_ID}, f"Expected only Tenant B rows, got {tenant_ids_b}"


def test_audit_log_immutability_trigger(pg_admin_conn: psycopg.Connection) -> None:
    """audit_log must reject UPDATE and DELETE via database trigger."""
    with pg_admin_conn.cursor() as cur:
        cur.execute("SELECT seq FROM audit_log ORDER BY seq ASC LIMIT 1")
        row = cur.fetchone()
        assert row is not None, "Expected at least genesis entry in audit_log"
        seq = row[0]

        cur.execute("SAVEPOINT sp_upd")
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            cur.execute("UPDATE audit_log SET action = 'tampered' WHERE seq = %s", (seq,))
        cur.execute("ROLLBACK TO SAVEPOINT sp_upd")

        cur.execute("SAVEPOINT sp_del")
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            cur.execute("DELETE FROM audit_log WHERE seq = %s", (seq,))
        cur.execute("ROLLBACK TO SAVEPOINT sp_del")


def test_http_cross_tenant_strict_404_isolation(
    http_client: httpx.Client,
    lucia_auth: dict,
    laura_auth: dict,
    tomas_auth: dict,
) -> None:
    """Cross-tenant GET/POST/PUT between Lucía (Tenant A) and Tomás (Tenant B) MUST return 404."""
    # 1. Verify zero routine ID overlap between Tenant A and Tenant B
    r_lucia = http_client.get("/v1/routines", headers=lucia_auth["headers"])
    r_tomas = http_client.get("/v1/routines", headers=tomas_auth["headers"])
    assert r_lucia.status_code == 200
    assert r_tomas.status_code == 200

    lucia_ids = {item["id"] for item in r_lucia.json()["items"]}
    tomas_ids = {item["id"] for item in r_tomas.json()["items"]}
    assert len(lucia_ids) >= 8, "Tenant A should have seeded preset routines"
    assert len(tomas_ids) >= 8, "Tenant B should have seeded preset routines"
    assert lucia_ids.isdisjoint(tomas_ids), "Tenant A and Tenant B routine IDs must not overlap"

    lucia_routine_id = next(iter(lucia_ids))

    # 2. Tomás (Tenant B) creates a fresh routine, session, round result, and AI job
    create_resp = http_client.post(
        "/v1/routines",
        headers={**tomas_auth["headers"], "Idempotency-Key": f"qa-rls-{uuid.uuid4().hex[:16]}"},
        json={
            "title": "QA Privada Tomas Bajo",
            "target_minutes": 20,
            "key": "E",
            "instrument": "bass_4",
            "tuning": "bass_4_standard",
            "tempo_profile": "standard",
        },
    )
    assert create_resp.status_code == 201, f"Tomas routine create failed: {create_resp.text}"
    tomas_routine = create_resp.json()
    tomas_routine_id = tomas_routine["id"]
    tomas_version_id = tomas_routine["version_id"]

    tomas_session_id = str(uuid.uuid4())
    sess_resp = http_client.put(
        f"/v1/sessions/{tomas_session_id}",
        headers=tomas_auth["headers"],
        json={
            "routine_version_id": tomas_version_id,
            "started_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    assert sess_resp.status_code == 200, f"Tomas session create failed: {sess_resp.text}"

    # Trigger an F2 AI job owned by Tomás (Tenant B)
    job_resp = http_client.post(
        f"/v1/routines/{tomas_routine_id}:propose-edit",
        headers={**tomas_auth["headers"], "Idempotency-Key": f"qa-rls-job-{uuid.uuid4().hex[:12]}"},
        json={"prompt": "Hacela de 25 min para bajo tranquilo"},
    )
    assert job_resp.status_code == 202, f"Tomas job create failed: {job_resp.text}"
    tomas_job_id = job_resp.json()["job_id"]
    # Wait briefly so worker cleans queue cleanly
    wait_for_job(http_client, tomas_auth["headers"], tomas_job_id, timeout_s=60.0)

    # 3. Lucía (Tenant A) attempts EVERY cross-tenant access on Tomás's (Tenant B) resources -> STRICT 404!
    cross_checks: list[tuple[str, httpx.Response]] = [
        ("GET foreign routine", http_client.get(f"/v1/routines/{tomas_routine_id}", headers=lucia_auth["headers"])),
        ("GET foreign score", http_client.get(f"/v1/routines/{tomas_routine_id}/score", headers=lucia_auth["headers"])),
        (
            "POST foreign remix",
            http_client.post(
                f"/v1/routines/{tomas_routine_id}:remix",
                headers=lucia_auth["headers"],
                json={"operation": "rescale", "target_minutes": 15, "commit": False},
            ),
        ),
        (
            "POST foreign propose-edit",
            http_client.post(
                f"/v1/routines/{tomas_routine_id}:propose-edit",
                headers={**lucia_auth["headers"], "Idempotency-Key": f"qa-x-edit-{uuid.uuid4().hex[:12]}"},
                json={"prompt": "Intentar editar rutina ajena"},
            ),
        ),
        (
            "POST foreign versions commit",
            http_client.post(
                f"/v1/routines/{tomas_routine_id}/versions",
                headers={**lucia_auth["headers"], "Idempotency-Key": f"qa-x-ver-{uuid.uuid4().hex[:12]}"},
                json={"source": "manual", "accepted_ops": [{"op": "set_total", "total_minutes": 25}]},
            ),
        ),
        (
            "POST fork foreign routine",
            http_client.post(
                "/v1/routines",
                headers={**lucia_auth["headers"], "Idempotency-Key": f"qa-x-fork-{uuid.uuid4().hex[:12]}"},
                json={
                    "title": "Intentar fork ajeno",
                    "fork_from_routine_id": tomas_routine_id,
                    "target_minutes": 20,
                    "key": "A",
                    "instrument": "guitar_6",
                    "tuning": "E_standard",
                },
            ),
        ),
        (
            "PUT session on foreign routine_version",
            http_client.put(
                f"/v1/sessions/{uuid.uuid4()}",
                headers=lucia_auth["headers"],
                json={
                    "routine_version_id": tomas_version_id,
                    "started_at": datetime.now(timezone.utc).isoformat(),
                },
            ),
        ),
        (
            "POST round result on foreign session",
            http_client.post(
                f"/v1/sessions/{tomas_session_id}/rounds/1/results",
                headers=lucia_auth["headers"],
                json={
                    "client_result_id": str(uuid.uuid4()),
                    "routine_version_id": tomas_version_id,
                    "technique": "bass_fundamentals",
                    "self_rating": "clean",
                    "bpm_target": 80,
                    "bpm_reached": 80,
                },
            ),
        ),
        (
            "POST complete foreign session",
            http_client.post(
                f"/v1/sessions/{tomas_session_id}:complete",
                headers={**lucia_auth["headers"], "Idempotency-Key": f"qa-x-comp-{uuid.uuid4().hex[:12]}"},
                json={"completed_at": datetime.now(timezone.utc).isoformat(), "pain_semaphore": "green"},
            ),
        ),
        ("GET foreign job", http_client.get(f"/v1/jobs/{tomas_job_id}", headers=lucia_auth["headers"])),
        ("POST foreign sse-ticket", http_client.post(f"/v1/jobs/{tomas_job_id}/sse-ticket", headers=lucia_auth["headers"])),
        ("GET foreign job events", http_client.get(f"/v1/jobs/{tomas_job_id}/events", headers=lucia_auth["headers"])),
        # Reverse check: Tomás -> Lucía's routine
        ("Tomás GET Lucía routine", http_client.get(f"/v1/routines/{lucia_routine_id}", headers=tomas_auth["headers"])),
        ("Tomás GET Lucía score", http_client.get(f"/v1/routines/{lucia_routine_id}/score", headers=tomas_auth["headers"])),
    ]

    for label, resp in cross_checks:
        assert resp.status_code == 404, (
            f"RLS ISOLATION FAILURE [{label}]: expected strict 404, got {resp.status_code}: {resp.text}"
        )
        assert "application/problem+json" in resp.headers.get("content-type", ""), (
            f"[{label}] expected RFC 9457 application/problem+json"
        )
        assert resp.json().get("code") == "NOT_FOUND", f"[{label}] unexpected error code: {resp.json()}"

    # 4. Teacher cross-tenant assignment (Laura Tenant A -> Tomás Tenant B) MUST return 404
    lucia_detail = http_client.get(f"/v1/routines/{lucia_routine_id}", headers=laura_auth["headers"]).json()
    cross_assign = http_client.post(
        "/v1/assignments",
        headers={**laura_auth["headers"], "Idempotency-Key": f"qa-x-asg-{uuid.uuid4().hex[:12]}"},
        json={
            "routine_version_id": lucia_detail["version_id"],
            "student_id": USER_TOMAS_ID,
            "notes": "Cross-tenant assignment probe",
        },
    )
    assert cross_assign.status_code == 404, f"Expected 404 for cross-tenant assignment, got {cross_assign.status_code}"


def test_profile_isolation_between_tenants(
    http_client: httpx.Client,
    lucia_auth: dict,
    tomas_auth: dict,
) -> None:
    """PUT /v1/profile/technical for Lucía never leaks into or alters Tomás's profile."""
    p_lucia_before = http_client.get("/v1/profile/technical", headers=lucia_auth["headers"]).json()
    p_tomas_before = http_client.get("/v1/profile/technical", headers=tomas_auth["headers"]).json()
    assert p_lucia_before["instrument"] == "guitar_6"
    assert p_tomas_before["instrument"] == "bass_4"

    orig_minutes = p_lucia_before["minutes_per_day"]
    new_minutes = 40 if orig_minutes != 40 else 35
    try:
        upd = http_client.put(
            "/v1/profile/technical",
            headers=lucia_auth["headers"],
            json={"minutes_per_day": new_minutes},
        )
        assert upd.status_code == 200
        assert upd.json()["minutes_per_day"] == new_minutes

        p_tomas_after = http_client.get("/v1/profile/technical", headers=tomas_auth["headers"]).json()
        assert p_tomas_after["minutes_per_day"] == p_tomas_before["minutes_per_day"]
        assert p_tomas_after["instrument"] == "bass_4"
    finally:
        http_client.put(
            "/v1/profile/technical",
            headers=lucia_auth["headers"],
            json={"minutes_per_day": orig_minutes},
        )


def test_ley_25326_teacher_pain_semaphore_only_and_local_default(
    http_client: httpx.Client,
    lucia_auth: dict,
    laura_auth: dict,
    pg_admin_conn: psycopg.Connection,
) -> None:
    """Ley 25.326:
    1. Default sync_pain_consent=false MUST NOT persist raw pain_score_consented in DB.
    2. Even if consented in DB, teacher endpoint MUST return ONLY pain_semaphore (green|amber|red)
       and NEVER raw pain scores or body area, and ONLY Tenant A students.
    3. Student role (Lucía) gets 403 on teacher & admin endpoints.
    """
    # RBAC check: student cannot access teacher or admin routes
    assert http_client.get("/v1/teachers/me/students/progress", headers=lucia_auth["headers"]).status_code == 403
    assert http_client.get("/v1/admin/ai-config", headers=lucia_auth["headers"]).status_code == 403

    # Snapshot Lucía's pain profile state so we don't leave test-induced restriction flags
    with pg_admin_conn.cursor() as cur:
        cur.execute(
            """
            SELECT pain_restricted, progression_frozen, pain_events_7d
            FROM technical_profile
            WHERE tenant_id = %s AND user_id = %s
            """,
            (TENANT_A_ID, lucia_auth["user"]["user_id"]),
        )
        orig_pain_restricted, orig_prog_frozen, orig_pain_events = cur.fetchone()

    lucia_routines = http_client.get("/v1/routines", headers=lucia_auth["headers"]).json()["items"]
    lucia_detail = http_client.get(f"/v1/routines/{lucia_routines[0]['id']}", headers=lucia_auth["headers"]).json()

    # Session 1: sync_pain_consent=False (default) with raw pain score 6 -> DB must store NULL
    sid_no_consent = str(uuid.uuid4())
    sid_consented = str(uuid.uuid4())
    try:
        for sid, consent, score, area in (
            (sid_no_consent, False, 6, "muñeca izquierda"),
            (sid_consented, True, 5, "antebrazo"),
        ):
            r_up = http_client.put(
                f"/v1/sessions/{sid}",
                headers=lucia_auth["headers"],
                json={
                    "routine_version_id": lucia_detail["version_id"],
                    "started_at": datetime.now(timezone.utc).isoformat(),
                },
            )
            assert r_up.status_code == 200
            r_comp = http_client.post(
                f"/v1/sessions/{sid}:complete",
                headers={**lucia_auth["headers"], "Idempotency-Key": f"qa-pain-{uuid.uuid4().hex[:12]}"},
                json={
                    "completed_at": datetime.now(timezone.utc).isoformat(),
                    "pain_semaphore": "amber",
                    "pain_score_consented": score,
                    "pain_body_area": area,
                    "sync_pain_consent": consent,
                },
            )
            assert r_comp.status_code == 200, f"Complete session failed: {r_comp.text}"
            assert r_comp.json()["pain_semaphore"] in ("amber", "red")

        # Verify DB persistence policy (Ley 25.326)
        with pg_admin_conn.cursor() as cur:
            cur.execute(
                "SELECT pain_semaphore, pain_score_consented, pain_body_area FROM practice_session WHERE id = %s",
                (sid_no_consent,),
            )
            sem1, score1, area1 = cur.fetchone()
            assert sem1 in ("amber", "red")
            assert score1 is None, "CRITICAL Ley 25.326: raw pain score persisted without consent!"
            assert area1 is None, "CRITICAL Ley 25.326: pain_body_area persisted without consent!"

            cur.execute(
                "SELECT pain_semaphore, pain_score_consented FROM practice_session WHERE id = %s",
                (sid_consented,),
            )
            sem2, score2 = cur.fetchone()
            assert sem2 in ("amber", "red")
            assert score2 == 5

        # Teacher Laura fetches student progress -> MUST return semaphore ONLY, zero raw pain fields!
        t_resp = http_client.get("/v1/teachers/me/students/progress", headers=laura_auth["headers"])
        assert t_resp.status_code == 200, f"Teacher progress failed: {t_resp.text}"
        payload = t_resp.json()
        raw_json = json.dumps(payload, ensure_ascii=False).lower()

        assert "pain_score" not in raw_json, f"Raw pain_score leaked to teacher: {raw_json}"
        assert "pain_body_area" not in raw_json, f"pain_body_area leaked to teacher: {raw_json}"
        assert "antebrazo" not in raw_json, f"Body area text leaked to teacher: {raw_json}"
        assert "muñeca" not in raw_json, f"Body area text leaked to teacher: {raw_json}"
        assert USER_TOMAS_ID not in raw_json, "Tenant B student Tomás leaked into Tenant A teacher dashboard!"

        students = payload["students"]
        assert len(students) >= 1
        allowed_student_keys = {
            "student_id",
            "display_name",
            "routine_title",
            "adherence_7d_pct",
            "sessions_7d",
            "weekly_goal",
            "trend",
            "pain_semaphore",
        }
        for st in students:
            assert set(st.keys()) <= allowed_student_keys, f"Unexpected keys in teacher student row: {st.keys()}"
            assert st["pain_semaphore"] in ("green", "amber", "red")
    finally:
        # Clean up QA synthetic pain sessions & restore Lucía's clean seeded profile flags
        with psycopg.connect(PG_ADMIN_DSN, autocommit=True) as clean_conn:
            with clean_conn.cursor() as cur:
                cur.execute("DELETE FROM practice_session WHERE id = ANY(%s)", ([sid_no_consent, sid_consented],))
                cur.execute(
                    """
                    UPDATE technical_profile
                    SET pain_restricted = %s, progression_frozen = %s, pain_events_7d = %s
                    WHERE tenant_id = %s AND user_id = %s
                    """,
                    (orig_pain_restricted, orig_prog_frozen, orig_pain_events, TENANT_A_ID, lucia_auth["user"]["user_id"]),
                )
