/**
 * Music Gym — Hardened API Client & Fetch-Based SSE Streamer
 * Security Invariants:
 *   - Relative URLs ONLY (/v1/*, /healthz, /readyz) — satisfies strict CSP `connect-src 'self'`
 *   - JWT ALWAYS sent via `Authorization: Bearer` header — NEVER in query string URLs!
 *   - RFC 9457 ProblemDetails error normalization
 *   - Idempotency-Key auto-attached on required mutations
 *   - Offline outbox queue replay when connectivity returns
 */

import { offlineDb } from '../offline/db';
import type {
  AdminTelemetryResponse,
  AiRuntimeConfig,
  AssignmentItem,
  AuditLogResponse,
  AuthUser,
  CalibrationResult,
  ExerciseItem,
  GeminiKeyStatusResponse,
  GeminiKeyTestResponse,
  JobAccepted,
  JobStatus,
  LoginResponse,
  ModelEndpoint,
  OllamaModelsResponse,
  ProblemDetails,
  ProgressSummary,
  ReadyzResponse,
  RegisterRequest,
  RemixRequest,
  RemixResponse,
  RoundResultResponse,
  RoutineDetail,
  RoutineSummary,
  SessionCompleteResponse,
  SessionSummary,
  TeacherProgressResponse,
  TechnicalProfile,
  TechnicalProfileUpdate,
  TheoryQueryResponse,
} from '../types/api';

const TOKEN_STORAGE_KEY = 'mgym_access_token';

export class ApiError extends Error {
  readonly status: number;
  readonly problem: ProblemDetails | null;

  constructor(status: number, message: string, problem: ProblemDetails | null = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.problem = problem;
  }
}

export function generateUuid(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === 'x' ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

let memoryToken: string | null = null;

export function getAccessToken(): string | null {
  if (memoryToken) return memoryToken;
  try {
    memoryToken = sessionStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    memoryToken = null;
  }
  return memoryToken;
}

export function setAccessToken(token: string | null): void {
  memoryToken = token;
  try {
    if (token) {
      sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // ignore storage failures in private browsing
  }
}

interface RequestOpts {
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE';
  body?: unknown;
  idempotent?: boolean;
  idempotencyKey?: string;
  ifMatch?: string;
  accept?: string;
  skipAuth?: boolean;
  signal?: AbortSignal;
}

async function apiFetch<T>(path: string, opts: RequestOpts = {}): Promise<T> {
  const headers: Record<string, string> = {
    Accept: opts.accept ?? 'application/json',
  };

  if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }
  if (!opts.skipAuth) {
    const token = getAccessToken();
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }
  }
  if (opts.idempotent || opts.idempotencyKey) {
    headers['Idempotency-Key'] = opts.idempotencyKey ?? generateUuid();
  }
  if (opts.ifMatch) {
    headers['If-Match'] = opts.ifMatch;
  }

  const res = await fetch(path, {
    method: opts.method ?? 'GET',
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    signal: opts.signal,
  });

  if (!res.ok) {
    let problem: ProblemDetails | null = null;
    try {
      problem = (await res.json()) as ProblemDetails;
    } catch {
      problem = null;
    }
    const detail = problem?.detail || problem?.title || `Error HTTP ${res.status}`;
    throw new ApiError(res.status, detail, problem);
  }

  if (opts.accept === 'application/mei+xml' || opts.accept === 'text/plain') {
    return (await res.text()) as unknown as T;
  }
  return (await res.json()) as T;
}

export interface ParsedSseEvent {
  event: string;
  data: string;
  id?: string;
}

/**
 * Pure SSE frame parser (exported for unit tests).
 */
