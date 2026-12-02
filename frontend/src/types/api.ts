/**
 * Music Gym Frontend — Authoritative API & Domain TypeScript Contracts
 * Matches contracts/openapi.yaml and contracts/schemas/*.json 1:1.
 */

export type Technique =
  | 'alt_picking'
  | 'subdiv_switch'
  | 'scales_3nps'
  | 'intervals'
  | 'chromatic'
  | 'string_skipping'
  | 'sweep'
  | 'legato'
  | 'chord_arpeggio'
  | 'bass_fundamentals';

export type PhaseType = 'warmup' | 'core' | 'cooldown';
export type InstrumentType = 'guitar_6' | 'bass_4';
export type TuningName =
  | 'E_standard'
  | 'Eb_standard'
  | 'D_standard'
  | 'drop_D'
  | 'bass_4_standard';
export type SkillLevel = 'beginner' | 'intermediate' | 'advanced';
export type TempoProfile = 'steady' | 'conservative' | 'standard' | 'challenge';
export type NoteNaming = 'cde' | 'doremi';
export type SelfRating = 'clean' | 'almost' | 'dirty';
export type HealthSemaphore = 'green' | 'amber' | 'red';
export type AiExecutionMode = 'full_local' | 'hybrid_gemini';
export type DegradationLevel = 'L0' | 'L1' | 'L2';
export type DegradationOverride = 'auto' | 'L0' | 'L1' | 'L2';
export type UserRole =
  | 'owner'
  | 'school_admin'
  | 'teacher'
  | 'student'
  | 'tutor'
  | 'platform_admin';

export interface ProblemDetails {
  type: string;
  title: string;
  status: number;
  detail: string;
  instance?: string;
  code: string;
  retryable: boolean;
  fallback?: Record<string, unknown> | null;
  trace_id: string;
  violations?: InvariantViolation[];
}

export interface InvariantViolation {
  code: string;
  path: string;
  message: string;
}

export interface RegisterRequest {
  display_name: string;
  email: string;
  password: string;
  instrument?: InstrumentType;
  level?: SkillLevel;
}

export interface AuthUser {
  user_id: string;
  tenant_id: string;
  tenant_name: string;
  email: string;
  display_name: string;
  role: UserRole;
  plan: string;
  locale: string;
  note_naming: NoteNaming;
  ai_quota_used: number;
  ai_quota_limit: number;
}

export interface LoginResponse {
  access_token: string;
  token_type: 'Bearer';
  expires_in: number;
  user: AuthUser;
}

export interface TechnicalProfile {
  instrument: InstrumentType;
  tuning: TuningName;
  scale_mm: number;
  frets: number;
  level: SkillLevel;
  max_span_mm: number;
  laterality: 'right' | 'left';
  minutes_per_day: number;
  weekly_goal_sessions: number;
  clean_nps_by_technique: Record<Technique, number>;
  pain_restricted: boolean;
  progression_frozen: boolean;
  pain_events_7d: number;
  pain_share_consent: boolean;
}

export interface TechnicalProfileUpdate {
  instrument?: InstrumentType;
  tuning?: TuningName;
  level?: SkillLevel;
  minutes_per_day?: number;
  weekly_goal_sessions?: number;
  note_naming?: NoteNaming;
  pain_share_consent?: boolean;
}

export interface CalibrationResult {
  technique: Technique;
  clean_bpm: number;
  clean_nps: number;
  message: string;
}

export interface ExerciseItem {
  id: string;
  template_id: string;
  version: number;
  label: string;
  phase_default: PhaseType;
  technique: Technique;
  level: SkillLevel;
  instrument: InstrumentType;
  primary_hand: 'left' | 'right' | 'both';
  high_load: boolean;
  license: 'original' | 'public_domain' | 'licensed';
}

export interface HarmonyChord {
  degree: string;
  symbol: string;
  midi_notes: number[];
}

export interface ManifestPass {
  pass_index: number;
  stage_id: string;
  stage_label: 'Lento' | 'A tempo' | 'Rápido' | 'Continuo';
  stage_ratio: number;
  bpm: number;
  nps: number;
  t0_s: number;
  t1_s: number;
  piece_t0_s: number;
  piece_t1_s: number;
  beats: number;
}

export interface ManifestNote {
  note_id: string;
  tab_note_id: string;
  qstamp: number;
  qdur: number;
  midi: number;
  course: number;
  fret: number;
  finger: number;
  artic: 'dnbow' | 'upbow' | 'hammer' | 'pull' | 'none';
  measure_n: number;
}

