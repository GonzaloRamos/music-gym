/**
 * Music Gym — Routine Editor, Deterministic Manual Remix & AI Diff Panel (F1, F2, ADR-04)
 * - Left panel: Source of truth routine timeline, WCAG 2.5.7 drag-free accessible reorder (Up/Down),
 *   lock/unlock, rescale 10-120 min, transpose, tempo profile, tuning, swap from catalog, fork, live I1-I15 rules seal.
 * - Right panel: Natural-language prompt, fetch-based SSE stage progress (NEVER JWT in URL!),
 *   Cancel button (does not deduct quota), colorblind-safe + - ~ = diff with checkboxes,
 *   rationale, Provider/Fallback badge (Gemini / Ollama Local / Plantilla L2 + latency/tokens),
 *   [Aplicar] / [Descartar] / [Deshacer].
 */

import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  Copy,
  Lock,
  Play,
  Send,
  Sliders,
  Sparkles,
  Undo2,
  Unlock,
  XCircle,
} from 'lucide-react';
import { apiClient, ApiError } from '../../api/client';
import { validateRoundsPreview } from '../../engine';
import {
  AI_STAGE_COPY,
  formatKeyName,
  formatMinutes,
  PHASE_SHORT_LABELS,
  TECHNIQUE_LABELS,
  TEMPO_PROFILE_LABELS,
  TUNING_LABELS,
  UX_COPY,
} from '../../i18n/esAR';
import { ProviderSourceBadge, RulesSeal } from '../../components/StatusBadges';
import { useApp } from '../../state/AppContext';
import type {
  ExerciseItem,
  InvariantViolation,
  JobAccepted,
  JobStatus,
  PlanOp,
  RoutineDetail,
  TempoProfile,
  TuningName,
} from '../../types/api';

const KEYS = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];
const QUICK_PROMPTS = [
  'Hacela de 30 min y priorizá legato sin tocar el calentamiento',
  'Sumá más sweep picking y pasala a tono Re',
  'Armá una rutina suave de 20 min enfocada en púa alternada limpia',
];

interface DiffRowItem {
  id: string;
  symbol: '+' | '-' | '~' | '=';
  label: string;
  detail: string;
  checked: boolean;
  locked: boolean;
  opPayload: Record<string, unknown>;
}

function buildDiffRowsFromJob(job: JobStatus, currentRoutine: RoutineDetail): DiffRowItem[] {
  const result = job.result ?? {};
  const rawOps = (Array.isArray(result.ops) ? result.ops : []) as PlanOp[];

  if (rawOps.length > 0) {
    return rawOps.map((op, idx) => {
      const targetRound = op.slot
        ? currentRoutine.manifest.rounds.find((r) => r.slot === op.slot)
        : undefined;
      const isLocked = Boolean(op.locked || targetRound?.locked);
      let symbol: '+' | '-' | '~' | '=' = '~';
      let label = op.summary || op.label || op.op;
      let detail = '';

      if (isLocked) {
        symbol = '=';
        label = `R${op.slot ?? '?'} ${targetRound?.label ?? ''}: bloqueado, sin cambios`;
      } else if (op.op === 'insert') {
        symbol = '+';
        label = op.label || `Nuevo round en fase ${op.phase ?? 'núcleo'}`;
        detail = op.candidate ? `Catálogo ${op.candidate}` : 'Agregado por propuesta';
      } else if (op.op === 'remove') {
        symbol = '-';
        label = `Quitar R${op.slot ?? '?'} ${targetRound?.label ?? ''}`;
        detail = targetRound ? `${Math.round(targetRound.duration_s / 60)}' → 0'` : '';
      } else if (op.op === 'set_total') {
        symbol = '~';
        label = `Escalar duración total a ${op.total_minutes ?? 30} min`;
        detail = 'Recalculado por motor determinístico (22/68/10)';
      } else if (op.op === 'set_key') {
        symbol = '~';
        label = `Transponer tonalidad a ${op.key ?? 'A'}`;
        detail = 'Digitación optimizada por Viterbi';
      } else if (op.op === 'set_tempo_profile') {
        symbol = '~';
        label = `Cambiar perfil de tempo a ${op.tempo_profile ?? 'standard'}`;
      } else {
        symbol = '~';
        label = `Ajustar R${op.slot ?? '?'} ${targetRound?.label ?? ''}`;
        detail = op.candidate ? `Reemplazar por ${op.candidate}` : 'Ajuste propuesto';
      }

      return {
        id: `op-${idx}`,
        symbol,
        label,
        detail,
        checked: !isLocked,
        locked: isLocked,
        opPayload: op as unknown as Record<string, unknown>,
      };
    });
  }

  // Fallback diff summary when job generated a complete routine proposal
  const proposedRoutine = result.routine as RoutineDetail | undefined;
  if (proposedRoutine?.manifest?.rounds) {
    return proposedRoutine.manifest.rounds.map((r, idx) => ({
      id: `gen-${idx}`,
      symbol: '+',
      label: `R${r.slot} · ${r.label} (${Math.round(r.duration_s / 60)}')`,
      detail: `${PHASE_SHORT_LABELS[r.phase]} · ${TECHNIQUE_LABELS[r.technique]}`,
      checked: true,
      locked: false,
      opPayload: { op: 'replace', slot: r.slot, round_id: r.round_id },
    }));
  }

  return [
    {
      id: 'default-scale',
      symbol: '~',
      label: 'Ajuste de duración y balance de fases',
      detail: 'Validado por invariantes determinísticas I1–I15',
      checked: true,
      locked: false,
      opPayload: { op: 'set_total', total_minutes: 30 },
    },
  ];
}

