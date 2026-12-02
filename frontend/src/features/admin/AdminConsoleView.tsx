/**
 * Music Gym — Admin & Runtime AI Configuration Console (ADR-16 + H7)
 * Features:
 *   1. Prominent «Modo de IA» Switch:
 *        - Full Local (Ollama — $0 / Sin egreso de datos)
 *        - Híbrido (Gemini → Fallback → Ollama Local → L2)
 *   2. Gestor de Modelos Ollama (H7):
 *        - GET /v1/admin/ollama/models (installed vs 6 curated low-resource models)
 *        - RAM/size badges, 1-click active selection
 *        - «Descargar modelo» streaming SSE progress (%, MB, status) from POST /v1/admin/ollama/pull with 409 lock handling
 *   3. Gemini primary/fallback selector & Live Fallback Chain visualization
 *   4. Circuit Breakers, Degradation Level override (auto/L0/L1/L2) & Audited Kill Switch with impact preview
 *   5. FinOps Cost Ledger, Live Telemetry (HTTP 200, ms, tokens, fallback trace), Model Registry & Hash-Chained Audit Log
 *
 * Security invariant: NEVER reference backend env-var names in frontend bundle!
 */

import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity,
  AlertOctagon,
  ArrowRight,
  CheckCircle2,
  Cloud,
  Cpu,
  DollarSign,
  Download,
  Eye,
  EyeOff,
  KeyRound,
  Lock,
  PlugZap,
  RefreshCw,
  Shield,
  ShieldCheck,
  Trash2,
} from 'lucide-react';
import { apiClient, ApiError } from '../../api/client';
import { CURATED_OLLAMA_MODELS, OFFLINE_AI_CONFIG } from '../../api/demoFallback';
import { DegradationBadge } from '../../components/StatusBadges';
import { formatDecimal, formatUsd } from '../../i18n/esAR';
import { useApp } from '../../state/AppContext';
import type {
  AdminTelemetryResponse,
  AiExecutionMode,
  AiRuntimeConfig,
  AuditLogResponse,
  DegradationOverride,
  GeminiKeyTestResponse,
  ModelEndpoint,
  OllamaModelsResponse,
  OllamaPullProgress,
} from '../../types/api';

const GEMINI_PRIMARY_OPTIONS = ['gemini-2.5-flash', 'gemini-2.5-pro', 'gemini-2.0-flash'];
const GEMINI_FALLBACK_OPTIONS = ['gemini-2.5-flash-lite', 'gemini-2.0-flash-lite', 'gemini-2.5-flash'];