export interface ManifestRound {
  round_id: string;
  slot: number;
  phase: PhaseType;
  label: string;
  technique: Technique;
  exercise_id: string;
  template_ref: string;
  license: 'original' | 'public_domain' | 'licensed';
  subdiv: 2 | 3 | 4 | 6;
  meter_count: 2 | 3 | 4 | 6;
  meter_unit: 2 | 4 | 8;
  beats_per_pass: number;
  locked: boolean;
  high_intensity: boolean;
  primary_hand: 'left' | 'right' | 'both';
  start_s: number;
  duration_s: number;
  harmony_chords: HarmonyChord[];
  passes: ManifestPass[];
  notes: ManifestNote[];
}

export interface RoutineManifest {
  schema_version: 'manifest.v1';
  engine_version: string;
  content_hash: string;
  routine_title: string;
  key: string;
  instrument: {
    type: InstrumentType;
    tuning_name: TuningName;
    open_midi: number[];
    scale_mm: number;
    frets: number;
  };
  total_duration_s: number;
  phase_breakdown: {
    warmup_s: number;
    core_s: number;
    cooldown_s: number;
    warmup_pct: number;
    core_pct: number;
    cooldown_pct: number;
  };
  rounds: ManifestRound[];
}

export interface RoutineSummary {
  id: string;
  slug: string | null;
  title: string;
  version: number;
  total_seconds: number;
  key: string;
  instrument: string;
  source: 'ai' | 'template' | 'manual' | 'import';
  degraded: boolean;
  is_catalog_preset: boolean;
  updated_at: string;
}

export interface RoutineDetail {
  id: string;
  version_id: string;
  version: number;
  etag: string;
  title: string;
  source: 'ai' | 'template' | 'manual' | 'import';
  degraded: boolean;
  degraded_reason?: string | null;
  rationale?: string | null;
  content_hash: string;
  score_url: string;
  dsl: Record<string, unknown>;
  manifest: RoutineManifest;
}

export interface RemixRequest {
  operation:
    | 'rescale'
    | 'transpose'
    | 'swap_round'
    | 'tempo_profile'
    | 'tuning'
    | 'toggle_lock'
    | 'reorder'
    | 'fork'
    | 'add_round'
    | 'edit_round'
    | 'remove_round';
  commit?: boolean;
  target_minutes?: number | null;
  key?: string | null;
  slot?: number | null;
  target_slot?: number | null;
  exercise_id?: string | null;
  tempo_profile?: TempoProfile | null;
  tuning?: TuningName | null;
  title?: string | null;
  phase?: PhaseType | null;
  duration_s?: number | null;
  label?: string | null;
  insert_after_slot?: number | null;
}

export interface RemixResponse {
  valid: boolean;
  violations: InvariantViolation[];
  coverage_debt: string[];
  routine: RoutineDetail;
}

export interface JobAccepted {
  job_id: string;
  status: 'queued' | 'running';
  events_url: string;
  poll_after_ms: number;
}

export interface PlanOp {
  op: 'replace' | 'insert' | 'remove' | 'move' | 'set_total' | 'set_key' | 'set_tempo_profile';
  slot: number | null;
  target_slot: number | null;
  phase: PhaseType | null;
  candidate: string | null;
  weight: number | null;
  tempo_profile: TempoProfile | null;
  total_minutes: number | null;
  key: string | null;
  label?: string | null;
  summary?: string | null;
  before_s?: number | null;
  after_s?: number | null;
  locked?: boolean;
}

export interface JobStatus {
  job_id: string;
  function: string;
  status: 'queued' | 'running' | 'succeeded' | 'degraded' | 'failed' | 'cancelled';
  stage: string;
  progress_pct: number;
  model_key?: string | null;
  execution_mode: string;
  degradation_level: string;
  source?: 'ai' | 'template' | null;
  degraded: boolean;
  degraded_reason?: string | null;
  tokens_in: number;
  tokens_out: number;
  latency_ms: number;
  cost_usd: number;
  result?: Record<string, unknown> | null;
  created_at: string;
}

export interface SessionSummary {
  session_id: string;
  routine_version_id: string;
  started_at: string;
  rounds_recorded: number;
}

export interface RoundResultResponse {
  client_result_id: string;
  duplicate: boolean;
  progression: {
    next_bpm_target: number;
    rule: string;
    explanation: string;
  };
  session: {
    rounds_recorded: number;
    rounds_total: number;
  };
}

export interface SessionCompleteResponse {
  session_id: string;
  pain_semaphore: HealthSemaphore;
  pain_restricted: boolean;
  progression_frozen: boolean;
  medical_advisory: boolean;
  coaching_text: string;
  coaching_source: 'ai' | 'template';
  degraded: boolean;
  next_step_hint?: string;
}

export interface ProgressSummary {
  weekly_sessions_completed: number;
  weekly_goal: number;
  wildcard_available: boolean;
  consistency_weeks: number;
  clean_nps_by_technique: Record<string, number>;
  history: Array<{
    date: string;
    technique: string;
    clean_nps: number;
    bpm_target: number;
  }>;
  missing_families: string[];
}

