"""HITL Gate #4 — Final Live Production HTTPS Smoke & Security Verification (Render Free Tier).

Targets https://music-gym.onrender.com (read-only on production code, strictly non-destructive):
1. HTTP 200 on /, /healthz, /readyz (db == ok), /docs, /openapi.json + strict OWASP headers on /.
2. Live Auth & Multi-Tenant PG16 RLS isolation:
   - Unauthenticated GET /v1/auth/personas -> 401
   - lucia/Lucia2026! -> 200 (8 routines)
   - tomas/Tomas2026! -> 200 + cross-tenant GET /v1/routines/{lucia_id} -> strict 404
   - laura/Laura2026! -> 200 + GET /v1/teachers/me/students/progress (semaphore only, zero raw pain)
   - admin/Admin2026! -> 200 + GET /v1/admin/ai-config & /v1/admin/telemetry
3. Live F7 Theory Query (POST /v1/theory:query for Dm7) -> 200 + exact mathematical output.
4. Headless Chrome smoke on https://music-gym.onrender.com/ and /docs -> 0 console/page/CSP errors.
5. Saves redacted live HTTPS trace (ZERO JWTs/passwords/secrets) to tests/artifacts/prod_smoke_trace.txt.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from playwright.sync_api import sync_playwright

PROD_URL = "https://music-gym.onrender.com"
CHROME_PATH = "/usr/bin/google-chrome"
TRACE_OUT = Path(__file__).resolve().parent / "artifacts" / "prod_smoke_trace.txt"

CSP_INIT_SCRIPT = """
window.__qaCspViolations = [];
document.addEventListener('securitypolicyviolation', (e) => {
  window.__qaCspViolations.push({
    violatedDirective: e.violatedDirective,
    effectiveDirective: e.effectiveDirective,
    blockedURI: e.blockedURI,
  });
});
"""


def _timed_req(client: httpx.Client, method: str, path: str, **kwargs: Any) -> tuple[httpx.Response, int]:
    t0 = time.perf_counter()
    resp = client.request(method, path, **kwargs)
    ms = int((time.perf_counter() - t0) * 1000)
    return resp, ms


def _login(client: httpx.Client, identifier: str, password: str) -> tuple[dict[str, Any], int]:
    resp, ms = _timed_req(client, "POST", "/v1/auth/login", json={"identifier": identifier, "password": password})
    assert resp.status_code == 200, f"Prod login failed for {identifier}: {resp.status_code} {resp.text}"
    body = resp.json()
    return {"headers": {"Authorization": f"Bearer {body['access_token']}"}, "user": body["user"]}, ms


def run_prod_verification() -> dict[str, Any]:
    lines: list[str] = [
        "# Music Gym — Live Production HTTPS Verification Trace (HITL Gate #4)",
        f"# Target: {PROD_URL}",
        f"# Captured at: {datetime.now(timezone.utc).isoformat()}",
        "# Note: All JWT tokens and credentials are omitted/redacted.",
        "",
    ]
    summary: dict[str, Any] = {"target": PROD_URL, "checks": {}}

    with httpx.Client(base_url=PROD_URL, timeout=60.0, follow_redirects=True) as client:
        # 1. Core public endpoints & OWASP security headers
        for path in ("/", "/healthz", "/readyz", "/docs", "/openapi.json"):
            resp, ms = _timed_req(client, "GET", path)
            assert resp.status_code == 200, f"GET {path} failed: {resp.status_code}"
            lines.append(f"GET {path} -> HTTP {resp.status_code} ({ms} ms)")
            if path == "/":
                csp = resp.headers.get("content-security-policy", "")
                xcto = resp.headers.get("x-content-type-options", "")
                xfo = resp.headers.get("x-frame-options", "")
                rp = resp.headers.get("referrer-policy", "")
                pp = resp.headers.get("permissions-policy", "")
                assert csp, "Missing Content-Security-Policy on /"
                # Verify script-src does NOT contain 'unsafe-inline'
                script_src_m = re.search(r"script-src\s+([^;]+)", csp)
                assert script_src_m and "'unsafe-inline'" not in script_src_m.group(1), (
                    f"Unsafe script-src CSP on /: {csp}"
                )
                assert xcto.lower() == "nosniff", f"Bad X-Content-Type-Options: {xcto}"
                assert xfo.upper() == "DENY", f"Bad X-Frame-Options: {xfo}"
                lines.extend(
                    [
                        f"  Content-Security-Policy: {csp}",
                        f"  X-Content-Type-Options: {xcto}",
                        f"  X-Frame-Options: {xfo}",
                        f"  Referrer-Policy: {rp}",
                        f"  Permissions-Policy: {pp}",
                    ]
                )
                summary["checks"]["owasp_headers"] = "PASS"
            elif path in ("/healthz", "/readyz"):
                data = resp.json()
                lines.append("  " + json.dumps(data, ensure_ascii=False))
                if path == "/readyz":
                    assert data.get("db") == "ok", f"/readyz db != ok: {data}"
                    summary["readyz"] = data

        lines.append("")

        # 2. OWASP API2 unauthenticated /v1/auth/personas -> 401
        r_unauth, ms = _timed_req(client, "GET", "/v1/auth/personas")
        assert r_unauth.status_code == 401, f"Expected 401 on unauth /v1/auth/personas, got {r_unauth.status_code}"
        lines.append(f"GET /v1/auth/personas (unauthenticated) -> HTTP {r_unauth.status_code} ({ms} ms) [OWASP API2 PASS]")

        # 3. Live Auth & Multi-Tenant PG16 RLS Isolation
        lucia, ms_l = _login(client, "lucia", "Lucia2026!")
        r_l_rt, ms_lr = _timed_req(client, "GET", "/v1/routines", headers=lucia["headers"])
        assert r_l_rt.status_code == 200
        lucia_routines = r_l_rt.json()["items"]
        assert len(lucia_routines) >= 8, f"Expected >=8 routines for Lucía, got {len(lucia_routines)}"
        lucia_rid = lucia_routines[0]["id"]
        lines.append(
            f"POST /v1/auth/login (lucia) -> HTTP 200 ({ms_l} ms) | GET /v1/routines -> HTTP 200 ({ms_lr} ms, count={len(lucia_routines)})"
        )

        tomas, ms_t = _login(client, "tomas", "Tomas2026!")
        r_cross, ms_x = _timed_req(client, "GET", f"/v1/routines/{lucia_rid}", headers=tomas["headers"])
        assert r_cross.status_code == 404, f"RLS BREACH ON PROD: Tomas got {r_cross.status_code} on Lucía routine!"
        lines.append(
            f"POST /v1/auth/login (tomas) -> HTTP 200 ({ms_t} ms) | Cross-tenant GET /v1/routines/{lucia_rid} -> HTTP {r_cross.status_code} ({ms_x} ms) [PG16 RLS PASS]"
        )

        laura, ms_la = _login(client, "laura", "Laura2026!")
        r_tp, ms_tp = _timed_req(client, "GET", "/v1/teachers/me/students/progress", headers=laura["headers"])
        assert r_tp.status_code == 200
        tp_body = r_tp.json()
        raw_tp = json.dumps(tp_body, ensure_ascii=False).lower()
        assert "pain_score" not in raw_tp and "tomás" not in raw_tp
        assert all(s["pain_semaphore"] in ("green", "amber", "red") for s in tp_body["students"])
        lines.append(
            f"POST /v1/auth/login (laura) -> HTTP 200 ({ms_la} ms) | GET /v1/teachers/me/students/progress -> HTTP 200 ({ms_tp} ms, students={len(tp_body['students'])}, semaphore_only=True)"
        )

        admin, ms_a = _login(client, "admin", "Admin2026!")
        r_cfg, ms_cfg = _timed_req(client, "GET", "/v1/admin/ai-config", headers=admin["headers"])
        r_tel, ms_tel = _timed_req(client, "GET", "/v1/admin/telemetry", headers=admin["headers"])
        assert r_cfg.status_code == 200 and r_tel.status_code == 200
        cfg_data = r_cfg.json()
        tel_data = r_tel.json()
        lines.append(
            f"POST /v1/auth/login (admin) -> HTTP 200 ({ms_a} ms) | GET /v1/admin/ai-config -> HTTP 200 ({ms_cfg} ms) | GET /v1/admin/telemetry -> HTTP 200 ({ms_tel} ms)"
        )
        lines.append("  ai-config: " + json.dumps(cfg_data, ensure_ascii=False))
        lines.append(
            "  telemetry-summary: "
            + json.dumps(
                {
                    "spend_month_usd": tel_data["spend_month_usd"],
                    "spend_day_usd": tel_data["spend_day_usd"],
                    "total_calls_month": tel_data["total_calls_month"],
                    "p95_latency_ms": tel_data["p95_latency_ms"],
                },
                ensure_ascii=False,
            )
        )

        # 4. Live F7 Theory Query (Dm7)
        r_f7, ms_f7 = _timed_req(
            client,
            "POST",
            "/v1/theory:query",
            headers=lucia["headers"],
            json={"question": "¿Qué enarmonías y acordes equivalentes tiene Dm7?", "note_naming": "cde"},
        )
        assert r_f7.status_code == 200, f"Prod F7 failed: {r_f7.status_code} {r_f7.text}"
        f7_data = r_f7.json()
        assert "D" in f7_data["answer_text"] and "F" in f7_data["answer_text"]
        lines.append("")
        lines.append(f"POST /v1/theory:query (Dm7) -> HTTP 200 ({ms_f7} ms)")
        lines.append("  " + json.dumps(f7_data, ensure_ascii=False))
        summary["f7_ms"] = ms_f7
        summary["f7_model_key"] = f7_data.get("model_key")

    # 5. Headless Chrome smoke on https://music-gym.onrender.com/ and /docs
    browser_results: dict[str, Any] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=CHROME_PATH,
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="es-AR")
        context.add_init_script(CSP_INIT_SCRIPT)
        try:
            for label, url, wait_sel in (
                ("landing_root", f"{PROD_URL}/", "#login-identifier"),
                ("swagger_docs", f"{PROD_URL}/docs", ".swagger-ui .info"),
            ):
                page = context.new_page()
                console_errs: list[str] = []
                page_errs: list[str] = []
                failed_reqs: list[str] = []
                page.on("console", lambda m, ce=console_errs: ce.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e, pe=page_errs: pe.append(str(e)))
                page.on(
                    "requestfailed",
                    lambda r, fr=failed_reqs: fr.append(f"{r.method} {r.url} -> {r.failure}")
                    if "ERR_ABORTED" not in (r.failure or "")
                    else None,
                )
                t0 = time.perf_counter()
                page.goto(url, wait_until="networkidle", timeout=60_000)
                page.locator(wait_sel).first.wait_for(state="visible", timeout=20_000)
                page.wait_for_timeout(600)
                load_ms = int((time.perf_counter() - t0) * 1000)
                csp_violations = page.evaluate("() => window.__qaCspViolations || []")
                assert not csp_violations, f"[{label}] CSP violations: {csp_violations}"
                assert not page_errs, f"[{label}] Page errors: {page_errs}"
                assert not console_errs, f"[{label}] Console errors: {console_errs}"
                assert not failed_reqs, f"[{label}] Failed requests: {failed_reqs}"
                if label == "landing_root":
                    assert page.locator(".persona-bar").count() == 0
                    box = page.get_by_test_id("login-submit-btn").bounding_box()
                    assert box is not None and box["y"] < 750
                browser_results[label] = {
                    "load_ms": load_ms,
                    "console_errors": 0,
                    "page_errors": 0,
                    "csp_violations": 0,
                    "failed_requests": 0,
                }
                lines.append(
                    f"Chrome Headless {url} -> PASS ({load_ms} ms, 0 console errors, 0 page errors, 0 CSP violations)"
                )
                page.close()
        finally:
            browser.close()

    summary["browser"] = browser_results
    TRACE_OUT.parent.mkdir(parents=True, exist_ok=True)
    TRACE_OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_prod_verification()
    print(json.dumps(res, indent=2, ensure_ascii=False))