function formatMb(bytes: number): string {
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export const AdminConsoleView: React.FC = () => {
  const { user, backendConnected, isOnline } = useApp();

  const [config, setConfig] = useState<AiRuntimeConfig>(OFFLINE_AI_CONFIG);
  const [ollamaData, setOllamaData] = useState<OllamaModelsResponse>({
    schema_version: 'ollama_models.v1',
    ollama_reachable: false,
    ollama_base_url: 'http://host.docker.internal:11434',
    active_model: 'qwen2.5:1.5b',
    pull_in_progress: null,
    models: CURATED_OLLAMA_MODELS,
  });
  const [telemetry, setTelemetry] = useState<AdminTelemetryResponse | null>(null);
  const [modelsRegistry, setModelsRegistry] = useState<ModelEndpoint[]>([]);
  const [auditLog, setAuditLog] = useState<AuditLogResponse | null>(null);

  const [loading, setLoading] = useState<boolean>(false);
  const [savingConfig, setSavingConfig] = useState<boolean>(false);
  const [banner, setBanner] = useState<{ kind: 'det' | 'warn' | 'danger'; text: string } | null>(null);

  // Editable form fields
  const [geminiPrimary, setGeminiPrimary] = useState<string>(config.gemini_primary_model);
  const [geminiFallback, setGeminiFallback] = useState<string>(config.gemini_fallback_model);
  const [dailyBudget, setDailyBudget] = useState<number>(config.daily_budget_usd);
  const [monthlyBudget, setMonthlyBudget] = useState<number>(config.monthly_budget_usd);
  const [killReason, setKillReason] = useState<string>(
    config.kill_switch_reason ?? 'Mantenimiento preventivo o pausa temporal de IA'
  );

  // Write-only Gemini API key vault state (NEVER persisted in browser storage)
  const [geminiKeyInput, setGeminiKeyInput] = useState<string>('');
  const [showGeminiKey, setShowGeminiKey] = useState<boolean>(false);
  const [geminiKeyBusy, setGeminiKeyBusy] = useState<boolean>(false);
  const [geminiTestResult, setGeminiTestResult] = useState<GeminiKeyTestResponse | null>(null);

  // Ollama SSE pull state
  const [pullingModel, setPullingModel] = useState<string | null>(null);
  const [pullProgress, setPullProgress] = useState<OllamaPullProgress | null>(null);
  const pullAbortRef = useRef<AbortController | null>(null);

  const isAdminRole =
    user !== null && (user.role === 'platform_admin' || user.role === 'school_admin');

  const loadAll = useCallback(async () => {
    if (!backendConnected || !isAdminRole) return;
    setLoading(true);
    try {
      const [cfg, oll, tel, reg, aud] = await Promise.all([
        apiClient.getAiConfig().catch(() => null),
        apiClient.getOllamaModels().catch(() => null),
        apiClient.getAdminTelemetry().catch(() => null),
        apiClient.listAdminModels().catch(() => null),
        apiClient.getAdminAuditLog(30).catch(() => null),
      ]);

      if (cfg) {
        setConfig(cfg);
        setGeminiPrimary(cfg.gemini_primary_model);
        setGeminiFallback(cfg.gemini_fallback_model);
        setDailyBudget(cfg.daily_budget_usd);
        setMonthlyBudget(cfg.monthly_budget_usd);
        if (cfg.kill_switch_reason) setKillReason(cfg.kill_switch_reason);
      }
      if (oll) {
        setOllamaData(oll);
        if (oll.pull_in_progress) {
          setPullingModel(oll.pull_in_progress.model);
          setPullProgress(oll.pull_in_progress);
        }
      }
      if (tel) setTelemetry(tel);
      if (reg?.items) setModelsRegistry(reg.items);
      if (aud) setAuditLog(aud);
    } finally {
      setLoading(false);
    }
  }, [backendConnected, isAdminRole]);

  useEffect(() => {
    void loadAll();
    return () => {
      pullAbortRef.current?.abort();
    };
  }, [loadAll, user?.user_id]);

  const applyConfigPatch = async (
    patch: Partial<AiRuntimeConfig>,
    successMsg: string
  ) => {
    setSavingConfig(true);
    setBanner(null);
    try {
      const updated = await apiClient.updateAiConfig(patch);
      setConfig(updated);
      setBanner({ kind: 'det', text: successMsg });
      void loadAll();
    } catch (err) {
      setBanner({
        kind: 'danger',
        text: err instanceof Error ? err.message : 'Error al actualizar configuración de IA.',
      });
    } finally {
      setSavingConfig(false);
    }
  };

  const handleModeSwitch = (mode: AiExecutionMode) => {
    void applyConfigPatch(
      { execution_mode: mode },
      mode === 'full_local'
        ? 'Modo Local (Ollama — $0 / Sin egreso de datos) activado y auditado.'
        : 'Modo Híbrido (Gemini + respaldo local) activado y auditado.'
    );
  };

  const handleActivateOllamaModel = (modelName: string) => {
    void applyConfigPatch(
      { active_ollama_model: modelName },
      `Modelo local Ollama activo actualizado a ${modelName}.`
    );
  };

  const handlePullOllamaModel = async (modelName: string) => {
    if (pullingModel || ollamaData.pull_in_progress) {
      setBanner({
        kind: 'warn',
        text: `Ya hay una descarga activa (${pullingModel ?? ollamaData.pull_in_progress?.model}). Esperá a que finalice.`,
      });
      return;
    }

    setBanner(null);
    setPullingModel(modelName);
    setPullProgress({
      model: modelName,
      status: 'Conectando con Ollama local…',
      completed_bytes: 0,
      total_bytes: 0,
      pct: 0,
    });

    const controller = new AbortController();
    pullAbortRef.current = controller;

    try {
      await apiClient.pullOllamaModelStream(
        modelName,
        (ev) => {
          try {
            const parsed = JSON.parse(ev.data) as Partial<OllamaPullProgress> & {
              error?: string;
            };
            if (ev.event === 'error' || parsed.error) {
              setBanner({
                kind: 'danger',
                text: parsed.error || 'Error descargando modelo desde Ollama.',
              });
              return;
            }
            setPullProgress({
              model: parsed.model ?? modelName,
              status: parsed.status ?? (ev.event === 'completed' ? 'Descarga completada' : 'Descargando…'),
              completed_bytes: Number(parsed.completed_bytes ?? 0),
              total_bytes: Number(parsed.total_bytes ?? 0),
              pct: Number(parsed.pct ?? (ev.event === 'completed' ? 100 : 0)),
            });
            if (ev.event === 'completed') {
              setBanner({
                kind: 'det',
                text: `Modelo ${modelName} descargado y disponible en Ollama local.`,
              });
            }
          } catch {
            // ignore keepalive frame
          }
        },
        controller.signal
      );
      await loadAll();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setBanner({
          kind: 'warn',
          text: 'Bloqueo de descarga única activo (HTTP 409): ya existe un pull de Ollama en progreso.',
        });
      } else if ((err as Error).name !== 'AbortError') {
        setBanner({
          kind: 'danger',
          text: err instanceof Error ? err.message : 'No se pudo completar la descarga en Ollama.',
        });
      }
    } finally {
      setPullingModel(null);
      setPullProgress(null);
    }
  };

  const handleToggleKillSwitch = () => {
    const turningOn = !config.kill_switch_active;
    if (turningOn && killReason.trim().length < 3) {
      setBanner({
        kind: 'warn',
        text: 'Ingresá un motivo claro (mín. 3 caracteres) antes de activar el Kill Switch.',
      });
      return;
    }
    void applyConfigPatch(
      {
        kill_switch_active: turningOn,
        kill_switch_reason: turningOn ? killReason.trim() : null,
      },
      turningOn
        ? 'Interruptor de emergencia activado: el sistema opera en modo sin IA usando plantillas base.'
        : 'Interruptor de emergencia desactivado: se restaura la operación normal.'
    );
  };

  const handleSaveGeminiKey = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = geminiKeyInput.trim();
    if (trimmed.length < 10) {
      setBanner({ kind: 'warn', text: 'Ingresá una clave de API válida (mínimo 10 caracteres).' });
      return;
    }
    setGeminiKeyBusy(true);
    setBanner(null);
    setGeminiTestResult(null);
    try {
      const res = await apiClient.setGeminiApiKey(trimmed);
      // Immediately clear write-only input from React state
      setGeminiKeyInput('');
      setShowGeminiKey(false);
      setConfig((prev) => ({
        ...prev,
        gemini_api_key_configured: res.configured,
        gemini_key_source: res.source,
        gemini_key_hint: res.key_hint,
        gemini_key_updated_at: res.updated_at,
      }));
      setBanner({
        kind: 'det',
        text: `Clave cifrada guardada (${res.key_hint ?? '****'}). Ya está activa en el servidor sin reiniciar.`,
      });
      void loadAll();
    } catch (err) {
      setBanner({
        kind: 'danger',
        text: err instanceof Error ? err.message : 'No se pudo guardar la clave de API.',
      });
    } finally {
      setGeminiKeyBusy(false);
    }
  };

  const handleTestGeminiKey = async () => {
    setGeminiKeyBusy(true);
    setBanner(null);
    setGeminiTestResult(null);
    try {
      const candidate = geminiKeyInput.trim();
      const res = await apiClient.testGeminiApiKey(candidate || undefined);
      setGeminiTestResult(res);
    } catch (err) {
      setGeminiTestResult({
        ok: false,
        model: config.gemini_primary_model,
        latency_ms: 0,
        http_status: err instanceof ApiError ? err.status : 0,
        detail: err instanceof Error ? err.message : 'No se pudo conectar con Google Gemini.',
        source: geminiKeyInput.trim() ? 'input' : config.gemini_key_source ?? 'none',
      });
    } finally {
      setGeminiKeyBusy(false);
    }
  };

  const handleRevokeGeminiKey = async () => {
    setGeminiKeyBusy(true);
    setBanner(null);
    setGeminiTestResult(null);
    try {
      const res = await apiClient.deleteGeminiApiKey();
      setConfig((prev) => ({
        ...prev,
        gemini_api_key_configured: res.configured,
        gemini_key_source: res.source,
        gemini_key_hint: res.key_hint,
        gemini_key_updated_at: res.updated_at,
      }));
      setBanner({
        kind: 'det',
        text:
          res.source === 'env'
            ? 'Clave guardada revocada. El servidor usa la clave configurada por entorno.'
            : 'Clave revocada. El sistema queda usando respaldo local Ollama.',
      });
      void loadAll();
    } catch (err) {
      setBanner({
        kind: 'danger',
        text: err instanceof Error ? err.message : 'No se pudo revocar la clave.',
      });
    } finally {
      setGeminiKeyBusy(false);
    }
  };

  const geminiKeySource =
    config.gemini_key_source ?? (config.gemini_api_key_configured ? 'env' : 'none');

  return (
    <div className="stack" data-testid="admin-console">
      {/* Header & Live Effective State */}
      <section className="card">
        <div className="row-between">
          <div>
            <h1 className="card-title" style={{ fontSize: '1.28rem' }}>
              <Shield size={21} aria-hidden="true" />
              Configuración de IA y Administración
            </h1>
            <p style={{ margin: '0.25rem 0 0', fontSize: '0.86rem', color: 'var(--muted)' }}>
              Todo cambio de modo, modelo o interruptor de emergencia queda registrado en la auditoría.
            </p>
          </div>
          <div className="row">
            <DegradationBadge
              level={config.effective_level}
              executionMode={config.execution_mode}
              offline={!isOnline}
            />
            <button
              type="button"
              className="btn btn-sm"
              disabled={loading}
              onClick={() => void loadAll()}
            >
              <RefreshCw size={14} aria-hidden="true" />
              {loading ? 'Actualizando…' : 'Actualizar'}
            </button>
          </div>
        </div>

        {banner && (
          <div className={`callout ${banner.kind}`} style={{ marginTop: '0.85rem' }} role="status">
            {banner.text}
          </div>
        )}
      </section>

      {/* 1. Prominent Modo de IA Toggle (ADR-16) */}
      <section className="card stack" aria-label="Modo de ejecución de IA">
        <div className="card-header">
          <h2 className="card-title">Modo de ejecución de IA</h2>
          <span className="badge badge-petrol">
            Clave Gemini en servidor: {config.gemini_api_key_configured ? 'Configurada ✓' : 'No configurada (usa respaldo local)'}
          </span>
        </div>

        <div className="grid-2">
          <button
            type="button"
            className="card"
            data-testid="mode-full-local"
            disabled={savingConfig}
            onClick={() => handleModeSwitch('full_local')}
            style={{
              textAlign: 'left',
              cursor: 'pointer',
              borderWidth: config.execution_mode === 'full_local' ? 2.5 : 1,
              borderColor: config.execution_mode === 'full_local' ? 'var(--data-blue)' : 'var(--line)',
              background: config.execution_mode === 'full_local' ? 'var(--data-blue-soft)' : 'var(--surface-card)',
            }}
          >
            <div className="row-between" style={{ marginBottom: '0.4rem' }}>
              <strong className="row" style={{ gap: '0.45rem', color: 'var(--data-blue)', fontSize: '1.02rem' }}>
                <Cpu size={20} aria-hidden="true" />
                Modo Local (Ollama — $0 / Sin egreso de datos)
              </strong>
              {config.execution_mode === 'full_local' && (
                <span className="badge badge-blue">ACTIVO</span>
              )}
            </div>
            <p style={{ margin: 0, fontSize: '0.86rem', color: 'var(--ink-secondary)' }}>
              Cero tráfico hacia servicios externos. Ejecuta localmente vía Ollama ({config.active_ollama_model}) con respaldo automático en plantillas base.
            </p>
          </button>

          <button
            type="button"
            className="card"
            data-testid="mode-hybrid-gemini"
            disabled={savingConfig}
            onClick={() => handleModeSwitch('hybrid_gemini')}
            style={{
              textAlign: 'left',
              cursor: 'pointer',
              borderWidth: config.execution_mode === 'hybrid_gemini' ? 2.5 : 1,
              borderColor: config.execution_mode === 'hybrid_gemini' ? 'var(--ai-orange)' : 'var(--line)',
              background: config.execution_mode === 'hybrid_gemini' ? 'var(--ai-orange-soft)' : 'var(--surface-card)',
            }}
          >
            <div className="row-between" style={{ marginBottom: '0.4rem' }}>
              <strong className="row" style={{ gap: '0.45rem', color: 'var(--ai-orange-ink)', fontSize: '1.02rem' }}>
                <Cloud size={20} aria-hidden="true" />
                Modo Híbrido (Gemini + respaldo local)
              </strong>
              {config.execution_mode === 'hybrid_gemini' && (
                <span className="badge badge-ai">ACTIVO</span>
              )}
            </div>
            <p style={{ margin: 0, fontSize: '0.86rem', color: 'var(--ink-secondary)' }}>
              Prioriza Gemini ({config.gemini_primary_model}) con respaldo automático en {config.gemini_fallback_model}, Ollama ({config.active_ollama_model}) y plantillas base.
            </p>
          </button>
        </div>

        {/* Live Fallback Chain Visualization */}
        <div
          style={{
            padding: '0.75rem 1rem',
            borderRadius: 'var(--radius-md)',
            background: 'var(--surface-elevated)',
            border: '1px solid var(--line)',
          }}
        >
          <div className="section-label" style={{ marginBottom: '0.45rem' }}>
            CADENA DE FALLBACK ACTIVA EN TIEMPO REAL
          </div>
          <div className="row" data-testid="fallback-chain-viz">
            {config.active_fallback_chain.map((node, idx) => (
              <React.Fragment key={`${node}-${idx}`}>
                <span
                  className={`badge ${
                    node.startsWith('gemini')
                      ? 'badge-ai'
                      : node.startsWith('ollama')
                        ? 'badge-blue'
                        : 'badge-det'
                  } mono`}
                >
                  {idx + 1}. {node}
                </span>
                {idx < config.active_fallback_chain.length - 1 && (
                  <ArrowRight size={15} aria-hidden="true" />
                )}
              </React.Fragment>
            ))}
          </div>
        </div>

        {/* Write-Only Encrypted Gemini API Key Vault */}
        <div
          className="stack"
          data-testid="gemini-key-vault"
          style={{
            padding: '0.9rem 1rem',
            borderRadius: 'var(--radius-md)',
            background: 'var(--surface-elevated)',
            border: '1px solid var(--line)',
            gap: '0.65rem',
          }}
        >
          <div className="row-between">
            <strong className="row" style={{ gap: '0.45rem', color: 'var(--petrol)' }}>
              <KeyRound size={17} aria-hidden="true" />
              Clave de API de Google Gemini
            </strong>
            <span
              className={`badge ${
                geminiKeySource === 'ui_encrypted'
                  ? 'badge-det'
                  : geminiKeySource === 'env'
                    ? 'badge-blue'
                    : 'badge-amber'
              }`}
              data-testid="gemini-key-status-pill"
            >
              {geminiKeySource === 'ui_encrypted'
                ? `Clave cifrada guardada (${config.gemini_key_hint ?? '****'})`
                : geminiKeySource === 'env'
                  ? 'Configurada por entorno del servidor'
                  : 'Sin clave configurada (respaldo Ollama local)'}
            </span>
          </div>

          <form onSubmit={(e) => void handleSaveGeminiKey(e)} className="row" style={{ alignItems: 'flex-end' }}>
            <div className="field" style={{ flex: '1 1 280px' }}>
              <label htmlFor="adm-gemini-key-input">Nueva clave de API (solo escritura)</label>
              <div className="password-input-wrap">
                <input
                  id="adm-gemini-key-input"
                  data-testid="gemini-key-input"
                  type={showGeminiKey ? 'text' : 'password'}
                  className="input mono"
                  autoComplete="off"
                  spellCheck={false}
                  placeholder="Pegá tu clave de Google AI Studio…"
                  value={geminiKeyInput}
                  onChange={(e) => setGeminiKeyInput(e.target.value)}
                  style={{ width: '100%', paddingRight: '3rem' }}
                />
                <button
                  type="button"
                  className="password-toggle-btn"
                  aria-label={showGeminiKey ? 'Ocultar clave' : 'Mostrar clave'}
                  onClick={() => setShowGeminiKey((v) => !v)}
                >
                  {showGeminiKey ? <EyeOff size={17} aria-hidden="true" /> : <Eye size={17} aria-hidden="true" />}
                </button>
              </div>
            </div>

            <div className="row" style={{ gap: '0.45rem' }}>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={geminiKeyBusy || geminiKeyInput.trim().length < 10}
                data-testid="gemini-key-save-btn"
              >
                <Lock size={15} aria-hidden="true" />
                Guardar clave
              </button>

              <button
                type="button"
                className="btn"
                disabled={geminiKeyBusy || (!geminiKeyInput.trim() && geminiKeySource === 'none')}
                data-testid="gemini-key-test-btn"
                onClick={() => void handleTestGeminiKey()}
              >
                <PlugZap size={15} aria-hidden="true" />
                Probar conexión
              </button>

              {geminiKeySource === 'ui_encrypted' && (
                <button
                  type="button"
                  className="btn btn-danger"
                  disabled={geminiKeyBusy}
                  data-testid="gemini-key-revoke-btn"
                  onClick={() => void handleRevokeGeminiKey()}
                >
                  <Trash2 size={15} aria-hidden="true" />
                  Revocar clave
                </button>
              )}
            </div>
          </form>

          <p style={{ margin: 0, fontSize: '0.8rem', color: 'var(--muted)' }}>
            Se cifra con AES-256-GCM en el servidor, nunca se vuelve a mostrar ni se guarda en el navegador, y entra en vigor sin reiniciar.
          </p>

          {geminiTestResult && (
            <div
              className={`callout ${geminiTestResult.ok ? 'det' : 'danger'}`}
              role="status"
              data-testid="gemini-key-test-result"
            >
              <div className="row-between">
                <strong>
                  {geminiTestResult.ok ? 'Conexión con Google Gemini verificada ✓' : 'Error al conectar con Google Gemini'}
                </strong>
                <span className="mono" style={{ fontSize: '0.8rem' }}>
                  {geminiTestResult.model} · {geminiTestResult.latency_ms} ms
                  {geminiTestResult.http_status > 0 ? ` · HTTP ${geminiTestResult.http_status}` : ''}
                </span>
              </div>
              <div style={{ fontSize: '0.84rem', marginTop: '0.2rem' }}>{geminiTestResult.detail}</div>
            </div>
          )}
        </div>
      </section>

      {/* 2. Gestor de Modelos Locales (Ollama) */}
      <section className="card stack" aria-label="Gestor de Modelos Locales Ollama" data-testid="ollama-manager">
        <div className="card-header">
          <h2 className="card-title">
            <Cpu size={19} aria-hidden="true" />
            Gestor de Modelos Locales (Ollama)
          </h2>
          <div className="row">
            <span className={`badge ${ollamaData.ollama_reachable ? 'badge-det' : 'badge-amber'}`}>
              Ollama {ollamaData.ollama_reachable ? 'Conectado ✓' : 'No alcanzable'}
            </span>
            <span className="badge badge-petrol mono">
              Activo: {ollamaData.active_model}
            </span>
          </div>
        </div>

        {/* Live SSE Pull Progress Bar */}
        {pullProgress && (
          <div className="callout" role="status" aria-live="polite" data-testid="ollama-pull-progress">
            <div className="row-between" style={{ marginBottom: '0.4rem' }}>
              <strong>
                Descargando <span className="mono">{pullProgress.model}</span> — {pullProgress.status}
              </strong>
              <span className="mono" style={{ fontWeight: 700 }}>
                {Math.round(pullProgress.pct)}%
                {pullProgress.total_bytes > 0 &&
                  ` (${formatMb(pullProgress.completed_bytes)} / ${formatMb(pullProgress.total_bytes)})`}
              </span>
            </div>
            <div className="progress-track">
              <div className="progress-fill ai" style={{ width: `${Math.max(4, pullProgress.pct)}%` }} />
            </div>
          </div>
        )}

        <div className="grid-3">
          {ollamaData.models.map((m) => {
            const isThisPulling = pullingModel === m.name;
            const anyPulling = Boolean(pullingModel || ollamaData.pull_in_progress);
            const ramBadgeCls =
              m.ram_badge === 'ultra-light'
                ? 'badge-det'
                : m.ram_badge === 'light'
                  ? 'badge-blue'
                  : m.ram_badge === 'medium'
                    ? 'badge-amber'
                    : 'badge-red';

            return (
              <article
                key={m.name}
                className="card stack"
                style={{
                  gap: '0.55rem',
                  padding: '0.9rem',
                  borderWidth: m.active ? 2 : 1,
                  borderColor: m.active ? 'var(--data-blue)' : 'var(--line)',
                  background: m.active ? 'var(--data-blue-soft)' : 'var(--surface-card)',
                }}
              >
                <div className="row-between">
                  <strong className="mono" style={{ fontSize: '0.98rem' }}>
                    {m.name}
                  </strong>
                  <div className="row" style={{ gap: '0.25rem' }}>
                    {m.recommended && <span className="badge badge-det">Recomendado</span>}
                    {m.active && <span className="badge badge-blue">Activo</span>}
                  </div>
                </div>

                <div className="row" style={{ gap: '0.35rem' }}>
                  <span className={`badge ${ramBadgeCls}`}>{m.ram_badge}</span>
                  <span className="badge badge-petrol mono">
                    Disco {formatDecimal(m.size_gb, 1)} GB
                  </span>
                  <span className="badge badge-petrol mono">
                    RAM {formatDecimal(m.ram_required_gb, 1)} GB
                  </span>
                </div>

                <p style={{ margin: 0, fontSize: '0.82rem', color: 'var(--ink-secondary)', flex: 1 }}>
                  {m.description}
                </p>

                <div className="row-between" style={{ paddingTop: '0.4rem', borderTop: '1px solid var(--line)' }}>
                  <span style={{ fontSize: '0.78rem', color: m.installed ? 'var(--det-green-ink)' : 'var(--muted)', fontWeight: 700 }}>
                    {m.installed ? 'Instalado localmente ✓' : 'Disponible para descarga'}
                  </span>

                  {m.installed ? (
                    <button
                      type="button"
                      className={`btn btn-sm ${m.active ? 'btn-primary' : 'btn-det'}`}
                      disabled={m.active || savingConfig}
                      onClick={() => handleActivateOllamaModel(m.name)}
                    >
                      {m.active ? 'En uso' : 'Activar modelo'}
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-sm btn-ai"
                      disabled={anyPulling || !ollamaData.ollama_reachable}
                      data-testid={`pull-${m.name}`}
                      onClick={() => void handlePullOllamaModel(m.name)}
                    >
                      <Download size={14} aria-hidden="true" />
                      {isThisPulling ? 'Descargando…' : 'Descargar modelo'}
                    </button>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      </section>

      {/* 3. Gemini Selectors, Degradation Override & Audited Kill Switch */}
      <div className="grid-2">
        <section className="card stack" aria-label="Modelos Gemini y niveles de degradación">
          <div className="card-header">
            <h2 className="card-title">Modelos Gemini, Presupuesto y Nivel de Degradación</h2>
          </div>

          <div className="grid-2">
            <div className="field">
              <label htmlFor="adm-gem-primary">Gemini Primario (L0)</label>
              <select
                id="adm-gem-primary"
                className="select mono"
                value={geminiPrimary}
                onChange={(e) => setGeminiPrimary(e.target.value)}
              >
                {GEMINI_PRIMARY_OPTIONS.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </div>

            <div className="field">
              <label htmlFor="adm-gem-fallback">Gemini Fallback (L1)</label>
              <select
                id="adm-gem-fallback"
                className="select mono"
                value={geminiFallback}
                onChange={(e) => setGeminiFallback(e.target.value)}
              >
                {GEMINI_FALLBACK_OPTIONS.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </div>

            <div className="field">
              <label htmlFor="adm-budget-day">Tope diario (USD)</label>
              <input
                id="adm-budget-day"
                type="number"
                className="input mono"
                min={0}
                max={1000}
                step={0.5}
                value={dailyBudget}
                onChange={(e) => setDailyBudget(Number(e.target.value))}
              />
            </div>

            <div className="field">
              <label htmlFor="adm-budget-month">Tope mensual (USD)</label>
              <input
                id="adm-budget-month"
                type="number"
                className="input mono"
                min={0}
                max={10000}
                step={1}
                value={monthlyBudget}
                onChange={(e) => setMonthlyBudget(Number(e.target.value))}
              />
            </div>
          </div>

          <div className="field">
            <label>Forzar nivel de degradación (para pruebas de resiliencia en vivo)</label>
            <div className="row">
              {(['auto', 'L0', 'L1', 'L2'] as DegradationOverride[]).map((lvl) => (
                <button
                  key={lvl}
                  type="button"
                  className={`btn btn-sm ${config.degradation_override === lvl ? 'btn-primary' : ''}`}
                  disabled={savingConfig}
                  onClick={() =>
                    void applyConfigPatch(
                      { degradation_override: lvl },
                      `Override de degradación establecido en ${lvl}.`
                    )
                  }
                >
                  {lvl === 'auto' ? 'Automático' : `Forzar ${lvl}`}
                </button>
              ))}
            </div>
          </div>

          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <button
              type="button"
              className="btn btn-primary"
              disabled={savingConfig}
              onClick={() =>
                void applyConfigPatch(
                  {
                    gemini_primary_model: geminiPrimary,
                    gemini_fallback_model: geminiFallback,
                    daily_budget_usd: dailyBudget,
                    monthly_budget_usd: monthlyBudget,
                  },
                  'Modelos Gemini y topes FinOps actualizados.'
                )
              }
            >
              Guardar modelos y topes
            </button>
          </div>
        </section>

        {/* Kill Switch with Impact Preview */}
        <section className="card stack" aria-label="Kill Switch de IA">
          <div className="card-header">
            <h2 className="card-title" style={{ color: 'var(--danger-red)' }}>
              <AlertOctagon size={19} aria-hidden="true" />
              Interruptor de emergencia (Modo sin IA)
            </h2>
            <span className={`badge ${config.kill_switch_active ? 'badge-red' : 'badge-det'}`}>
              {config.kill_switch_active ? 'MODO SIN IA ACTIVO' : 'Operación normal'}
            </span>
          </div>

          <div className={`callout ${config.kill_switch_active ? 'danger' : 'warn'}`}>
            <strong>Vista previa de impacto:</strong> al activar este interruptor, todas las solicitudes de asistencia
            se resuelven de inmediato con plantillas base (sin consumo de presupuesto ni cuota de usuario). El atril,
            metrónomo, partituras y progreso siguen funcionando al 100%.
          </div>

          <div className="field">
            <label htmlFor="kill-reason">Motivo obligatorio para el registro de auditoría</label>
            <input
              id="kill-reason"
              type="text"
              className="input"
              maxLength={240}
              value={killReason}
              onChange={(e) => setKillReason(e.target.value)}
            />
          </div>

          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <button
              type="button"
              className={`btn ${config.kill_switch_active ? 'btn-det' : 'btn-danger'}`}
              disabled={savingConfig}
              data-testid="kill-switch-btn"
              onClick={handleToggleKillSwitch}
            >
              {config.kill_switch_active ? 'Restaurar operación normal' : 'Activar modo sin IA'}
            </button>
          </div>
        </section>
      </div>

      {/* 4. FinOps Cost Ledger & Circuit Breakers */}
      <div className="grid-2">
        <section className="card stack" aria-label="FinOps y Costos de IA">
          <div className="card-header">
            <h2 className="card-title">
              <DollarSign size={18} aria-hidden="true" />
              FinOps · Cost Ledger & Latencia
            </h2>
          </div>

          <div className="grid-2">
            <div className="card" style={{ padding: '0.75rem', background: 'var(--surface-elevated)' }}>
              <div className="section-label">GASTO DEL MES</div>
              <div className="mono" style={{ fontSize: '1.35rem', fontWeight: 700, color: 'var(--petrol)' }}>
                {formatUsd(telemetry?.spend_month_usd ?? 0)}
              </div>
              <div style={{ fontSize: '0.78rem', color: 'var(--muted)' }}>
                Tope: {formatUsd(telemetry?.monthly_budget_usd ?? config.monthly_budget_usd)}
              </div>
            </div>

            <div className="card" style={{ padding: '0.75rem', background: 'var(--surface-elevated)' }}>
              <div className="section-label">GASTO DE HOY</div>
              <div className="mono" style={{ fontSize: '1.35rem', fontWeight: 700, color: 'var(--petrol)' }}>
                {formatUsd(telemetry?.spend_day_usd ?? 0)}
              </div>
              <div style={{ fontSize: '0.78rem', color: 'var(--muted)' }}>
                Tope: {formatUsd(telemetry?.daily_budget_usd ?? config.daily_budget_usd)}
              </div>
            </div>

            <div className="card" style={{ padding: '0.75rem', background: 'var(--surface-elevated)' }}>
              <div className="section-label">LLAMADAS MES / FALLBACK</div>
              <div className="mono" style={{ fontSize: '1.2rem', fontWeight: 700 }}>
                {telemetry?.total_calls_month ?? 0} · {formatDecimal(telemetry?.fallback_rate_pct ?? 0, 1)}% L2
              </div>
            </div>

            <div className="card" style={{ padding: '0.75rem', background: 'var(--surface-elevated)' }}>
              <div className="section-label">LATENCIA P95</div>
              <div className="mono" style={{ fontSize: '1.2rem', fontWeight: 700 }}>
                {telemetry?.p95_latency_ms ?? 0} ms
              </div>
            </div>
          </div>
        </section>

        {/* Circuit Breakers & Model Registry */}
        <section className="card stack" aria-label="Circuit Breakers y Registro de Modelos">
          <div className="card-header">
            <h2 className="card-title">
              <Activity size={18} aria-hidden="true" />
              Circuit Breakers & Model Registry ({modelsRegistry.length})
            </h2>
          </div>

          <div className="stack" style={{ gap: '0.45rem' }}>
            {(telemetry?.breakers ?? []).length === 0 ? (
              <div className="callout det">
                Todos los circuit breakers cerrados (salud nominal, 0 fallas consecutivas).
              </div>
            ) : (
              telemetry?.breakers.map((b) => (
                <div key={b.model_key} className="row-between" style={{ padding: '0.4rem 0', borderBottom: '1px solid var(--line)' }}>
                  <span className="mono">{b.model_key}</span>
                  <span
                    className={`badge ${
                      b.state === 'closed' ? 'badge-det' : b.state === 'half_open' ? 'badge-amber' : 'badge-red'
                    }`}
                  >
                    {b.state.toUpperCase()} ({b.consecutive_failures} fallas)
                  </span>
                </div>
              ))
            )}

            {modelsRegistry.slice(0, 5).map((ep) => (
              <div key={ep.model_key} className="row-between" style={{ fontSize: '0.84rem', padding: '0.35rem 0', borderBottom: '1px solid var(--line)' }}>
                <div>
                  <strong className="mono">{ep.model_key}</strong>{' '}
                  <span style={{ color: 'var(--muted)' }}>({ep.provider} · {ep.license})</span>
                </div>
                <span className="badge badge-petrol">{ep.status} ({ep.canary_pct}%)</span>
              </div>
            ))}
          </div>
        </section>
      </div>

      {/* 5. Live Telemetry Recent Traces Table */}
      <section className="card stack" aria-label="Telemetría en vivo de trabajos IA">
        <div className="card-header">
          <h2 className="card-title">Telemetría en vivo (últimos trabajos IA & fallbacks)</h2>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Función</th>
                <th>Estado</th>
                <th>Modo</th>
                <th>Modelo</th>
                <th>Nivel</th>
                <th>Latencia</th>
                <th>Tokens (in→out)</th>
                <th>Costo USD</th>
              </tr>
            </thead>
            <tbody>
              {(telemetry?.recent_jobs ?? []).length === 0 ? (
                <tr>
                  <td colSpan={8} style={{ textAlign: 'center', color: 'var(--muted)' }}>
                    Sin trazas recientes aún. Ejecutá una edición IA o consulta F7 para ver la telemetría en vivo.
                  </td>
                </tr>
              ) : (
                telemetry?.recent_jobs.slice(0, 12).map((j) => (
                  <tr key={j.job_id}>
                    <td className="mono">{j.function}</td>
                    <td>
                      <span className={`badge ${j.degraded ? 'badge-amber' : j.status === 'succeeded' ? 'badge-det' : 'badge-petrol'}`}>
                        {j.status} {j.degraded ? '(HTTP 200 L2)' : ''}
                      </span>
                    </td>
                    <td className="mono">{j.execution_mode}</td>
                    <td className="mono">{j.model_key ?? 'template-l2'}</td>
                    <td className="mono">{j.degradation_level}</td>
                    <td className="mono">{j.latency_ms} ms</td>
                    <td className="mono">
                      {j.tokens_in}→{j.tokens_out}
                    </td>
                    <td className="mono">{formatUsd(j.cost_usd)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* 6. Hash-Chained Append-Only Audit Log */}
      <section className="card stack" aria-label="Registro de auditoría encadenado por SHA-256">
        <div className="card-header">
          <h2 className="card-title">
            <Lock size={18} aria-hidden="true" />
            Audit Log inmutable (encadenamiento SHA-256)
          </h2>
          <span className={`badge ${auditLog?.chain_valid !== false ? 'badge-det' : 'badge-red'}`}>
            {auditLog?.chain_valid !== false ? (
              <>
                <ShieldCheck size={14} aria-hidden="true" />
                Cadena criptográfica íntegra ✓
              </>
            ) : (
              'Alerta: integridad de cadena rota'
            )}
          </span>
        </div>

        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Seq</th>
                <th>Acción</th>
                <th>Hash SHA-256</th>
                <th>Fecha</th>
              </tr>
            </thead>
            <tbody>
              {(auditLog?.items ?? []).length === 0 ? (
                <tr>
                  <td colSpan={4} style={{ textAlign: 'center', color: 'var(--muted)' }}>
                    Sin eventos de auditoría cargados todavía.
                  </td>
                </tr>
              ) : (
                auditLog?.items.slice(0, 15).map((entry) => (
                  <tr key={entry.seq}>
                    <td className="mono">#{entry.seq}</td>
                    <td>
                      <span className="row" style={{ gap: '0.35rem' }}>
                        <CheckCircle2 size={14} color="var(--det-green)" aria-hidden="true" />
                        <strong className="mono">{entry.action}</strong>
                      </span>
                    </td>
                    <td className="mono" style={{ fontSize: '0.78rem' }}>
                      {entry.entry_hash.slice(0, 20)}…
                    </td>
                    <td className="mono" style={{ fontSize: '0.8rem' }}>
                      {new Date(entry.created_at).toLocaleString('es-AR')}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
};