export interface TheoryQueryResponse {
  consulta: Record<string, unknown>;
  answer: Record<string, unknown>;
  answer_text: string;
  source: 'ai' | 'deterministic_parser';
  model_key: string;
  execution_mode: AiExecutionMode;
  latency_ms: number;
  tokens_in: number;
  tokens_out: number;
  degraded: boolean;
}

export interface AssignmentItem {
  id: string;
  routine_version_id: string;
  routine_title: string;
  teacher_id: string;
  student_id: string;
  student_name: string;
  due_date: string | null;
  notes: string;
  created_at: string;
}

export interface TeacherStudentRow {
  student_id: string;
  display_name: string;
  routine_title: string;
  adherence_7d_pct: number;
  sessions_7d: number;
  weekly_goal: number;
  trend: string;
  pain_semaphore: HealthSemaphore;
}

export interface TeacherAlert {
  severity: 'health' | 'adherence' | 'plateau';
  kind: string;
  student_id: string;
  student_name: string;
  message: string;
}

export interface TeacherProgressResponse {
  average_adherence_pct: number;
  alerts: TeacherAlert[];
  students: TeacherStudentRow[];
}

export interface AiRuntimeConfig {
  schema_version: 'ai_config.v1';
  execution_mode: AiExecutionMode;
  active_ollama_model: string;
  gemini_primary_model: string;
  gemini_fallback_model: string;
  kill_switch_active: boolean;
  kill_switch_reason: string | null;
  degradation_override: DegradationOverride;
  monthly_budget_usd: number;
  daily_budget_usd: number;
  effective_level: DegradationLevel;
  gemini_api_key_configured: boolean;
  gemini_key_source?: 'ui_encrypted' | 'env' | 'none';
  gemini_key_hint?: string | null;
  gemini_key_updated_at?: string | null;
  ollama_reachable: boolean;
  active_fallback_chain: string[];
  updated_at: string;
  updated_by: string;
}

export interface GeminiKeyStatusResponse {
  configured: boolean;
  source: 'ui_encrypted' | 'env' | 'none';
  key_hint: string | null;
  updated_at: string | null;
}

export interface GeminiKeyTestResponse {
  ok: boolean;
  model: string;
  latency_ms: number;
  http_status: number;
  detail: string;
  source: string;
}

export interface OllamaPullProgress {
  model: string;
  status: string;
  completed_bytes: number;
  total_bytes: number;
  pct: number;
}

export interface OllamaModelInfo {
  name: string;
  installed: boolean;
  active: boolean;
  curated: boolean;
  recommended: boolean;
  size_gb: number;
  ram_required_gb: number;
  ram_badge: 'ultra-light' | 'light' | 'medium' | 'heavy';
  fits_host_ram: boolean;
  description: string;
  digest: string | null;
  modified_at: string | null;
}

export interface OllamaModelsResponse {
  schema_version: 'ollama_models.v1';
  ollama_reachable: boolean;
  ollama_base_url: string;
  active_model: string;
  pull_in_progress: OllamaPullProgress | null;
  models: OllamaModelInfo[];
}

export interface ModelEndpoint {
  model_key: string;
  provider: 'gemini' | 'ollama' | 'anthropic' | 'vllm' | 'deterministic';
  base_model: string;
  lora_adapter?: string | null;
  weights_uri?: string | null;
  weights_sha256?: string | null;
  license: string;
  status: 'shadow' | 'canary' | 'active' | 'retired';
  canary_pct: number;
  capabilities: Record<string, unknown>;
  pricing: Record<string, unknown>;
  eval_scores: Record<string, unknown>;
  updated_at: string;
}

export interface CircuitBreakerState {
  model_key: string;
  state: 'closed' | 'open' | 'half_open';
  consecutive_failures: number;
  open_until: string | null;
}

export interface AdminTelemetryResponse {
  spend_month_usd: number;
  spend_day_usd: number;
  monthly_budget_usd: number;
  daily_budget_usd: number;
  total_calls_month: number;
  fallback_rate_pct: number;
  p95_latency_ms: number;
  breakers: CircuitBreakerState[];
  recent_jobs: JobStatus[];
}

export interface AuditLogEntry {
  seq: number;
  action: string;
  actor_user_id: string | null;
  payload: Record<string, unknown>;
  prev_hash: string;
  entry_hash: string;
  created_at: string;
}

export interface AuditLogResponse {
  chain_valid: boolean;
  items: AuditLogEntry[];
}

export interface ReadyzResponse {
  status: 'ready' | 'degraded';
  db: 'ok' | 'error';
  engine_version: string;
  ai_execution_mode: AiExecutionMode;
  ollama_reachable: boolean;
  effective_level: DegradationLevel;
}
