"""Headless Chrome (Playwright) Browser E2E Verification & Empirical Screenshot Capture (HITL Gate #3).

Runs against live Stage 0 Docker Compose stack at http://localhost:8080:
- Uses installed /usr/bin/google-chrome at 1440x900 viewport.
- Enforces ZERO console errors, ZERO uncaught page errors, ZERO CSP violations!
- Verifies H8 (real Login/Logout, zero auto-login, zero `.persona-bar` demo switcher),
  H9 (zero banned internal meta-jargon across musician & teacher UI), and
  H10 (live «Agregar round», inline «Editar», and «Eliminar» round CRUD in Editor).
- Captures fresh 1440x900 PNG screenshots into tests/artifacts/screenshots/
  (and copies key screenshots into the QA brain folder for Swarm UI timeline reporting):
    1. 01-login.png            — Real Login screen (zero auto-login, zero demo switcher)
    2. 02-home.png             — Main/Home screen («Abrí y tocá», clean musician copy)
    3. 03-atril-player.png     — Live Atril Player with Verovio 6.4.1 MEI+TAB + tempo ladder
    4. 04-atril-stage-mode.png — Atril Player in Stage Mode (#000000)
    5. 05-editor-rounds.png    — Editor with H10 Round CRUD (+ Agregar / Editar / Eliminar)
    6. 06-progress-theory.png  — Progress notas/s + Music Theory Dm7 + SVG Fretboard
    7. 07-teacher-panel.png    — Teacher panel (health semaphore only, zero raw pain)
    8. 08-admin-ai-config.png  — Admin AI Console (Local Ollama vs Hybrid + Model Manager + Telemetry)
    9. 09-swagger-docs.png     — Live OpenAPI Swagger /docs
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright

from conftest import BASE_URL, SCREENSHOTS_DIR

CHROME_PATH = "/usr/bin/google-chrome"
BRAIN_DIR = Path("/home/gonzalo/.gemini/antigravity-cli/brain/275496b1-3547-4a07-8941-7f2807f2eb4a")

BANNED_END_USER_JARGON = [
    re.compile(r"determin[ií]stic", re.IGNORECASE),
    re.compile(r"demo\s+multi-tenant", re.IGNORECASE),
    re.compile(r"\bI1[–-]I15\b"),
    re.compile(r"\bADR-16\b", re.IGNORECASE),
    re.compile(r"plantilla\s+L2", re.IGNORECASE),
    re.compile(r"postgresql\s+rls", re.IGNORECASE),
    re.compile(r"human-in-the-loop", re.IGNORECASE),
    re.compile(r"propuesto\s+por\s+ia", re.IGNORECASE),
]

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


def _assert_no_banned_jargon(text: str, screen_label: str) -> None:
    for pat in BANNED_END_USER_JARGON:
        m = pat.search(text)
        assert not m, f"H9 JARGON VIOLATION on [{screen_label}]: matched '{m.group(0)}'"


def _ui_login(page: Page, identifier: str, password: str) -> None:
    page.locator("#login-identifier").wait_for(state="visible", timeout=15_000)
    page.locator("#login-identifier").fill(identifier)
    page.locator("#login-password").fill(password)
    page.get_by_test_id("login-submit-btn").click()
    page.get_by_test_id("logout-btn").wait_for(state="visible", timeout=15_000)


def test_e2e_full_ui_flows_h8_h9_h10_and_capture_evidence() -> None:
    """Walk through all 9 HITL Gate #3 UI views with zero console/page/CSP errors and capture screenshots."""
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
            # 1. Unauthenticated Visit -> Executive Landing Page + Above-the-Fold Login (01-login.png + 00-landing-full.png)
            # ------------------------------------------------------------------
            page.goto(BASE_URL, wait_until="networkidle", timeout=30_000)
            page.locator("#login-identifier").wait_for(state="visible", timeout=15_000)
            page.wait_for_timeout(500)

            assert page.locator(".persona-bar").count() == 0, "H8 violation: .persona-bar must be deleted!"
            assert page.locator(".persona-chip").count() == 0, "H8 violation: demo persona chips must be deleted!"
            login_text = page.locator("body").inner_text()
            assert "Iniciar sesión" in login_text and "Crear cuenta" in login_text
            assert "Entrenamiento musical técnico con precisión de estudio" in login_text
            assert "Cómo funciona" in login_text
            assert "Para músicos" in login_text and "Para docentes" in login_text
            login_btn_box = page.get_by_test_id("login-submit-btn").bounding_box()
            assert login_btn_box is not None and login_btn_box["y"] < 750, (
                f"H13 above-the-fold check failed: login-submit-btn at {login_btn_box}"
            )
            _assert_no_banned_jargon(login_text, "01-login")
            _assert_zero_browser_errors(page, errors, "01-login")
            _save_shot(page, "01-login.png")
            _save_shot(page, "00-landing-full.png", full_page=True)

            # ------------------------------------------------------------------
            # 2. Login as Lucía (username + password) -> Home (02-home.png)
            # ------------------------------------------------------------------
            _ui_login(page, "lucia", "Lucia2026!")
            page.get_by_test_id("cta-start-session").wait_for(state="visible", timeout=15_000)
            page.wait_for_timeout(800)

            home_text = page.locator("body").inner_text()
            assert "Elegí tu práctica y tocá" in home_text
            assert "Ir al Atril" in home_text
            assert "Tus prácticas" in home_text
            assert "Tocar en Atril" in home_text
            assert "Lucía Fernández" in home_text
            assert "Cerrar sesión" in home_text
            assert "NPS" not in home_text, "Raw 'NPS' must never appear in es-AR UI"
            assert page.locator(".persona-bar").count() == 0
            # Verify H11: routine grid cards are visible above the fold (y < 900) with 1-click Tocar en Atril
            first_card_box = page.locator("button", has_text="Tocar en Atril").first.bounding_box()
            assert first_card_box is not None and first_card_box["y"] < 750, (
                f"H11 above-the-fold check failed: first 'Tocar en Atril' button at y={first_card_box}"
            )
            _assert_no_banned_jargon(home_text, "02-home")
            _assert_zero_browser_errors(page, errors, "02-home")
            _save_shot(page, "02-home.png")

            # ------------------------------------------------------------------
            # 3. Atril Player (H14 Verovio SMuFL <use> Glyphs + H15 Zero-Scroll Layout) -> 03-atril-player.png
            # ------------------------------------------------------------------
            page.locator("button", has_text="Tocar en Atril").first.click()
            page.get_by_test_id("atril-player").wait_for(state="visible", timeout=15_000)
            page.locator("svg").first.wait_for(state="visible", timeout=20_000)
            page.wait_for_function(
                """() => {
                    const uses = document.querySelectorAll('main svg use[href^="#"], main svg use[xlink\\\\:href^="#"]');
                    return uses.length >= 10;
                }""",
                timeout=20_000,
            )
            page.wait_for_timeout(700)

            # H14: Verify Verovio SMuFL <use> glyphs preserved & zero unsafe external/js URIs
            glyph_audit = page.evaluate(
                """() => {
                    const uses = Array.from(document.querySelectorAll('main svg use'));
                    let safeCount = 0;
                    let unsafeRefs = [];
                    for (const u of uses) {
                        const h = u.getAttribute('href') || u.getAttribute('xlink:href') || '';
                        if (/^#[A-Za-z0-9_.:-]+$/.test(h)) safeCount++;
                        else unsafeRefs.push(h);
                    }
                    return { safeCount, unsafeRefs };
                }"""
            )
            assert glyph_audit["safeCount"] >= 10, f"H14 failed: expected >=10 SMuFL <use> glyphs, got {glyph_audit}"
            assert not glyph_audit["unsafeRefs"], f"XSS safety failed: unsafe <use> hrefs: {glyph_audit['unsafeRefs']}"

            # H15: Zero-scroll viewport-locked Atril (NavShell hidden, bottom transport dock visible above y<=900)
            assert page.locator("header nav.nav-tabs").count() == 0, "H15: global NavShell should be hidden in Atril"
            scroll_h = page.evaluate("() => document.documentElement.scrollHeight")
            assert scroll_h <= 910, f"H15 zero-scroll check failed: scrollHeight={scroll_h} > 900"
            start_dock_box = page.locator("button", has_text="Iniciar").first.bounding_box()
            assert start_dock_box is not None and (start_dock_box["y"] + start_dock_box["height"]) <= 905, (
                f"H15: bottom transport dock 'Iniciar' button below fold: {start_dock_box}"
            )

            assert page.get_by_test_id("atril-routine-switcher").is_visible(), "H11: Atril routine switcher missing"
            atril_text = page.locator("main").inner_text()
            assert "BPM" in atril_text and "Compás" in atril_text, "H14: BPM and Compás header must be visible"

            # H16: Beat-pulse strip directly above score & vertical playhead overlapping active notehead
            beat_pulse = page.get_by_test_id("score-beat-pulse")
            assert beat_pulse.is_visible(), "H16: score-beat-pulse strip missing above score"
            h16_geom = page.evaluate(
                """() => {
                    const beatEl = document.querySelector('[data-testid="score-beat-pulse"]');
                    const svgEl = document.querySelector('.score-svg-host svg');
                    const playhead = document.querySelector('.score-playhead-line');
                    const activeNote = document.querySelector('.score-svg-host .mgym-active-note');
                    if (!beatEl || !svgEl || !playhead || !activeNote) {
                        return { ok: false, missing: { beatEl: !beatEl, svgEl: !svgEl, playhead: !playhead, activeNote: !activeNote } };
                    }
                    const br = beatEl.getBoundingClientRect();
                    const sr = svgEl.getBoundingClientRect();
                    const pr = playhead.getBoundingClientRect();
                    const nr = activeNote.getBoundingClientRect();
                    const playheadCenterX = pr.left + pr.width / 2;
                    const noteCenterX = nr.left + nr.width / 2;
                    return {
                        ok: true,
                        beatAboveSvg: br.bottom <= sr.top + 30,
                        dx: Math.abs(playheadCenterX - noteCenterX),
                        playheadCenterX,
                        noteCenterX,
                        svgWidth: sr.width,
                    };
                }"""
            )
            assert h16_geom.get("ok") is True, f"H16 geometry elements missing: {h16_geom}"
            assert h16_geom["beatAboveSvg"] is True, f"H16: beat-pulse strip is not above score: {h16_geom}"
            assert h16_geom["dx"] <= 20, f"H16: playhead does not overlap active notehead (dx={h16_geom['dx']}px): {h16_geom}"

            # H17: Interactive Score/TAB Zoom (75% -> 55% visibly shrinks SVG, reset returns to 75%)
            zoom_val = page.get_by_test_id("score-zoom-value")
            assert zoom_val.is_visible() and zoom_val.inner_text().strip() == "75%", (
                f"H17: expected default 75% zoom, got {zoom_val.inner_text()}"
            )
            w75 = h16_geom["svgWidth"]
            page.get_by_test_id("score-zoom-out").click()
            page.get_by_test_id("score-zoom-out").click()
            page.wait_for_timeout(250)
            assert zoom_val.inner_text().strip() == "55%", f"H17: expected 55% after 2 zoom-outs, got {zoom_val.inner_text()}"
            w55 = page.evaluate("() => document.querySelector('.score-svg-host svg')?.getBoundingClientRect().width || 0")
            assert 0 < w55 < w75 * 0.85, f"H17: zoom out 75%->55% did not shrink SVG (w75={w75}, w55={w55})"
            # Reset cleanly to 75%
            zoom_val.click()
            page.wait_for_timeout(250)
            assert zoom_val.inner_text().strip() == "75%"

            # Verify live playback keeps playhead overlapping active notehead & 0 errors
            page.locator("button", has_text="Iniciar").first.click()
            page.wait_for_timeout(900)
            playing_dx = page.evaluate(
                """() => {
                    const pr = document.querySelector('.score-playhead-line')?.getBoundingClientRect();
                    const nr = document.querySelector('.score-svg-host .mgym-active-note')?.getBoundingClientRect();
                    if (!pr || !nr) return 9999;
                    return Math.abs((pr.left + pr.width / 2) - (nr.left + nr.width / 2));
                }"""
            )
            assert playing_dx <= 24, f"H16 playback playhead misaligned (dx={playing_dx}px)"
            page.locator("button", has_text="Pausar").first.click()
            page.wait_for_timeout(300)

            _assert_no_banned_jargon(atril_text, "03-atril-player")
            _assert_zero_browser_errors(page, errors, "03-atril-player")
            _save_shot(page, "03-atril-player.png")

            # ------------------------------------------------------------------
            # 4. Atril Player Stage Mode (#000000) -> 04-atril-stage-mode.png
            # ------------------------------------------------------------------
            page.locator("button", has_text="Escenario").first.click()
            page.wait_for_timeout(400)
            bg_color = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
            assert bg_color == "rgb(0, 0, 0)", f"Stage Mode must be #000000, got {bg_color}"
            _assert_zero_browser_errors(page, errors, "04-atril-stage-mode")
            _save_shot(page, "04-atril-stage-mode.png")

            page.locator("button", has_text="Día").first.click()
            page.wait_for_timeout(300)
            # Exit self-contained Atril back to Home so top navigation tabs are visible
            page.locator("button", has_text="Salir").first.click()
            page.locator("nav button.nav-tab", has_text="Editor").wait_for(state="visible", timeout=10_000)

            # ------------------------------------------------------------------
            # 5. Editor + H10 Full Round CRUD (Add -> Edit -> Screenshot -> Remove) -> 05-editor-rounds.png
            # ------------------------------------------------------------------
            page.locator("nav button.nav-tab", has_text="Editor").click()
            page.get_by_test_id("add-round-toggle-btn").wait_for(state="visible", timeout=15_000)
            page.wait_for_timeout(500)

            # Fork a clean personal copy so seeded preset stays untouched
            page.locator("button", has_text="Guardar como mía").click()
            page.wait_for_timeout(1200)

            # H10 Add Round
            page.get_by_test_id("add-round-toggle-btn").click()
            page.get_by_test_id("add-round-form").wait_for(state="visible", timeout=10_000)
            page.locator("#add-phase").select_option("core")
            page.locator("#add-dur").fill("3")
            page.locator("#add-label").fill("QA Legato E2E")
            page.get_by_test_id("add-round-submit-btn").click()
            page.locator("main", has_text="QA Legato E2E").wait_for(state="visible", timeout=15_000)
            page.wait_for_timeout(500)

            # Find slot number of "QA Legato E2E" and inline-Edit it
            added_slot = page.evaluate(
                """() => {
                    const strongs = Array.from(document.querySelectorAll('main strong'));
                    const match = strongs.find(el => el.textContent && el.textContent.includes('QA Legato E2E'));
                    if (!match) return null;
                    const m = match.textContent.match(/R(\\d+)/);
                    return m ? Number(m[1]) : null;
                }"""
            )
            assert added_slot is not None, "Could not locate added round slot for QA Legato E2E"

            page.get_by_test_id(f"edit-round-{added_slot}").click()
            page.get_by_test_id(f"edit-round-form-{added_slot}").wait_for(state="visible", timeout=10_000)
            page.locator(f"#edit-label-{added_slot}").fill("QA Legato Editado")
            page.get_by_test_id(f"edit-round-form-{added_slot}").locator("button[type='submit']").click()
            page.locator("main", has_text="QA Legato Editado").wait_for(state="visible", timeout=15_000)
            page.wait_for_timeout(500)

            editor_text = page.locator("body").inner_text()
            assert "QA Legato Editado" in editor_text
            _assert_no_banned_jargon(editor_text, "05-editor-rounds")
            _assert_zero_browser_errors(page, errors, "05-editor-rounds")
            _save_shot(page, "05-editor-rounds.png")

            # H10 Remove Round
            page.get_by_test_id(f"remove-round-{added_slot}").click()
            page.wait_for_function(
                "() => !document.querySelector('main')?.innerText.includes('QA Legato Editado')",
                timeout=15_000,
            )
            _assert_zero_browser_errors(page, errors, "05-editor-rounds-after-remove")

            # ------------------------------------------------------------------
            # 6. Progress & Music Theory (Dm7 + Fretboard) -> 06-progress-theory.png
            # ------------------------------------------------------------------
            page.locator("nav button.nav-tab", has_text="Progreso y Teoría").click()
            page.wait_for_timeout(600)
            page.locator("main button[type='submit']").first.click()
            page.wait_for_function(
                """() => document.querySelector('main')?.innerText.includes('F6/D') ||
                         document.querySelector('main')?.innerText.includes('Fa6/Re') ||
                         document.querySelector('main')?.innerText.includes('Dm7')""",
                timeout=30_000,
            )
            page.wait_for_timeout(500)
            prog_text = page.locator("body").inner_text()
            _assert_no_banned_jargon(prog_text, "06-progress-theory")
            _assert_zero_browser_errors(page, errors, "06-progress-theory")
            _save_shot(page, "06-progress-theory.png")

            # ------------------------------------------------------------------
            # 7. Logout -> Login as Prof. Laura -> Teacher Panel (07-teacher-panel.png)
            # ------------------------------------------------------------------
            page.get_by_test_id("logout-btn").click()
            _ui_login(page, "laura", "Laura2026!")
            page.locator("main", has_text="Panel Docente").wait_for(state="visible", timeout=15_000)
            page.wait_for_timeout(800)

            teacher_text = page.locator("body").inner_text()
            assert "Panel Docente" in teacher_text
            assert "Lucía Fernández" in teacher_text
            assert "Tomás Ríos" not in teacher_text, "RLS BREACH IN UI: Tomás shown in Laura's panel!"
            assert "pain_score" not in teacher_text.lower()
            _assert_no_banned_jargon(teacher_text, "07-teacher-panel")
            _assert_zero_browser_errors(page, errors, "07-teacher-panel")
            _save_shot(page, "07-teacher-panel.png")

            # ------------------------------------------------------------------
            # 8. Logout -> Login as Admin Gonzalo -> Admin AI Console (08-admin-ai-config.png)
            # ------------------------------------------------------------------
            page.get_by_test_id("logout-btn").click()
            _ui_login(page, "admin", "Admin2026!")
            page.get_by_test_id("admin-console").wait_for(state="visible", timeout=15_000)
            page.wait_for_timeout(1200)

            admin_text = page.get_by_test_id("admin-console").inner_text()
            assert "Configuración de IA" in admin_text
            assert "Modo Local (Ollama" in admin_text
            assert "Modo Híbrido" in admin_text
            assert "qwen2.5:1.5b" in admin_text
            assert "llama3.2:1b" in admin_text
            assert page.get_by_test_id("gemini-key-vault").is_visible(), "H12: gemini-key-vault card missing"
            assert "Clave de API de Google Gemini" in admin_text
            _assert_zero_browser_errors(page, errors, "08-admin-ai-config")
            _save_shot(page, "08-admin-ai-config.png", full_page=True)

            # ------------------------------------------------------------------
            # 9. Live OpenAPI Swagger /docs -> 09-swagger-docs.png
            # ------------------------------------------------------------------
            docs_page = context.new_page()
            docs_errors = _attach_error_collectors(docs_page)
            try:
                docs_page.goto(f"{BASE_URL}/docs", wait_until="networkidle", timeout=30_000)
                docs_page.locator(".swagger-ui .opblock-tag, .swagger-ui .info").first.wait_for(
                    state="visible", timeout=15_000
                )
                docs_page.wait_for_timeout(700)
                docs_text = docs_page.locator("body").inner_text()
                assert "Music Gym API" in docs_text
                _assert_zero_browser_errors(docs_page, docs_errors, "09-swagger-docs")
                _save_shot(docs_page, "09-swagger-docs.png")
            finally:
                docs_page.close()
        finally:
            browser.close()