export function parseSseChunkBuffer(
  buffer: string
): { events: ParsedSseEvent[]; remainder: string } {
  const normalized = buffer.replace(/\r\n/g, '\n');
  const blocks = normalized.split('\n\n');
  const remainder = blocks.pop() ?? '';
  const events: ParsedSseEvent[] = [];

  for (const block of blocks) {
    if (!block.trim()) continue;
    let eventName = 'message';
    let id: string | undefined;
    const dataLines: string[] = [];

    for (const line of block.split('\n')) {
      if (line.startsWith(':')) continue; // SSE comment / heartbeat
      const colonIdx = line.indexOf(':');
      if (colonIdx === -1) continue;
      const field = line.slice(0, colonIdx).trim();
      const val = line.slice(colonIdx + 1).replace(/^ /, '');
      if (field === 'event') eventName = val;
      else if (field === 'data') dataLines.push(val);
      else if (field === 'id') id = val;
    }

    if (dataLines.length > 0) {
      events.push({ event: eventName, data: dataLines.join('\n'), id });
    }
  }

  return { events, remainder };
}

/**
 * Fetch-based SSE client — passes JWT in Authorization header (NEVER in URL query params!).
 */
export async function streamSse(
  path: string,
  options: {
    method?: 'GET' | 'POST';
    body?: unknown;
    signal?: AbortSignal;
    onEvent: (ev: ParsedSseEvent) => void;
  }
): Promise<void> {
  const headers: Record<string, string> = {
    Accept: 'text/event-stream',
  };
  const token = getAccessToken();
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }

  const res = await fetch(path, {
    method: options.method ?? 'GET',
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    signal: options.signal,
  });

  if (!res.ok) {
    let problem: ProblemDetails | null = null;
    try {
      problem = (await res.json()) as ProblemDetails;
    } catch {
      problem = null;
    }
    throw new ApiError(res.status, problem?.detail || `Error SSE HTTP ${res.status}`, problem);
  }

  if (!res.body) return;
  const reader = res.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parsed = parseSseChunkBuffer(buffer);
    buffer = parsed.remainder;
    for (const ev of parsed.events) {
      options.onEvent(ev);
    }
  }

  if (buffer.trim()) {
    const tail = parseSseChunkBuffer(buffer + '\n\n');
    for (const ev of tail.events) {
      options.onEvent(ev);
    }
  }
}

