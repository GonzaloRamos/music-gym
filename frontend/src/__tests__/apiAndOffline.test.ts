import { describe, expect, it, vi } from 'vitest';
import { apiClient, parseSseChunkBuffer, setAccessToken } from '../api/client';
import { offlineDb } from '../offline/db';

describe('SSE Parser, Auth Header Hygiene & Offline IndexedDB Stores', () => {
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
