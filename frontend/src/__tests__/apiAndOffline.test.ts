import React from 'react';
import { createRoot } from 'react-dom/client';
import { act } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { apiClient, parseSseChunkBuffer, setAccessToken } from '../api/client';
import { DEFAULT_OFFLINE_PROFILE, DEFAULT_OFFLINE_USER, SEEDED_DEMO_PERSONAS } from '../api/demoFallback';
import { offlineDb } from '../offline/db';
import { AppProvider } from '../state/AppContext';

describe('SSE Parser, Auth Header Hygiene & Offline IndexedDB Stores', () => {
  it('bootstraps AppProvider once without re-firing readyz/personas/login in a loop', async () => {
    (globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    setAccessToken(null);
    const counts: Record<string, number> = {};
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      counts[url] = (counts[url] ?? 0) + 1;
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
      if (url === '/v1/auth/personas') {
        return new Response(
          JSON.stringify({ auth_mode: 'local', personas: SEEDED_DEMO_PERSONAS }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }
      if (url === '/v1/auth/login') {
        return new Response(
          JSON.stringify({
            access_token: 'eyJ.test.token',
            token_type: 'Bearer',
            expires_in: 3600,
            user: DEFAULT_OFFLINE_USER,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }
      if (url === '/v1/profile/technical') {
        return new Response(JSON.stringify(DEFAULT_OFFLINE_PROFILE), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url === '/v1/routines') {
        return new Response(JSON.stringify({ items: [] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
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
      root.render(React.createElement(AppProvider, null, React.createElement('div', null, 'ok')));
      await new Promise((r) => setTimeout(r, 80));
    });

    expect(counts['/readyz']).toBe(1);
    expect(counts['/v1/auth/personas']).toBe(1);
    expect(counts['/v1/auth/login']).toBe(1);

    await act(async () => {
      root.unmount();
    });
    host.remove();
    fetchSpy.mockRestore();
    setAccessToken(null);
  });
  it('parses multi-event SSE buffers, heartbeats, and partial chunks cleanly', () => {
    const chunk1 = ': heartbeat\n\nevent: progress\nid: 1\ndata: {"stage":"planning","progress_pct":45}\n\nevent: comple';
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

  it('stores pieces, renders, outbox and Ley 25.326 local pain entries cleanly', async () => {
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
});