export const apiClient = {
  // Health
  readyz: () => apiFetch<ReadyzResponse>('/readyz', { skipAuth: true }),

  // Auth
  login: (identifier: string, password: string) =>
    apiFetch<LoginResponse>('/v1/auth/login', {
      method: 'POST',
      body: { identifier, password },
      skipAuth: true,
    }),
  register: (payload: RegisterRequest) =>
    apiFetch<LoginResponse>('/v1/auth/register', {
      method: 'POST',
      body: payload,
      skipAuth: true,
    }),
  me: () => apiFetch<AuthUser>('/v1/auth/me'),

  // Profile & Ramp Calibration
  getProfile: () => apiFetch<TechnicalProfile>('/v1/profile/technical'),
  updateProfile: (payload: TechnicalProfileUpdate) =>
    apiFetch<TechnicalProfile>('/v1/profile/technical', { method: 'PUT', body: payload }),
  commitCalibration: (payload: { technique: string; cutoff_bpm: number; subdiv: number }) =>
    apiFetch<CalibrationResult>('/v1/profile/calibration', { method: 'POST', body: payload }),

  // Catalog
  listExercises: (params?: { instrument?: string; technique?: string; phase?: string; level?: string }) => {
    const qs = new URLSearchParams();
    if (params?.instrument) qs.set('instrument', params.instrument);
    if (params?.technique) qs.set('technique', params.technique);
    if (params?.phase) qs.set('phase', params.phase);
    if (params?.level) qs.set('level', params.level);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return apiFetch<{ items: ExerciseItem[]; total: number }>(`/v1/catalog/exercises${suffix}`);
  },
  searchCatalog: (payload: { query: string; instrument?: string; level?: string; limit?: number }) =>
    apiFetch<{ mode: 'hybrid_pgvector' | 'fulltext_fallback'; items: ExerciseItem[] }>(
      '/v1/catalog:search',
      { method: 'POST', body: payload }
    ),

  // Routines & MEI Scores
  listRoutines: () => apiFetch<{ items: RoutineSummary[] }>('/v1/routines'),
  getRoutine: (routineId: string) => apiFetch<RoutineDetail>(`/v1/routines/${routineId}`),
  getRoutineScoreMei: (routineId: string) =>
    apiFetch<string>(`/v1/routines/${routineId}/score`, { accept: 'application/mei+xml' }),
  createRoutine: (payload: {
    title: string;
    fork_from_routine_id?: string | null;
    target_minutes: number;
    key: string;
    instrument: string;
    tuning: string;
    tempo_profile?: string;
  }) =>
    apiFetch<RoutineDetail>('/v1/routines', { method: 'POST', body: payload, idempotent: true }),
  remixRoutine: (routineId: string, payload: RemixRequest, etag?: string) =>
    apiFetch<RemixResponse>(`/v1/routines/${routineId}:remix`, {
      method: 'POST',
      body: payload,
      ifMatch: etag,
    }),

  // AI Generation & Edit Diff (Async 202 + Fetch SSE)
  generateRoutine: (payload: {
    prompt: string;
    instrument: string;
    tuning: string;
    strategy?: 'auto' | 'template';
    locale?: string;
  }) =>
    apiFetch<RoutineDetail | JobAccepted>('/v1/routines:generate', {
      method: 'POST',
      body: payload,
      idempotent: true,
    }),
  proposeEdit: (routineId: string, prompt: string) =>
    apiFetch<JobAccepted>(`/v1/routines/${routineId}:propose-edit`, {
      method: 'POST',
      body: { prompt, locale: 'es-AR' },
      idempotent: true,
    }),
  commitVersion: (
    routineId: string,
    payload: {
      job_id?: string | null;
      source: 'ai' | 'manual' | 'template' | 'import';
      rationale?: string | null;
      accepted_ops: Record<string, unknown>[];
    },
    etag?: string
  ) =>
    apiFetch<RoutineDetail>(`/v1/routines/${routineId}/versions`, {
      method: 'POST',
      body: payload,
      idempotent: true,
      ifMatch: etag,
    }),

  // Jobs
  getJob: (jobId: string) => apiFetch<JobStatus>(`/v1/jobs/${jobId}`),
  cancelJob: (jobId: string) => apiFetch<JobStatus>(`/v1/jobs/${jobId}:cancel`, { method: 'POST' }),
  streamJobEvents: (
    jobId: string,
    onEvent: (ev: ParsedSseEvent) => void,
    signal?: AbortSignal
  ) => streamSse(`/v1/jobs/${jobId}/events`, { method: 'GET', onEvent, signal }),

  // Practice Sessions (offline outbox safe)
  upsertSession: (sessionId: string, payload: { routine_version_id: string; started_at: string }) =>
    apiFetch<SessionSummary>(`/v1/sessions/${sessionId}`, { method: 'PUT', body: payload }),
  recordRoundResult: (
    sessionId: string,
    slot: number,
    payload: {
      client_result_id: string;
      routine_version_id: string;
      technique: string;
      self_rating: 'clean' | 'almost' | 'dirty' | null;
      bpm_target: number;
      bpm_reached: number;
    }
  ) =>
    apiFetch<RoundResultResponse>(`/v1/sessions/${sessionId}/rounds/${slot}/results`, {
      method: 'POST',
      body: payload,
    }),
  completeSession: (
    sessionId: string,
    payload: {
      completed_at: string;
      pain_semaphore: 'green' | 'amber' | 'red';
      pain_score_consented: number | null;
      pain_body_area: string | null;
      sync_pain_consent: boolean;
    }
  ) =>
    apiFetch<SessionCompleteResponse>(`/v1/sessions/${sessionId}:complete`, {
      method: 'POST',
      body: payload,
      idempotent: true,
    }),

  // Progress & F7 Theory
  getProgressSummary: () => apiFetch<ProgressSummary>('/v1/progress/summary'),
  queryTheory: (payload: {
    question: string;
    note_naming: 'cde' | 'doremi';
    structured_fallback?: Record<string, unknown> | null;
  }) => apiFetch<TheoryQueryResponse>('/v1/theory:query', { method: 'POST', body: payload }),

  // Teachers & Assignments
  listAssignments: () => apiFetch<{ items: AssignmentItem[] }>('/v1/assignments'),
  createAssignment: (payload: {
    routine_version_id: string;
    student_id: string;
    due_date?: string | null;
    notes?: string;
  }) =>
    apiFetch<AssignmentItem>('/v1/assignments', {
      method: 'POST',
      body: payload,
      idempotent: true,
    }),
  getTeacherStudentsProgress: () =>
    apiFetch<TeacherProgressResponse>('/v1/teachers/me/students/progress'),

  // Admin: Runtime AI Config, Gemini Key Vault, Ollama Manager, Models, Telemetry & Audit Log
  getAiConfig: () => apiFetch<AiRuntimeConfig>('/v1/admin/ai-config'),
  updateAiConfig: (payload: Partial<AiRuntimeConfig>) =>
    apiFetch<AiRuntimeConfig>('/v1/admin/ai-config', { method: 'PUT', body: payload }),
  setGeminiApiKey: (apiKey: string) =>
    apiFetch<GeminiKeyStatusResponse>('/v1/admin/ai-config/gemini-key', {
      method: 'PUT',
      body: { api_key: apiKey },
    }),
  testGeminiApiKey: (apiKey?: string) =>
    apiFetch<GeminiKeyTestResponse>('/v1/admin/ai-config/gemini-key:test', {
      method: 'POST',
      body: apiKey ? { api_key: apiKey } : {},
    }),
  deleteGeminiApiKey: () =>
    apiFetch<GeminiKeyStatusResponse>('/v1/admin/ai-config/gemini-key', {
      method: 'DELETE',
    }),
  getOllamaModels: () => apiFetch<OllamaModelsResponse>('/v1/admin/ollama/models'),
  pullOllamaModelStream: (
    model: string,
    onEvent: (ev: ParsedSseEvent) => void,
    signal?: AbortSignal
  ) => streamSse('/v1/admin/ollama/pull', { method: 'POST', body: { model }, onEvent, signal }),
  listAdminModels: () => apiFetch<{ items: ModelEndpoint[] }>('/v1/admin/models'),
  promoteAdminModel: (
    modelKey: string,
    payload: { target_status: 'shadow' | 'canary' | 'active' | 'retired'; canary_pct: number; reason: string }
  ) =>
    apiFetch<ModelEndpoint>(`/v1/admin/models/${encodeURIComponent(modelKey)}:promote`, {
      method: 'POST',
      body: payload,
      idempotent: true,
    }),
  getAdminTelemetry: () => apiFetch<AdminTelemetryResponse>('/v1/admin/telemetry'),
  getAdminAuditLog: (limit = 50) => apiFetch<AuditLogResponse>(`/v1/admin/audit-log?limit=${limit}`),
};

/**
 * Flushes offline IndexedDB outbox queue idempotently when connection is restored.
 */
export async function flushOfflineOutbox(): Promise<number> {
  const items = await offlineDb.listOutbox();
  let flushed = 0;
  for (const item of items) {
    try {
      await apiFetch(item.path, {
        method: item.method,
        body: item.body,
        idempotencyKey: item.idempotency_key,
      });
      await offlineDb.removeOutbox(item.id);
      flushed += 1;
    } catch (err) {
      if (err instanceof ApiError && err.status >= 400 && err.status < 500 && err.status !== 408 && err.status !== 429) {
        await offlineDb.removeOutbox(item.id);
      } else {
        break; // Still offline or server error; retry later
      }
    }
  }
  return flushed;
}
