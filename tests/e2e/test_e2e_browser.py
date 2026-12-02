"""Headless Chrome (Playwright) Browser E2E Verification & Empirical Screenshot Capture.

Runs against live Stage 0 Docker Compose stack at http://localhost:8080:
- Uses installed /usr/bin/google-chrome (no browser downloads required) at 1440x900 viewport.
- Enforces ZERO console errors, ZERO uncaught page errors, ZERO CSP violations!
- Walks through real UI flows across all personas (Lucía, Admin Gonzalo, Prof. Laura) and
  captures clean full-window 1440x900 PNG screenshots into tests/artifacts/screenshots/
  (and copies key screenshots into the QA brain folder for Swarm UI timeline reporting):
    1. 01-home-login.png       — Main/Home screen («Abrí y tocá» + demo personas)
    2. 02-atril-player.png     — Live Atril Player with Verovio MEI+TAB + tempo ladder
    3. 03-atril-stage-mode.png — Atril Player in Stage Mode (#000000)
    4. 04-editor-ai-diff.png   — Editor + AI-processed Diff / F2 output
    5. 05-admin-ai-config.png  — Admin AI Config Console (Full-Local vs Hybrid + H7 Ollama + telemetry)
    6. 06-teacher-panel.png    — Teacher panel (Ley 25.326 health semaphore only)
    7. 07-swagger-docs.png     — Live OpenAPI Swagger /docs
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Page, sync_playwright

from conftest import BASE_URL, SCREENSHOTS_DIR

CHROME_PATH = "/usr/bin/google-chrome"
BRAIN_DIR = Path("/home/gonzalo/.gemini/antigravity-cli/brain/275496b1-3547-4a07-8941-7f2807f2eb4a")

CSP_INIT_SCRIPT = """
window.__qaCspViolations = [];
document.addEventListener('securitypolicyviolation', (e) => {
  window.__qaCspViolations.push({
    violatedDirective: e.violatedDirective,
    effectiveDirective: e.effectiveDirective,
    blockedURI: e.blockedURI,
    sourceFile: e.sourceFile,
    lineNumber: e.lineNumber,
  });
});
"""


def _save_shot(page: Page, filename: str, *, full_page: bool = False) -> Path:
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = SCREENSHOTS_DIR / filename
    page.screenshot(path=str(out_path), full_page=full_page)
    assert out_path.is_file() and out_path.stat().st_size > 5_000, f"Screenshot {filename} looks empty"
    if BRAIN_DIR.is_dir():
        shutil.copy2(out_path, BRAIN_DIR / filename)
    return out_path


def _attach_error_collectors(page: Page) -> dict[str, list[Any]]:
    errors: dict[str, list[Any]] = {
        "console_errors": [],
        "page_errors": [],
        "failed_requests": [],
    }

    def on_console(msg: Any) -> None:
        if msg.type == "error":
            errors["console_errors"].append(msg.text)

    def on_page_error(exc: Any) -> None:
        errors["page_errors"].append(str(exc))

    def on_request_failed(req: Any) -> None:
        # Ignore intentional aborts (e.g., SSE abort on navigation)
        failure = req.failure or ""
        if "ERR_ABORTED" not in failure:
            errors["failed_requests"].append(f"{req.method} {req.url} -> {failure}")

    page.on("console", on_console)
    page.on("pageerror", on_page_error)
    page.on("requestfailed", on_request_failed)
    return errors


def _assert_zero_browser_errors(page: Page, errors: dict[str, list[Any]], context_label: str) -> None:
    csp = page.evaluate("() => window.__qaCspViolations || []")
    assert not csp, f"[{context_label}] CSP violations detected: {csp}"
    assert not errors["page_errors"], f"[{context_label}] Uncaught page errors: {errors['page_errors']}"
    assert not errors["console_errors"], f"[{context_label}] Console errors: {errors['console_errors']}"
    assert not errors["failed_requests"], f"[{context_label}] Failed network requests: {errors['failed_requests']}"


def test_e2e_full_ui_flows_zero_errors_and_capture_evidence() -> None:
    """Walk through all 7 Entrega 2 UI views with zero console/page/CSP errors and capture screenshots."""
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=CHROME_PATH,
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--autoplay-policy=no-user-gesture-required"],
        )
        context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="es-AR")
        context.add_init_script(CSP_INIT_SCRIPT)
        page = context.new_page()
        errors = _attach_error_collectors(page)

        try:
            # ------------------------------------------------------------------
            # 1. Home («Abrí y tocá» + Demo Personas) -> 01-home-login.png
            # ------------------------------------------------------------------
            page.goto(BASE_URL, wait_until="networkidle", timeout=30_000)
            page.get_by_test_id("cta-start-session").wait_for(state="visible", timeout=15_000)
            # Wait until live backend personas & routines are hydrated
            page.locator(".persona-chip").first.wait_for(state="visible", timeout=15_000)
            page.wait_for_timeout(800)

            body_text = page.locator("body").inner_text()
            assert "Abrí y tocá" in body_text, "Missing «Abrí y tocá» hero copy"
            assert "Lucía Fernández" in body_text, "Missing Lucía demo persona"
            assert "Tomás Ríos" in body_text, "Missing Tomás demo persona"
            assert "[sin red OK]" in body_text, "Missing live backend connected pill"
            assert "NPS" not in body_text, "UX i18n rule: raw 'NPS' must never appear in es-AR UI (use notas/s)"

            _assert_zero_browser_errors(page, errors, "01-home-login")
            _save_shot(page, "01-home-login.png")

            # ------------------------------------------------------------------
            # 2. Atril Player (Verovio 6.4.1 MEI+TAB + Tempo Ladder) -> 02-atril-player.png
            # ------------------------------------------------------------------
            page.get_by_test_id("cta-start-session").click()
            # Wait for Verovio Web Worker SVG rendering (not fallback)
            page.locator("svg").first.wait_for(state="visible", timeout=20_000)
            page.wait_for_function(
                """() => {
                    const svgs = Array.from(document.querySelectorAll('main svg'));
                    return svgs.some(s => s.querySelector('.note') || s.innerHTML.includes('m1n1'));
                }""",
                timeout=20_000,
            )
            page.wait_for_timeout(800)

            atril_text = page.locator("main").inner_text()
            assert "BPM" in atril_text, "Missing BPM tempo display in Atril Player"
            assert "Siento molestia" in atril_text or "molestia" in atril_text.lower(), "Missing pain valve in Atril"

            _assert_zero_browser_errors(page, errors, "02-atril-player")
            _save_shot(page, "02-atril-player.png")

            # ------------------------------------------------------------------
            # 3. Atril Player Stage Mode (#000000) -> 03-atril-stage-mode.png
            # ------------------------------------------------------------------
            stage_btn = page.locator("button", has_text="Escenario").first
            stage_btn.click()
            page.wait_for_timeout(400)

            bg_color = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
            assert bg_color == "rgb(0, 0, 0)", f"Stage Mode must render pure #000000 background, got {bg_color}"
            _assert_zero_browser_errors(page, errors, "03-atril-stage-mode")
            _save_shot(page, "03-atril-stage-mode.png")

            # Turn Stage Mode back off to Day theme for remaining screenshots
            page.locator("button", has_text="Día").first.click()
            page.wait_for_timeout(300)

            # ------------------------------------------------------------------
            # 4. Editor + Live AI Diff (F2 via Fetch-SSE) -> 04-editor-ai-diff.png
            # ------------------------------------------------------------------
            page.locator("nav button.nav-tab", has_text="Editor e IA").click()
            page.locator("#ai-prompt-input").wait_for(state="visible", timeout=10_000)

            page.locator("#ai-prompt-input").fill(
                "Hacela de 30 min y priorizá legato limpio sin tocar el calentamiento"
            )
            page.get_by_test_id("ai-submit-btn").click()

            # Wait for worker + fetch-SSE to produce colorblind-safe diff panel
            page.get_by_test_id("ai-diff-panel").wait_for(state="visible", timeout=90_000)
            page.wait_for_timeout(600)

            diff_text = page.get_by_test_id("ai-diff-panel").inner_text()
            assert "Aplicar selección" in diff_text, "Missing [Aplicar selección] human-in-the-loop button"
            _assert_zero_browser_errors(page, errors, "04-editor-ai-diff")
            _save_shot(page, "04-editor-ai-diff.png")

            # Also check Progress & F7 Theory Helper live query (bonus screenshot + verification)
            page.locator("nav button.nav-tab", has_text="Progreso y F7").click()
            page.wait_for_timeout(500)
            f7_btn = page.locator("main button[type='submit']").first
            if f7_btn.is_visible():
                f7_btn.click()
                page.wait_for_function(
                    """() => document.querySelector('main')?.innerText.includes('F6/D') ||
                             document.querySelector('main')?.innerText.includes('Fa6/Re') ||
                             document.querySelector('main')?.innerText.includes('Dm7')""",
                    timeout=30_000,
                )
                page.wait_for_timeout(500)
                _assert_zero_browser_errors(page, errors, "progress-f7-theory")
                _save_shot(page, "08-progress-f7-theory.png")

            # ------------------------------------------------------------------
            # 5. Admin AI Config Console (ADR-16 + H7 Ollama + Telemetry) -> 05-admin-ai-config.png
            # ------------------------------------------------------------------
            page.locator(".persona-chip", has_text="Admin Gonzalo").click()
            page.locator("nav button.nav-tab", has_text="Consola IA").wait_for(state="visible", timeout=10_000)
            page.locator("nav button.nav-tab", has_text="Consola IA").click()
            page.get_by_test_id("admin-console").wait_for(state="visible", timeout=15_000)
            page.wait_for_timeout(1200)

            admin_text = page.get_by_test_id("admin-console").inner_text()
            assert "Full Local" in admin_text, "Missing ADR-16 Full Local toggle"
            assert "Híbrido" in admin_text, "Missing ADR-16 Hybrid Gemini toggle"
            assert "qwen2.5:1.5b" in admin_text, "Missing H7 Ollama curated default model qwen2.5:1.5b"
            assert "llama3.2:1b" in admin_text, "Missing H7 Ollama curated catalog model llama3.2:1b"

            _assert_zero_browser_errors(page, errors, "05-admin-ai-config")
            _save_shot(page, "05-admin-ai-config.png", full_page=True)

            # ------------------------------------------------------------------
            # 6. Teacher Panel (Prof. Laura Méndez — Ley 25.326 Semaphore ONLY) -> 06-teacher-panel.png
            # ------------------------------------------------------------------
            page.locator(".persona-chip", has_text="Prof. Laura Méndez").click()
            page.locator("nav button.nav-tab", has_text="Docente").wait_for(state="visible", timeout=10_000)
            page.locator("nav button.nav-tab", has_text="Docente").click()
            page.wait_for_timeout(1000)

            teacher_text = page.locator("main").inner_text()
            assert "Panel Docente" in teacher_text, "Missing Panel Docente header"
            assert "Ley 25.326" in teacher_text, "Missing Ley 25.326 privacy guarantee callout"
            assert "Lucía Fernández" in teacher_text, "Missing Tenant A student Lucía in teacher panel"
            assert "Tomás Ríos" not in teacher_text, "RLS BREACH IN UI: Tenant B Tomás shown in Laura's panel!"
            assert "pain_score" not in teacher_text.lower(), "Raw pain_score visible in teacher UI"

            _assert_zero_browser_errors(page, errors, "06-teacher-panel")
            _save_shot(page, "06-teacher-panel.png")

            # ------------------------------------------------------------------
            # 7. Live OpenAPI Swagger /docs -> 07-swagger-docs.png
            # ------------------------------------------------------------------
            docs_page = context.new_page()
            docs_errors = _attach_error_collectors(docs_page)
            try:
                docs_page.goto(f"{BASE_URL}/docs", wait_until="networkidle", timeout=30_000)
                docs_page.locator(".swagger-ui .opblock-tag, .swagger-ui .info").first.wait_for(
                    state="visible", timeout=15_000
                )
                docs_page.wait_for_timeout(800)
                docs_text = docs_page.locator("body").inner_text()
                assert "Music Gym API" in docs_text, f"Swagger UI did not render Music Gym API title: {docs_text[:200]}"
                _assert_zero_browser_errors(docs_page, docs_errors, "07-swagger-docs")
                _save_shot(docs_page, "07-swagger-docs.png")
            finally:
                docs_page.close()
        finally:
            browser.close()