export const EditorRemixView: React.FC = () => {
  const {
    user,
    profile,
    activeRoutine,
    noteNaming,
    backendConnected,
    isOnline,
    setActiveRoutineDirect,
    refreshRoutines,
    setView,
  } = useApp();

  const [previousSnapshot, setPreviousSnapshot] = useState<RoutineDetail | null>(null);
  const [serverViolations, setServerViolations] = useState<InvariantViolation[]>([]);
  const [coverageDebt, setCoverageDebt] = useState<string[]>([]);
  const [remixBusy, setRemixBusy] = useState<boolean>(false);
  const [remixFeedback, setRemixFeedback] = useState<string | null>(null);

  // Manual remix controls
  const [targetMinutes, setTargetMinutes] = useState<number>(
    Math.round(activeRoutine.manifest.total_duration_s / 60)
  );
  const [selectedKey, setSelectedKey] = useState<string>(activeRoutine.manifest.key);
  const [selectedProfile, setSelectedProfile] = useState<TempoProfile>('standard');
  const [selectedTuning, setSelectedTuning] = useState<TuningName>(
    activeRoutine.manifest.instrument.tuning_name
  );
  const [catalog, setCatalog] = useState<ExerciseItem[]>([]);
  const [swapSlot, setSwapSlot] = useState<number | null>(null);

  // AI Proposal & SSE State
  const [prompt, setPrompt] = useState<string>('');
  const [aiMode, setAiMode] = useState<'edit' | 'generate'>('edit');
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [jobStage, setJobStage] = useState<string | null>(null);
  const [jobProgress, setJobProgress] = useState<number>(0);
  const [slowWaitHint, setSlowWaitHint] = useState<boolean>(false);
  const [completedJob, setCompletedJob] = useState<JobStatus | null>(null);
  const [diffRows, setDiffRows] = useState<DiffRowItem[]>([]);
  const [aiError, setAiError] = useState<string | null>(null);
  const [applyingDiff, setApplyingDiff] = useState<boolean>(false);

  const sseAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    setTargetMinutes(Math.round(activeRoutine.manifest.total_duration_s / 60));
    setSelectedKey(activeRoutine.manifest.key);
    setSelectedTuning(activeRoutine.manifest.instrument.tuning_name);
  }, [activeRoutine]);

  useEffect(() => {
    if (!backendConnected) return;
    void apiClient
      .listExercises({ instrument: activeRoutine.manifest.instrument.type })
      .then((res) => setCatalog(res.items))
      .catch(() => undefined);
  }, [backendConnected, activeRoutine.manifest.instrument.type]);

  useEffect(() => {
    return () => {
      sseAbortRef.current?.abort();
    };
  }, []);

  const liveViolations = useMemo(() => {
    if (serverViolations.length > 0) return serverViolations;
    return validateRoundsPreview(
      activeRoutine.manifest.rounds,
      activeRoutine.manifest.total_duration_s,
      profile.pain_restricted
    );
  }, [activeRoutine.manifest, profile.pain_restricted, serverViolations]);

  const runManualRemix = async (
    payload: Parameters<typeof apiClient.remixRoutine>[1],
    label: string
  ) => {
    setRemixBusy(true);
    setRemixFeedback(null);
    setServerViolations([]);
    setCoverageDebt([]);
    const snapshot = activeRoutine;

    if (!backendConnected) {
      // Offline optimistic preview for reorder / lock
      if (payload.operation === 'toggle_lock' && payload.slot) {
        const nextRounds = activeRoutine.manifest.rounds.map((r) =>
          r.slot === payload.slot ? { ...r, locked: !r.locked } : r
        );
        setPreviousSnapshot(snapshot);
        setActiveRoutineDirect({
          ...activeRoutine,
          manifest: { ...activeRoutine.manifest, rounds: nextRounds },
        });
        setRemixFeedback(`${label} aplicado localmente.`);
      } else if (payload.operation === 'reorder' && payload.slot && payload.target_slot) {
        const list = [...activeRoutine.manifest.rounds];
        const fromIdx = list.findIndex((r) => r.slot === payload.slot);
        const toIdx = list.findIndex((r) => r.slot === payload.target_slot);
        if (fromIdx >= 0 && toIdx >= 0) {
          const [moved] = list.splice(fromIdx, 1);
          list.splice(toIdx, 0, moved);
          const renumbered = list.map((r, i) => ({ ...r, slot: i + 1 }));
          setPreviousSnapshot(snapshot);
          setActiveRoutineDirect({
            ...activeRoutine,
            manifest: { ...activeRoutine.manifest, rounds: renumbered },
          });
          setRemixFeedback('Orden actualizado localmente.');
        }
      } else {
        setRemixFeedback('Conectate para regenerar partitura MEI con este remix.');
      }
      setRemixBusy(false);
      return;
    }

    try {
      const res = await apiClient.remixRoutine(activeRoutine.id, { ...payload, commit: true }, activeRoutine.etag);
      setServerViolations(res.violations ?? []);
      setCoverageDebt(res.coverage_debt ?? []);
      if (res.routine) {
        setPreviousSnapshot(snapshot);
        setActiveRoutineDirect(res.routine);
        setRemixFeedback(`${label} aplicado · v${res.routine.version} validada.`);
      }
    } catch (err) {
      if (err instanceof ApiError && err.problem?.violations?.length) {
        setServerViolations(err.problem.violations);
      }
      setRemixFeedback(err instanceof Error ? err.message : 'No se pudo aplicar el remix.');
    } finally {
      setRemixBusy(false);
    }
  };

  const trackJobViaSse = async (accepted: JobAccepted) => {
    setActiveJobId(accepted.job_id);
    setJobStage('queued');
    setJobProgress(10);
    setSlowWaitHint(false);
    setCompletedJob(null);
    setAiError(null);

    const slowTimer = window.setTimeout(() => setSlowWaitHint(true), 10000);
    const controller = new AbortController();
    sseAbortRef.current = controller;

    const finalizeFromStatus = (status: JobStatus) => {
      window.clearTimeout(slowTimer);
      setActiveJobId(null);
      setSlowWaitHint(false);
      setJobStage(status.status);
      setJobProgress(100);
      setCompletedJob(status);

      if (status.status === 'succeeded' || status.status === 'degraded') {
        const proposedRoutine = status.result?.routine as RoutineDetail | undefined;
        if (aiMode === 'generate' && proposedRoutine?.manifest) {
          setDiffRows(buildDiffRowsFromJob(status, activeRoutine));
        } else {
          setDiffRows(buildDiffRowsFromJob(status, activeRoutine));
        }
      } else if (status.status === 'failed') {
        setAiError('No logramos una propuesta válida; podés usar una plantilla determinística.');
      }
    };

    try {
      await apiClient.streamJobEvents(
        accepted.job_id,
        (ev) => {
          try {
            const data = JSON.parse(ev.data) as Partial<JobStatus> & {
              stage?: string;
              progress_pct?: number;
            };
            if (data.stage) setJobStage(data.stage);
            if (typeof data.progress_pct === 'number') setJobProgress(data.progress_pct);
            if (ev.event === 'completed' || ev.event === 'degraded' || data.status === 'succeeded' || data.status === 'degraded') {
              void apiClient.getJob(accepted.job_id).then(finalizeFromStatus);
              controller.abort();
            } else if (ev.event === 'error' || data.status === 'failed' || data.status === 'cancelled') {
              void apiClient.getJob(accepted.job_id).then(finalizeFromStatus);
              controller.abort();
            }
          } catch {
            // ignore non-JSON heartbeat frame
          }
        },
        controller.signal
      );

      // If SSE closed cleanly without final frame, fetch authoritative job status once
      const latest = await apiClient.getJob(accepted.job_id);
      if (latest.status !== 'queued' && latest.status !== 'running') {
        finalizeFromStatus(latest);
      } else {
        // Light poll fallback until terminal state
        for (let attempt = 0; attempt < 25; attempt++) {
          if (controller.signal.aborted) break;
          await new Promise((r) => window.setTimeout(r, Math.max(400, accepted.poll_after_ms || 700)));
          const polled = await apiClient.getJob(accepted.job_id);
          setJobStage(polled.stage);
          setJobProgress(polled.progress_pct);
          if (polled.status !== 'queued' && polled.status !== 'running') {
            finalizeFromStatus(polled);
            break;
          }
        }
      }
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        try {
          const latest = await apiClient.getJob(accepted.job_id);
          finalizeFromStatus(latest);
        } catch {
          window.clearTimeout(slowTimer);
          setActiveJobId(null);
          setAiError('Se interrumpió el stream de progreso. Podés reintentar o usar plantilla L2.');
        }
      }
    }
  };

  const handleSubmitAiPrompt = async (strategy: 'auto' | 'template' = 'auto') => {
    const cleanPrompt = prompt.trim();
    if (cleanPrompt.length < 3) {
      setAiError('Escribí un pedido de al menos 3 caracteres.');
      return;
    }
    if (!isOnline || !backendConnected) {
      setAiError(UX_COPY.offlineAiNotice);
      return;
    }

    setAiError(null);
    setCompletedJob(null);
    setDiffRows([]);

    try {
      if (aiMode === 'edit' && strategy === 'auto') {
        const accepted = await apiClient.proposeEdit(activeRoutine.id, cleanPrompt);
        await trackJobViaSse(accepted);
      } else {
        const resp = await apiClient.generateRoutine({
          prompt: cleanPrompt,
          instrument: activeRoutine.manifest.instrument.type,
          tuning: activeRoutine.manifest.instrument.tuning_name,
          strategy,
          locale: 'es-AR',
        });
        if ('job_id' in resp) {
          await trackJobViaSse(resp);
        } else {
          // Immediate 201 cache hit or L2 template
          setPreviousSnapshot(activeRoutine);
          setActiveRoutineDirect(resp);
          setRemixFeedback(
            strategy === 'template'
              ? 'Rutina armada con plantilla determinística L2 (sin usar cuota de IA).'
              : 'Propuesta resuelta desde caché determinística de tu espacio.'
          );
          void refreshRoutines();
        }
      }
    } catch (err) {
      setAiError(err instanceof Error ? err.message : 'No se pudo enviar el pedido.');
    }
  };

  const handleCancelJob = async () => {
    sseAbortRef.current?.abort();
    if (activeJobId) {
      try {
        await apiClient.cancelJob(activeJobId);
      } catch {
        // ignore
      }
    }
    setActiveJobId(null);
    setJobStage('cancelled');
    setSlowWaitHint(false);
  };

  const handleApplyDiff = async () => {
    if (!completedJob) return;
    setApplyingDiff(true);
    setAiError(null);

    try {
      // If this was a full routine generation, switch directly to the generated routine
      const generatedRoutine = completedJob.result?.routine as RoutineDetail | undefined;
      if (aiMode === 'generate' && generatedRoutine?.id) {
        setPreviousSnapshot(activeRoutine);
        setActiveRoutineDirect(generatedRoutine);
        setCompletedJob(null);
        setDiffRows([]);
        setRemixFeedback('Nueva rutina aplicada. Guardamos la anterior por si querés deshacer.');
        void refreshRoutines();
        return;
      }

      const acceptedOps = diffRows.filter((r) => r.checked && !r.locked).map((r) => r.opPayload);
      const updated = await apiClient.commitVersion(
        activeRoutine.id,
        {
          job_id: completedJob.job_id,
          source: completedJob.source === 'template' ? 'template' : 'ai',
          rationale: String(completedJob.result?.rationale ?? 'Propuesta aceptada por el músico'),
          accepted_ops: acceptedOps,
        },
        activeRoutine.etag
      );
      setPreviousSnapshot(activeRoutine);
      setActiveRoutineDirect(updated);
      setCompletedJob(null);
      setDiffRows([]);
      setRemixFeedback(`Listo. Guardamos v${updated.version} (y conservamos la anterior para Deshacer).`);
      void refreshRoutines();
    } catch (err) {
      setAiError(err instanceof Error ? err.message : 'No se pudo aplicar los cambios.');
    } finally {
      setApplyingDiff(false);
    }
  };

  const handleUndo = () => {
    if (!previousSnapshot) return;
    setActiveRoutineDirect(previousSnapshot);
    setPreviousSnapshot(null);
    setRemixFeedback('Cambios deshechos: restauramos la versión anterior.');
  };

  const rounds = activeRoutine.manifest.rounds;
  const remainingQuota = Math.max(0, user.ai_quota_limit - user.ai_quota_used);

  return (
    <div className="stack">
      {/* Header Bar */}
      <div className="card" style={{ padding: '0.85rem 1.15rem' }}>
        <div className="row-between">
          <div>
            <h1 className="card-title" style={{ fontSize: '1.25rem' }}>
              <Sliders size={20} aria-hidden="true" />
              Editor · {activeRoutine.title} (v{activeRoutine.version})
            </h1>
            <p style={{ margin: '0.2rem 0 0', fontSize: '0.84rem', color: 'var(--muted)' }}>
              {UX_COPY.aiVsRulesBanner}
            </p>
          </div>
          <div className="row">
            {previousSnapshot && (
              <button type="button" className="btn" onClick={handleUndo}>
                <Undo2 size={16} aria-hidden="true" />
                Deshacer último cambio
              </button>
            )}
            <button
              type="button"
              className="btn"
              disabled={remixBusy}
              onClick={() =>
                void runManualRemix(
                  { operation: 'fork', title: `${activeRoutine.title} (Mi copia)` },
                  'Fork (Guardar como mía)'
                )
              }
            >
              <Copy size={16} aria-hidden="true" />
              Guardar como mía
            </button>
            <button type="button" className="btn btn-primary" onClick={() => setView('player')}>
              <Play size={16} aria-hidden="true" />
              Tocar en el atril
            </button>
          </div>
        </div>
      </div>

      {/* Live I1–I15 Deterministic Rules Seal */}
      <RulesSeal
        violations={liveViolations}
        totalSeconds={activeRoutine.manifest.total_duration_s}
        warmupPct={activeRoutine.manifest.phase_breakdown.warmup_pct}
        corePct={activeRoutine.manifest.phase_breakdown.core_pct}
        cooldownPct={activeRoutine.manifest.phase_breakdown.cooldown_pct}
      />

      {remixFeedback && (
        <div className="callout det" role="status">
          {remixFeedback}
        </div>
      )}
      {coverageDebt.length > 0 && (
        <div className="callout warn" role="status">
          Deuda de cobertura registrada al acortar: <strong>{coverageDebt.join(', ')}</strong> (se prioriza en tu próxima sesión).
        </div>
      )}

      {/* Split Workspace: Left = Current Routine & Manual Remix; Right = AI Diff Panel */}
      <div className="grid-split">
        {/* LEFT: Current Routine Timeline + Accessible Reorder + Manual Remix */}
        <section className="card stack" aria-label="Rutina actual y remix manual">
          <div className="card-header">
            <h2 className="card-title">RUTINA ACTUAL (fuente de verdad)</h2>
            <span className="badge badge-petrol mono">
              {formatMinutes(activeRoutine.manifest.total_duration_s)} · Tono{' '}
              {formatKeyName(activeRoutine.manifest.key, noteNaming)}
            </span>
          </div>

          {/* Rounds List with WCAG 2.5.7 Drag-Free Reorder Buttons */}
          <div className="stack" style={{ gap: '0.5rem' }}>
            {rounds.map((r, idx) => {
              const samePhaseUp = idx > 0 && rounds[idx - 1].phase === r.phase;
              const samePhaseDown = idx < rounds.length - 1 && rounds[idx + 1].phase === r.phase;
              const topBpm = Math.max(...r.passes.map((p) => p.bpm));

              return (
                <div
                  key={r.round_id}
                  className="row-between"
                  style={{
                    padding: '0.6rem 0.75rem',
                    borderRadius: 'var(--radius-md)',
                    border: '1px solid var(--line)',
                    background: 'var(--surface-elevated)',
                  }}
                >
                  <div>
                    <div className="row" style={{ gap: '0.4rem' }}>
                      <span className="badge badge-petrol">{PHASE_SHORT_LABELS[r.phase]}</span>
                      <strong>
                        R{r.slot} · {r.label}
                      </strong>
                      {r.locked && <span className="badge badge-human">Bloqueado</span>}
                      {r.high_intensity && <span className="badge badge-ai">Alta int.</span>}
                    </div>
                    <div style={{ fontSize: '0.8rem', color: 'var(--muted)', marginTop: '0.2rem' }}>
                      {TECHNIQUE_LABELS[r.technique]} ·{' '}
                      <span className="mono">{Math.round(r.duration_s / 60)} min</span> · pico{' '}
                      <span className="mono">{topBpm} BPM</span>
                    </div>
                  </div>

                  {/* Accessible drag-free controls (WCAG 2.5.7) */}
                  <div className="row" style={{ gap: '0.25rem' }}>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={!samePhaseUp || remixBusy}
                      aria-label={`Subir round ${r.slot} ${r.label}`}
                      onClick={() =>
                        void runManualRemix(
                          { operation: 'reorder', slot: r.slot, target_slot: rounds[idx - 1].slot },
                          `Reordenar R${r.slot}`
                        )
                      }
                    >
                      <ArrowUp size={14} aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={!samePhaseDown || remixBusy}
                      aria-label={`Bajar round ${r.slot} ${r.label}`}
                      onClick={() =>
                        void runManualRemix(
                          { operation: 'reorder', slot: r.slot, target_slot: rounds[idx + 1].slot },
                          `Reordenar R${r.slot}`
                        )
                      }
                    >
                      <ArrowDown size={14} aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={remixBusy}
                      aria-label={r.locked ? `Desbloquear round ${r.slot}` : `Bloquear round ${r.slot}`}
                      onClick={() =>
                        void runManualRemix(
                          { operation: 'toggle_lock', slot: r.slot },
                          r.locked ? `Desbloquear R${r.slot}` : `Bloquear R${r.slot}`
                        )
                      }
                    >
                      {r.locked ? <Lock size={14} aria-hidden="true" /> : <Unlock size={14} aria-hidden="true" />}
                    </button>
                    {catalog.length > 0 && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => setSwapSlot(swapSlot === r.slot ? null : r.slot)}
                      >
                        Cambiar
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>

          {swapSlot !== null && catalog.length > 0 && (
            <div className="callout">
              <div className="row-between" style={{ marginBottom: '0.45rem' }}>
                <strong>Elegí un ejercicio del catálogo para R{swapSlot}:</strong>
                <button type="button" className="btn btn-sm" onClick={() => setSwapSlot(null)}>
                  Cerrar
                </button>
              </div>
              <div className="row">
                {catalog.slice(0, 8).map((ex) => (
                  <button
                    key={ex.id}
                    type="button"
                    className="btn btn-sm"
                    onClick={() => {
                      const s = swapSlot;
                      setSwapSlot(null);
                      void runManualRemix(
                        { operation: 'swap_round', slot: s, exercise_id: ex.id },
                        `Cambiar R${s} a ${ex.label}`
                      );
                    }}
                  >
                    {ex.label}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Deterministic Manual Remix Controls (work without AI!) */}
          <div style={{ paddingTop: '0.75rem', borderTop: '1px solid var(--line)' }} className="stack">
            <div className="section-label">REMIX DETERMINÍSTICO MANUAL (SIN IA · SIN CUOTA)</div>

            <div className="grid-2">
              <div className="field">
                <label htmlFor="remix-mins">Escalar duración ({targetMinutes} min)</label>
                <div className="row">
                  <input
                    id="remix-mins"
                    type="range"
                    min={10}
                    max={120}
                    step={5}
                    value={targetMinutes}
                    onChange={(e) => setTargetMinutes(Number(e.target.value))}
                    style={{ flex: 1 }}
                  />
                  <button
                    type="button"
                    className="btn btn-sm btn-det"
                    disabled={remixBusy}
                    onClick={() =>
                      void runManualRemix(
                        { operation: 'rescale', target_minutes: targetMinutes },
                        `Escalar a ${targetMinutes} min`
                      )
                    }
                  >
                    Escalar
                  </button>
                </div>
              </div>

              <div className="field">
                <label htmlFor="remix-key">Transponer tonalidad</label>
                <div className="row">
                  <select
                    id="remix-key"
                    className="select"
                    value={selectedKey}
                    onChange={(e) => setSelectedKey(e.target.value)}
                    style={{ flex: 1 }}
                  >
                    {KEYS.map((k) => (
                      <option key={k} value={k}>
                        {formatKeyName(k, noteNaming)}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={remixBusy}
                    onClick={() =>
                      void runManualRemix(
                        { operation: 'transpose', key: selectedKey },
                        `Transponer a ${formatKeyName(selectedKey, noteNaming)}`
                      )
                    }
                  >
                    Aplicar
                  </button>
                </div>
              </div>

              <div className="field">
                <label htmlFor="remix-profile">Perfil de tempo</label>
                <div className="row">
                  <select
                    id="remix-profile"
                    className="select"
                    value={selectedProfile}
                    onChange={(e) => setSelectedProfile(e.target.value as TempoProfile)}
                    style={{ flex: 1 }}
                  >
                    {Object.entries(TEMPO_PROFILE_LABELS).map(([k, lbl]) => (
                      <option key={k} value={k}>
                        {lbl}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={remixBusy}
                    onClick={() =>
                      void runManualRemix(
                        { operation: 'tempo_profile', tempo_profile: selectedProfile },
                        `Perfil ${selectedProfile}`
                      )
                    }
                  >
                    Aplicar
                  </button>
                </div>
              </div>

              <div className="field">
                <label htmlFor="remix-tuning">Afinación</label>
                <div className="row">
                  <select
                    id="remix-tuning"
                    className="select"
                    value={selectedTuning}
                    onChange={(e) => setSelectedTuning(e.target.value as TuningName)}
                    style={{ flex: 1 }}
                  >
                    {Object.entries(TUNING_LABELS).map(([k, lbl]) => (
                      <option key={k} value={k}>
                        {lbl}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={remixBusy}
                    onClick={() =>
                      void runManualRemix(
                        { operation: 'tuning', tuning: selectedTuning },
                        `Afinación ${selectedTuning}`
                      )
                    }
                  >
                    Aplicar
                  </button>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* RIGHT: AI Proposal & Human-in-the-Loop Diff Panel */}
        <section className="card stack" aria-label="Panel Propuesta de IA con Diff">
          <div className="card-header">
            <h2 className="card-title" style={{ color: 'var(--ai-orange-ink)' }}>
              <Sparkles size={18} aria-hidden="true" />
              PROPUESTO POR IA (Human-in-the-Loop)
            </h2>
            <div className="row">
              <button
                type="button"
                className={`btn btn-sm ${aiMode === 'edit' ? 'btn-ai' : ''}`}
                onClick={() => setAiMode('edit')}
              >
                Editar actual (Diff)
              </button>
              <button
                type="button"
                className={`btn btn-sm ${aiMode === 'generate' ? 'btn-ai' : ''}`}
                onClick={() => setAiMode('generate')}
              >
                Generar nueva
              </button>
            </div>
          </div>

          <div className="callout ai">
            <strong>{UX_COPY.humanInTheLoop}</strong>
            <div style={{ fontSize: '0.82rem', marginTop: '0.2rem' }}>
              La IA nunca guarda cambios sola ni inventa BPM/trastes: cada propuesta pasa por el motor determinístico I1–I15.
            </div>
          </div>

          {/* Prompt Input */}
          <div className="field">
            <label htmlFor="ai-prompt-input">
              {aiMode === 'edit'
                ? 'Pedile un cambio en lenguaje natural sobre esta rutina'
                : 'Describí qué rutina nueva querés generar'}
            </label>
            <div className="row" style={{ marginBottom: '0.25rem' }}>
              {QUICK_PROMPTS.map((qp) => (
                <button
                  key={qp}
                  type="button"
                  className="btn btn-sm"
                  onClick={() => setPrompt(qp)}
                >
                  {qp}
                </button>
              ))}
            </div>
            <textarea
              id="ai-prompt-input"
              className="textarea"
              placeholder="Ej.: hacela de 45 min y sumá más legato sin tocar el sweep"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              maxLength={600}
            />
          </div>

          <div className="row-between">
            <span style={{ fontSize: '0.82rem', color: 'var(--muted)' }}>
              Cuota IA: <strong className="mono">{remainingQuota} de {user.ai_quota_limit}</strong> pedidos este mes · los fallidos o cancelados no cuentan
            </span>
            <div className="row">
              <button
                type="button"
                className="btn btn-sm"
                disabled={Boolean(activeJobId)}
                onClick={() => void handleSubmitAiPrompt('template')}
              >
                Usar plantilla L2
              </button>
              <button
                type="button"
                className="btn btn-ai"
                disabled={Boolean(activeJobId)}
                data-testid="ai-submit-btn"
                onClick={() => void handleSubmitAiPrompt('auto')}
              >
                <Send size={16} aria-hidden="true" />
                {aiMode === 'edit' ? 'Proponer cambios' : 'Generar propuesta'}
              </button>
            </div>
          </div>

          {/* Live Fetch-SSE Stage Progress */}
          {activeJobId && (
            <div className="callout" role="status" aria-live="polite" data-testid="ai-sse-progress">
              <div className="row-between" style={{ marginBottom: '0.45rem' }}>
                <strong>{AI_STAGE_COPY[jobStage ?? 'queued'] ?? `Procesando (${jobStage})…`}</strong>
                <span className="mono">{jobProgress}%</span>
              </div>
              <div className="progress-track" style={{ marginBottom: '0.6rem' }}>
                <div className="progress-fill ai" style={{ width: `${Math.max(12, jobProgress)}%` }} />
              </div>
              <div className="row-between">
                <span style={{ fontSize: '0.82rem', color: 'var(--muted)' }}>
                  {slowWaitHint
                    ? 'Está tardando más de lo normal. Podés esperar o arrancar con una plantilla L2.'
                    : 'Stream SSE seguro (token en header Authorization, nunca en URL).'}
                </span>
                <button type="button" className="btn btn-sm" onClick={() => void handleCancelJob()}>
                  <XCircle size={14} aria-hidden="true" />
                  Cancelar (sin cargo)
                </button>
              </div>
            </div>
          )}

          {aiError && (
            <div className="callout warn" role="alert">
              {aiError}
            </div>
          )}

          {/* Colorblind-Safe Diff Review Panel (+ - ~ =) */}
          {completedJob && diffRows.length > 0 && (
            <div className="stack" data-testid="ai-diff-panel">
              <ProviderSourceBadge
                source={completedJob.source}
                modelKey={completedJob.model_key}
                degraded={completedJob.degraded}
                latencyMs={completedJob.latency_ms}
                tokensIn={completedJob.tokens_in}
                tokensOut={completedJob.tokens_out}
              />

              {typeof completedJob.result?.rationale === 'string' && (
                <div className="callout ai">
                  <strong>Por qué:</strong> {completedJob.result.rationale}
                </div>
              )}

              <div className="stack" style={{ gap: '0.45rem' }}>
                {diffRows.map((row) => {
                  const symCls =
                    row.symbol === '+'
                      ? 'add'
                      : row.symbol === '-'
                        ? 'remove'
                        : row.symbol === '~'
                          ? 'modify'
                          : 'same';
                  return (
                    <label key={row.id} className="diff-row" style={{ cursor: row.locked ? 'default' : 'pointer' }}>
                      <input
                        type="checkbox"
                        checked={row.checked}
                        disabled={row.locked}
                        onChange={(e) =>
                          setDiffRows((prev) =>
                            prev.map((item) =>
                              item.id === row.id ? { ...item, checked: e.target.checked } : item
                            )
                          )
                        }
                        style={{ width: 20, height: 20, marginTop: 2 }}
                      />
                      <span className={`diff-symbol ${symCls}`} aria-label={`Cambio tipo ${row.symbol}`}>
                        {row.symbol}
                      </span>
                      <div style={{ flex: 1 }}>
                        <strong>{row.label}</strong>
                        {row.detail && (
                          <div style={{ fontSize: '0.82rem', color: 'var(--muted)' }}>{row.detail}</div>
                        )}
                      </div>
                    </label>
                  );
                })}
              </div>

              <div className="row">
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={applyingDiff}
                  data-testid="ai-apply-diff-btn"
                  onClick={() => void handleApplyDiff()}
                >
                  {applyingDiff ? 'Aplicando y generando MEI…' : 'Aplicar selección'}
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setCompletedJob(null);
                    setDiffRows([]);
                  }}
                >
                  Descartar
                </button>
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
