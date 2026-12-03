import fs from 'node:fs';
import path from 'node:path';
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it, vi } from 'vitest';
import { apiClient, parseSseChunkBuffer, setAccessToken } from '../api/client';
import {
  DEFAULT_OFFLINE_PROFILE,
  DEFAULT_OFFLINE_USER,
  GOLDEN_OFFLINE_MEI,
  GOLDEN_OFFLINE_ROUTINE,
  OFFLINE_PROGRESS_SUMMARY,
} from '../api/demoFallback';
import { offlineDb } from '../offline/db';
import { App } from '../App';

describe('H8 Auth Flow, H10 Round CRUD Payloads, H9 Commercial Copy & Offline Stores', () => {
  it('renders LoginView when unauthenticated and NEVER auto-logs in or calls /v1/auth/personas', async () => {
    (globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    setAccessToken(null);

    const calledUrls: string[] = [];
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      calledUrls.push(url);
      if (url === '/readyz') {
        return new Response(
          JSON.stringify({
            status: 'ready',
            db: 'ok',
            engine_version: '1.0.0',
            ai_execution_mode: 'hybrid_gemini',
            ollama_reachable: true,
            effective_level: 'L1',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }
      return new Response(JSON.stringify({}), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    const host = document.createElement('div');
    document.body.appendChild(host);
    const root = createRoot(host);

    await act(async () => {
      root.render(React.createElement(App));
      await new Promise((r) => setTimeout(r, 60));
    });

    expect(calledUrls.filter((u) => u === '/readyz')).toHaveLength(1);
    expect(calledUrls).not.toContain('/v1/auth/personas');
    expect(calledUrls).not.toContain('/v1/auth/login');
    expect(host.querySelector('[data-testid="landing-page"]')).not.toBeNull();
    expect(host.querySelector('#login-identifier')).not.toBeNull();
    expect(host.querySelector('[data-testid="login-submit-btn"]')).not.toBeNull();
    expect(host.textContent).toContain('Entrenamiento musical técnico con precisión de estudio');
    expect(host.textContent).toContain('Cómo funciona');
    expect(host.textContent).toContain('Para músicos');
    expect(host.textContent).toContain('Para docentes');
    expect(host.textContent).toContain('Iniciar sesión');
    expect(host.textContent).toContain('Crear cuenta');
    expect(host.textContent).not.toContain('Demo multi-tenant');

    await act(async () => {
      root.unmount();
    });
    host.remove();
    fetchSpy.mockRestore();
  });

  it('sends identifier + password on login and supports register payload', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      const body = init?.body ? JSON.parse(String(init.body)) : {};
      if (url === '/v1/auth/login') {
        expect(body).toEqual({ identifier: 'lucia', password: 'SecretPassword1!' });
        return new Response(
          JSON.stringify({
            access_token: 'eyJ.login.jwt',
            token_type: 'Bearer',
            expires_in: 3600,
            user: DEFAULT_OFFLINE_USER,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }
      if (url === '/v1/auth/register') {
        expect(body.email).toBe('nuevo@musicgym.app');
        expect(body.password).toBe('NuevaClave2026!');
        return new Response(
          JSON.stringify({
            access_token: 'eyJ.reg.jwt',
            token_type: 'Bearer',
            expires_in: 3600,
            user: { ...DEFAULT_OFFLINE_USER, email: 'nuevo@musicgym.app', role: 'owner' },
          }),
          { status: 201, headers: { 'Content-Type': 'application/json' } }
        );
      }
      return new Response(JSON.stringify(DEFAULT_OFFLINE_PROFILE), { status: 200 });
    });

    const loginRes = await apiClient.login('lucia', 'SecretPassword1!');
    expect(loginRes.access_token).toBe('eyJ.login.jwt');

    const regRes = await apiClient.register({
      display_name: 'Nuevo Músico',
      email: 'nuevo@musicgym.app',
      password: 'NuevaClave2026!',
      instrument: 'guitar_6',
      level: 'intermediate',
    });
    expect(regRes.user.role).toBe('owner');

    fetchSpy.mockRestore();
  });

  it('sends H10 add_round, edit_round, and remove_round remix operations cleanly', async () => {
    setAccessToken('eyJ.editor.jwt');
    const seenOps: Array<Record<string, unknown>> = [];
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (_input, init) => {
      seenOps.push(JSON.parse(String(init?.body ?? '{}')));
      return new Response(
        JSON.stringify({ valid: true, violations: [], coverage_debt: [], routine: {} }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    });

    await apiClient.remixRoutine(
      'routine-1',
      {
        operation: 'add_round',
        phase: 'core',
        exercise_id: 'ex-1',
        duration_s: 180,
        key: 'A',
        tempo_profile: 'standard',
        label: 'Legato extra',
        commit: true,
      },
      '"v1"'
    );
    await apiClient.remixRoutine(
      'routine-1',
      {
        operation: 'edit_round',
        slot: 2,
        label: 'Legato editado',
        duration_s: 240,
        commit: true,
      },
      '"v2"'
    );
    await apiClient.remixRoutine(
      'routine-1',
      { operation: 'remove_round', slot: 2, commit: true },
      '"v3"'
    );

    expect(seenOps.map((o) => o.operation)).toEqual(['add_round', 'edit_round', 'remove_round']);
    expect(seenOps[0].duration_s).toBe(180);
    expect(seenOps[1].label).toBe('Legato editado');
    expect(seenOps[2].slot).toBe(2);

    fetchSpy.mockRestore();
    setAccessToken(null);
  });

  it('H11: 1-click «Tocar en Atril» on a Home routine card selects it and opens Atril with in-place switcher', async () => {
    (globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    setAccessToken('eyJ.h11.jwt');

    const secondRoutine = {
      ...GOLDEN_OFFLINE_ROUTINE,
      id: '00000000-0000-4000-8000-000000000099',
      title: 'Legato Lab 30',
      manifest: { ...GOLDEN_OFFLINE_ROUTINE.manifest, routine_title: 'Legato Lab 30', total_duration_s: 1800 },
    };

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url === '/readyz') {
        return new Response(
          JSON.stringify({
            status: 'ready',
            db: 'ok',
            engine_version: '1.0.0',
            ai_execution_mode: 'hybrid_gemini',
            ollama_reachable: true,
            effective_level: 'L1',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }
      if (url === '/v1/auth/me') {
        return new Response(JSON.stringify(DEFAULT_OFFLINE_USER), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url === '/v1/profile/technical') {
        return new Response(JSON.stringify(DEFAULT_OFFLINE_PROFILE), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url === '/v1/routines') {
        return new Response(
          JSON.stringify({
            items: [
              {
                id: GOLDEN_OFFLINE_ROUTINE.id,
                slug: 'express-15',
                title: 'Express 15',
                version: 1,
                total_seconds: 900,
                key: 'A',
                instrument: 'guitar_6',
                source: 'template',
                degraded: false,
                is_catalog_preset: true,
                updated_at: '2026-12-02T00:00:00Z',
              },
              {
                id: secondRoutine.id,
                slug: 'legato-lab-30',
                title: 'Legato Lab 30',
                version: 1,
                total_seconds: 1800,
                key: 'A',
                instrument: 'guitar_6',
                source: 'template',
                degraded: false,
                is_catalog_preset: true,
                updated_at: '2026-12-02T00:00:00Z',
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }
      if (url === `/v1/routines/${secondRoutine.id}`) {
        return new Response(JSON.stringify(secondRoutine), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url === `/v1/routines/${GOLDEN_OFFLINE_ROUTINE.id}`) {
        return new Response(JSON.stringify(GOLDEN_OFFLINE_ROUTINE), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url === '/v1/progress/summary') {
        return new Response(JSON.stringify(OFFLINE_PROGRESS_SUMMARY), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.endsWith('/score')) {
        return new Response(GOLDEN_OFFLINE_MEI, {
          status: 200,
          headers: { 'Content-Type': 'application/mei+xml' },
        });
      }
      return new Response(JSON.stringify({ items: [] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    const host = document.createElement('div');
    document.body.appendChild(host);
    const root = createRoot(host);

    await act(async () => {
      root.render(React.createElement(App));
      await new Promise((r) => setTimeout(r, 80));
    });

    const playBtn = host.querySelector<HTMLButtonElement>('[data-testid="play-routine-legato-lab-30"]');
    expect(playBtn).not.toBeNull();

    await act(async () => {
      playBtn!.click();
      await new Promise((r) => setTimeout(r, 60));
    });

    expect(host.querySelector('[data-testid="atril-player"]')).not.toBeNull();
    const switcher = host.querySelector<HTMLSelectElement>('[data-testid="atril-routine-switcher"]');
    expect(switcher).not.toBeNull();
    expect(switcher!.value).toBe(secondRoutine.id);

    await act(async () => {
      root.unmount();
    });
    host.remove();
    fetchSpy.mockRestore();
    setAccessToken(null);
  });

  it('H9 regression: musician & teacher views contain ZERO banned internal meta-jargon', () => {
    const bannedPattern =
      /determin[ií]stic[oa]s?|ADR-16|I1[–-]I15|Demo multi-tenant|Plantilla L2|Human-in-the-Loop|Propuesto por IA|PostgreSQL RLS|Ley 25\.326/i;
    const filesToCheck = [
      '../components/NavShell.tsx',
      '../components/StatusBadges.tsx',
      '../i18n/esAR.ts',
      '../features/auth/LoginView.tsx',
      '../features/home/HomeView.tsx',
      '../features/onboarding/OnboardingRampView.tsx',
      '../features/player/AtrilPlayerView.tsx',
      '../features/postsession/PostSessionView.tsx',
      '../features/editor/EditorRemixView.tsx',
      '../features/progress/ProgressTheoryView.tsx',
      '../features/teacher/TeacherPanelView.tsx',
    ];

    for (const rel of filesToCheck) {
      const fullPath = path.resolve(__dirname, rel);
      const src = fs.readFileSync(fullPath, 'utf-8');
      // Strip single-line and block comments so we validate user-visible code/strings
      const noComments = src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '');
      expect(noComments, `Banned meta-jargon found in ${rel}`).not.toMatch(bannedPattern);
    }
  });

  it('parses multi-event SSE buffers, heartbeats, and partial chunks cleanly', () => {
    const chunk1 =
      ': heartbeat\n\nevent: progress\nid: 1\ndata: {"stage":"planning","progress_pct":45}\n\nevent: comple';
    const r1 = parseSseChunkBuffer(chunk1);
    expect(r1.events).toHaveLength(1);
    expect(r1.events[0]).toEqual({
      event: 'progress',
      id: '1',
      data: '{"stage":"planning","progress_pct":45}',
    });
    expect(r1.remainder).toBe('event: comple');

    const r2 = parseSseChunkBuffer(r1.remainder + 'ted\ndata: {"status":"succeeded"}\n\n');
    expect(r2.events).toHaveLength(1);
    expect(r2.events[0].event).toBe('completed');
    expect(r2.remainder).toBe('');
  });

  it('streams job SSE using Authorization Bearer header and NEVER leaks JWT in URL', async () => {
    setAccessToken('eyJ.fake.jwt');
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response('event: completed\ndata: {"status":"succeeded"}\n\n', {
        status: 200,
        headers: { 'Content-Type': 'text/event-stream' },
      })
    );

    const received: string[] = [];
    await apiClient.streamJobEvents('job-123', (ev) => received.push(ev.event));

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [url, init] = fetchSpy.mock.calls[0];
    expect(String(url)).toBe('/v1/jobs/job-123/events');
    expect(String(url)).not.toContain('eyJ');
    expect(String(url)).not.toContain('token=');
    const headers = init?.headers as Record<string, string>;
    expect(headers['Authorization']).toBe('Bearer eyJ.fake.jwt');
    expect(received).toEqual(['completed']);

    fetchSpy.mockRestore();
    setAccessToken(null);
  });

  it('stores pieces, renders, outbox and local pain entries cleanly', async () => {
    await offlineDb.putPiece({
      key: 'r1:sha256:abc',
      routine_id: 'r1',
      content_hash: 'sha256:abc',
      mei_xml: '<mei/>',
      updated_at: '2026-12-02T00:00:00Z',
    });
    const p = await offlineDb.getPiece('r1:sha256:abc');
    expect(p?.mei_xml).toBe('<mei/>');

    await offlineDb.enqueueOutbox({
      id: 'out-1',
      method: 'POST',
      path: '/v1/sessions/s1:complete',
      body: { pain_semaphore: 'green' },
      idempotency_key: 'idem-1',
      created_at: '2026-12-02T00:00:00Z',
      attempts: 0,
    });
    const items = await offlineDb.listOutbox();
    expect(items.some((i) => i.id === 'out-1')).toBe(true);
    await offlineDb.removeOutbox('out-1');
  });

  it('H12: Gemini key vault API methods send write-only payloads and NEVER persist keys in browser storage', async () => {
    setAccessToken('eyJ.admin.jwt');
    const calls: Array<{ url: string; method: string; body?: string }> = [];
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? 'GET';
      const body = init?.body ? String(init.body) : undefined;
      calls.push({ url, method, body });

      if (url === '/v1/admin/ai-config/gemini-key' && method === 'PUT') {
        return new Response(
          JSON.stringify({
            configured: true,
            source: 'ui_encrypted',
            key_hint: 'test…3456',
            updated_at: '2026-12-02T20:00:00Z',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }
      if (url === '/v1/admin/ai-config/gemini-key:test' && method === 'POST') {
        return new Response(
          JSON.stringify({
            ok: true,
            model: 'gemini-2.5-flash',
            latency_ms: 142,
            http_status: 200,
            detail: 'Conexión exitosa',
            source: 'ui_encrypted',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }
      if (url === '/v1/admin/ai-config/gemini-key' && method === 'DELETE') {
        return new Response(
          JSON.stringify({
            configured: false,
            source: 'none',
            key_hint: null,
            updated_at: null,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });

    const sampleKey = 'test-gemini-vault-key-123456';
    const saved = await apiClient.setGeminiApiKey(sampleKey);
    expect(saved.configured).toBe(true);
    expect(saved.source).toBe('ui_encrypted');

    const tested = await apiClient.testGeminiApiKey();
    expect(tested.ok).toBe(true);
    expect(tested.latency_ms).toBe(142);

    const revoked = await apiClient.deleteGeminiApiKey();
    expect(revoked.configured).toBe(false);
    expect(revoked.source).toBe('none');

    expect(calls.map((c) => `${c.method} ${c.url}`)).toEqual([
      'PUT /v1/admin/ai-config/gemini-key',
      'POST /v1/admin/ai-config/gemini-key:test',
      'DELETE /v1/admin/ai-config/gemini-key',
    ]);
    // Verify API key is NEVER persisted in localStorage or sessionStorage
    expect(JSON.stringify(localStorage)).not.toContain(sampleKey);
    expect(JSON.stringify(sessionStorage)).not.toContain(sampleKey);

    fetchSpy.mockRestore();
    setAccessToken(null);
  });
});
