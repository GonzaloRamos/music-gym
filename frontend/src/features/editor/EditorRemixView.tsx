/**
 * Music Gym — Routine Editor, Full Round CRUD (H10), Manual Adjustments & Routine Assistant (H9)
 */

import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  Copy,
  Lock,
  Pencil,
  Play,
  Plus,
  Send,
  Sliders,
  Sparkles,
  Trash2,
  Undo2,
  Unlock,
  XCircle,
} from 'lucide-react';
import { apiClient, ApiError } from '../../api/client';
import { RulesSeal } from '../../components/StatusBadges';
import { validateRoundsPreview } from '../../engine';
import {
  AI_STAGE_COPY,
  formatKeyName,
  formatMinutes,
  PHASE_LABELS,
  PHASE_SHORT_LABELS,
  TECHNIQUE_LABELS,
  TEMPO_PROFILE_LABELS,
  TUNING_LABELS,
  UX_COPY,
} from '../../i18n/esAR';
import { useApp } from '../../state/AppContext';
import type {
  ExerciseItem,
  InvariantViolation,
  JobAccepted,
  JobStatus,
  ManifestRound,
  PhaseType,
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
        detail = 'Agregado en la propuesta';
      } else if (op.op === 'remove') {
        symbol = '-';
        label = `Quitar R${op.slot ?? '?'} ${targetRound?.label ?? ''}`;
        detail = targetRound ? `${Math.round(targetRound.duration_s / 60)}' → 0'` : '';
      } else if (op.op === 'set_total') {
        symbol = '~';
        label = `Ajustar duración total a ${op.total_minutes ?? 30} min`;
        detail = 'Recalculado manteniendo proporciones de fases';
      } else if (op.op === 'set_key') {
        symbol = '~';
        label = `Transponer tonalidad a ${op.key ?? 'A'}`;
        detail = 'Digitación optimizada para tu instrumento';
      } else if (op.op === 'set_tempo_profile') {
        symbol = '~';
        label = `Cambiar perfil de intensidad a ${op.tempo_profile ?? 'estándar'}`;
      } else {
        symbol = '~';
        label = `Ajustar R${op.slot ?? '?'} ${targetRound?.label ?? ''}`;
        detail = 'Ajuste sugerido';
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
      detail: 'Equilibrado según tu perfil',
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
    routines,
    activeRoutine,
    noteNaming,
    backendConnected,
    isOnline,
    selectRoutine,
    setActiveRoutineDirect,
    refreshRoutines,
    setView,
  } = useApp();

  const [previousSnapshot, setPreviousSnapshot] = useState<RoutineDetail | null>(null);
  const [serverViolations, setServerViolations] = useState<InvariantViolation[]>([]);
  const [coverageDebt, setCoverageDebt] = useState<string[]>([]);
  const [remixBusy, setRemixBusy] = useState<boolean>(false);
  const [remixFeedback, setRemixFeedback] = useState<string | null>(null);

  // Manual global adjustments
  const [targetMinutes, setTargetMinutes] = useState<number>(
    Math.round(activeRoutine.manifest.total_duration_s / 60)
  );
  const [selectedKey, setSelectedKey] = useState<string>(activeRoutine.manifest.key);
  const [selectedProfile, setSelectedProfile] = useState<TempoProfile>('standard');
  const [selectedTuning, setSelectedTuning] = useState<TuningName>(
    activeRoutine.manifest.instrument.tuning_name
  );
  const [catalog, setCatalog] = useState<ExerciseItem[]>([]);

  // H10 Add Round inline form state
  const [showAddForm, setShowAddForm] = useState<boolean>(false);
  const [addPhase, setAddPhase] = useState<PhaseType>('core');
  const [addSearch, setAddSearch] = useState<string>('');
  const [addExerciseId, setAddExerciseId] = useState<string>('');
  const [addDurationMin, setAddDurationMin] = useState<number>(3);
  const [addKey, setAddKey] = useState<string>(activeRoutine.manifest.key);
  const [addTempoProfile, setAddTempoProfile] = useState<TempoProfile>('standard');
  const [addLabel, setAddLabel] = useState<string>('');

  // H10 Edit Round inline drawer state
  const [editingSlot, setEditingSlot] = useState<number | null>(null);
  const [editLabel, setEditLabel] = useState<string>('');
  const [editExerciseId, setEditExerciseId] = useState<string>('');
  const [editPhase, setEditPhase] = useState<PhaseType>('core');
  const [editDurationMin, setEditDurationMin] = useState<number>(3);
  const [editKey, setEditKey] = useState<string>(activeRoutine.manifest.key);
  const [editTempoProfile, setEditTempoProfile] = useState<TempoProfile>('standard');

  // Routine Assistant & SSE State
  const [prompt, setPrompt] = useState<string>('');
  const [assistantMode, setAssistantMode] = useState<'edit' | 'generate'>('edit');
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
    setAddKey(activeRoutine.manifest.key);
  }, [activeRoutine]);

  useEffect(() => {
    if (!backendConnected) return;
    void apiClient
      .listExercises({ instrument: activeRoutine.manifest.instrument.type })
      .then((res) => {
        setCatalog(res.items);
        if (res.items.length > 0 && !addExerciseId) {
          setAddExerciseId(res.items[0].id);
        }
      })
      .catch(() => undefined);
  }, [backendConnected, activeRoutine.manifest.instrument.type, addExerciseId]);

  useEffect(() => {
    return () => {
      sseAbortRef.current?.abort();
    };
  }, []);

  const filteredAddCatalog = useMemo(() => {
    const q = addSearch.trim().toLowerCase();
    return catalog.filter((ex) => {
      if (!q) return true;
      return (
        ex.label.toLowerCase().includes(q) ||
        TECHNIQUE_LABELS[ex.technique].toLowerCase().includes(q)
      );
    });
  }, [catalog, addSearch]);

  const liveViolations = useMemo(() => {
    if (serverViolations.length > 0) return serverViolations;
    return validateRoundsPreview(
      activeRoutine.manifest.rounds,
      activeRoutine.manifest.total_duration_s,
      profile.pain_restricted
    );
  }, [activeRoutine.manifest, profile.pain_restricted, serverViolations]);

  const phaseCounts = useMemo(() => {
    const counts: Record<PhaseType, number> = { warmup: 0, core: 0, cooldown: 0 };
    for (const r of activeRoutine.manifest.rounds) {
      counts[r.phase] += 1;
    }
    return counts;
  }, [activeRoutine.manifest.rounds]);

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
        setRemixFeedback('Conectate para regenerar la partitura con este cambio.');
      }
      setRemixBusy(false);
      return;
    }

    try {
      const res = await apiClient.remixRoutine(
        activeRoutine.id,
        { ...payload, commit: true },
        activeRoutine.etag
      );
      setServerViolations(res.violations ?? []);
      setCoverageDebt(res.coverage_debt ?? []);
      if (res.routine) {
        setPreviousSnapshot(snapshot);
        setActiveRoutineDirect(res.routine);
        setRemixFeedback(`${label} aplicado · versión ${res.routine.version} lista.`);
      }
    } catch (err) {
      if (err instanceof ApiError && err.problem?.violations?.length) {
        setServerViolations(err.problem.violations);
      }
      setRemixFeedback(err instanceof Error ? err.message : 'No se pudo aplicar el cambio.');
    } finally {
      setRemixBusy(false);
    }
  };

  const openEditDrawer = (round: ManifestRound) => {
    setEditingSlot(round.slot);
    setEditLabel(round.label);
    setEditPhase(round.phase);
    setEditDurationMin(Math.max(1, Math.min(15, Math.round(round.duration_s / 60))));
    setEditKey(activeRoutine.manifest.key);
    setEditTempoProfile(round.phase === 'cooldown' ? 'steady' : 'standard');
    const matchingEx = catalog.find(
      (ex) => `${ex.template_id}@${ex.version}` === round.template_ref || ex.technique === round.technique
    );
    setEditExerciseId(matchingEx?.id ?? '');
  };

  const handleSaveAddRound = async (e: React.FormEvent) => {
    e.preventDefault();
    const chosenId = addExerciseId || filteredAddCatalog[0]?.id;
    if (!chosenId) {
      setRemixFeedback('Elegí un ejercicio del catálogo para agregar.');
      return;
    }
    await runManualRemix(
      {
        operation: 'add_round',
        phase: addPhase,
        exercise_id: chosenId,
        duration_s: addDurationMin * 60,
        key: addKey,
        tempo_profile: addTempoProfile,
        label: addLabel.trim() || null,
      },
      'Nuevo round agregado'
    );
    setShowAddForm(false);
    setAddLabel('');
  };

  const handleSaveEditRound = async (e: React.FormEvent, slot: number) => {
    e.preventDefault();
    await runManualRemix(
      {
        operation: 'edit_round',
        slot,
        label: editLabel.trim() || null,
        exercise_id: editExerciseId || null,
        phase: editPhase,
        duration_s: editDurationMin * 60,
        key: editKey,
        tempo_profile: editTempoProfile,
      },
      `Round R${slot} actualizado`
    );
    setEditingSlot(null);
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
        setDiffRows(buildDiffRowsFromJob(status, activeRoutine));
      } else if (status.status === 'failed') {
        setAiError('No pudimos armar esa propuesta; podés usar «Restablecer rutina base» o editar los rounds a mano.');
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
            if (
              ev.event === 'completed' ||
              ev.event === 'degraded' ||
              data.status === 'succeeded' ||
              data.status === 'degraded'
            ) {
              void apiClient.getJob(accepted.job_id).then(finalizeFromStatus);
              controller.abort();
            } else if (ev.event === 'error' || data.status === 'failed' || data.status === 'cancelled') {
              void apiClient.getJob(accepted.job_id).then(finalizeFromStatus);
              controller.abort();
            }
          } catch {
            // ignore keepalive frame
          }
        },
        controller.signal
      );

      const latest = await apiClient.getJob(accepted.job_id);
      if (latest.status !== 'queued' && latest.status !== 'running') {
        finalizeFromStatus(latest);
      } else {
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
          setAiError('Se interrumpió la conexión de progreso. Podés reintentar o editar manualmente.');
        }
      }
    }
  };

  const handleSubmitPrompt = async (strategy: 'auto' | 'template' = 'auto') => {
    const cleanPrompt = prompt.trim();
    if (cleanPrompt.length < 3 && strategy === 'auto') {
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
      if (assistantMode === 'edit' && strategy === 'auto') {
        const accepted = await apiClient.proposeEdit(activeRoutine.id, cleanPrompt);
        await trackJobViaSse(accepted);
      } else {
        const resp = await apiClient.generateRoutine({
          prompt: cleanPrompt || 'Rutina equilibrada según mi perfil',
          instrument: activeRoutine.manifest.instrument.type,
          tuning: activeRoutine.manifest.instrument.tuning_name,
          strategy,
          locale: 'es-AR',
        });
        if ('job_id' in resp) {
          await trackJobViaSse(resp);
        } else {
          setPreviousSnapshot(activeRoutine);
          setActiveRoutineDirect(resp);
          setRemixFeedback(
            strategy === 'template'
              ? 'Rutina base restablecida según tu perfil (sin descontar cuota).'
              : 'Nueva rutina preparada según tu perfil.'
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
      const generatedRoutine = completedJob.result?.routine as RoutineDetail | undefined;
      if (assistantMode === 'generate' && generatedRoutine?.id) {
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
          rationale: String(completedJob.result?.rationale ?? 'Cambios aceptados'),
          accepted_ops: acceptedOps,
        },
        activeRoutine.etag
      );
      setPreviousSnapshot(activeRoutine);
      setActiveRoutineDirect(updated);
      setCompletedJob(null);
      setDiffRows([]);
      setRemixFeedback(`Listo. Guardamos v${updated.version} y conservamos la anterior para Deshacer.`);
      void refreshRoutines();
    } catch (err) {
      setAiError(err instanceof Error ? err.message : 'No se pudieron aplicar los cambios.');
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
  const remainingQuota = user ? Math.max(0, user.ai_quota_limit - user.ai_quota_used) : 0;

  return (
    <div className="stack">
      {/* Header Bar */}
      <div className="card" style={{ padding: '0.85rem 1.15rem' }}>
        <div className="row-between">
          <div>
            <div className="row" style={{ gap: '0.6rem' }}>
              <h1 className="card-title" style={{ fontSize: '1.2rem' }}>
                <Sliders size={20} aria-hidden="true" />
                Editor
              </h1>
              <select
                className="select"
                aria-label="Cambiar rutina en el editor"
                data-testid="editor-routine-switcher"
                value={activeRoutine.id}
                disabled={remixBusy}
                style={{ minHeight: 36, padding: '0.25rem 0.65rem', fontWeight: 700 }}
                onChange={(e) => {
                  setEditingSlot(null);
                  setShowAddForm(false);
                  void selectRoutine(e.target.value);
                }}
              >
                {routines.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.title} · v{r.version} ({Math.round(r.total_seconds / 60)} min)
                  </option>
                ))}
              </select>
            </div>
            <p style={{ margin: '0.25rem 0 0', fontSize: '0.84rem', color: 'var(--muted)' }}>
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
                  'Copia guardada'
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

      {/* Routine Balance Status */}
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
          Técnicas pausadas al acortar la sesión: <strong>{coverageDebt.join(', ')}</strong> (las priorizamos en tu próxima sesión).
        </div>
      )}

      {/* Split Workspace */}
      <div className="grid-split">
        {/* LEFT: Current Routine Timeline + H10 Full Round CRUD + Manual Adjustments */}
        <section className="card stack" aria-label="Rutina actual y ajustes manuales">
          <div className="card-header">
            <h2 className="card-title">RUTINA ACTUAL</h2>
            <div className="row">
              <span className="badge badge-petrol mono">
                {formatMinutes(activeRoutine.manifest.total_duration_s)} · Tono{' '}
                {formatKeyName(activeRoutine.manifest.key, noteNaming)}
              </span>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                data-testid="add-round-toggle-btn"
                onClick={() => {
                  setShowAddForm((v) => !v);
                  setEditingSlot(null);
                }}
              >
                <Plus size={15} aria-hidden="true" />
                Agregar round
              </button>
            </div>
          </div>

          {/* H10 Inline Add Round Form */}
          {showAddForm && (
            <form
              onSubmit={(e) => void handleSaveAddRound(e)}
              className="callout stack"
              data-testid="add-round-form"
            >
              <div className="row-between">
                <strong>Nuevo round en tu rutina</strong>
                <button type="button" className="btn btn-sm" onClick={() => setShowAddForm(false)}>
                  Cancelar
                </button>
              </div>

              <div className="grid-2">
                <div className="field">
                  <label htmlFor="add-phase">Fase</label>
                  <select
                    id="add-phase"
                    className="select"
                    value={addPhase}
                    onChange={(e) => setAddPhase(e.target.value as PhaseType)}
                  >
                    <option value="warmup">{PHASE_LABELS.warmup}</option>
                    <option value="core">{PHASE_LABELS.core}</option>
                    <option value="cooldown">{PHASE_LABELS.cooldown}</option>
                  </select>
                </div>

                <div className="field">
                  <label htmlFor="add-dur">Duración ({addDurationMin} min)</label>
                  <input
                    id="add-dur"
                    type="number"
                    className="input mono"
                    min={1}
                    max={15}
                    value={addDurationMin}
                    onChange={(e) => setAddDurationMin(Math.max(1, Math.min(15, Number(e.target.value) || 1)))}
                  />
                </div>
              </div>

              <div className="field">
                <label htmlFor="add-search">Buscar ejercicio del catálogo</label>
                <input
                  id="add-search"
                  type="text"
                  className="input"
                  placeholder="Filtrar por nombre o técnica (ej. legato, sweep, cromático)…"
                  value={addSearch}
                  onChange={(e) => setAddSearch(e.target.value)}
                />
              </div>

              <div className="field">
                <label htmlFor="add-exercise">Ejercicio</label>
                <select
                  id="add-exercise"
                  className="select"
                  value={addExerciseId}
                  onChange={(e) => setAddExerciseId(e.target.value)}
                >
                  {filteredAddCatalog.map((ex) => (
                    <option key={ex.id} value={ex.id}>
                      {ex.label} ({TECHNIQUE_LABELS[ex.technique]})
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid-2">
                <div className="field">
                  <label htmlFor="add-key">Tonalidad</label>
                  <select
                    id="add-key"
                    className="select"
                    value={addKey}
                    onChange={(e) => setAddKey(e.target.value)}
                  >
                    {KEYS.map((k) => (
                      <option key={k} value={k}>
                        {formatKeyName(k, noteNaming)}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="field">
                  <label htmlFor="add-profile">Perfil de intensidad</label>
                  <select
                    id="add-profile"
                    className="select"
                    value={addTempoProfile}
                    onChange={(e) => setAddTempoProfile(e.target.value as TempoProfile)}
                  >
                    {Object.entries(TEMPO_PROFILE_LABELS).map(([k, lbl]) => (
                      <option key={k} value={k}>
                        {lbl}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="field">
                <label htmlFor="add-label">Nombre personalizado (opcional)</label>
                <input
                  id="add-label"
                  type="text"
                  className="input"
                  maxLength={60}
                  placeholder="Dejalo vacío para usar el nombre del ejercicio"
                  value={addLabel}
                  onChange={(e) => setAddLabel(e.target.value)}
                />
              </div>

              <div className="row" style={{ justifyContent: 'flex-end' }}>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={remixBusy || filteredAddCatalog.length === 0}
                  data-testid="add-round-submit-btn"
                >
                  <Plus size={15} aria-hidden="true" />
                  Sumar a la rutina
                </button>
              </div>
            </form>
          )}

          {/* Rounds List with Accessible Reorder + Edit + Delete */}
          <div className="stack" style={{ gap: '0.55rem' }}>
            {rounds.map((r, idx) => {
              const samePhaseUp = idx > 0 && rounds[idx - 1].phase === r.phase;
              const samePhaseDown = idx < rounds.length - 1 && rounds[idx + 1].phase === r.phase;
              const topBpm = Math.max(...r.passes.map((p) => p.bpm));
              const isOnlyInPhase = phaseCounts[r.phase] <= 1;
              const cannotRemove = r.locked || isOnlyInPhase;
              const removeTitle = r.locked
                ? 'Desbloqueá este round antes de eliminarlo'
                : isOnlyInPhase
                  ? `Cada rutina necesita al menos un round de ${PHASE_LABELS[r.phase].toLowerCase()}`
                  : `Eliminar round ${r.slot}`;

              return (
                <div
                  key={r.round_id}
                  style={{
                    padding: '0.65rem 0.75rem',
                    borderRadius: 'var(--radius-md)',
                    border: editingSlot === r.slot ? '2px solid var(--petrol)' : '1px solid var(--line)',
                    background: 'var(--surface-elevated)',
                  }}
                >
                  <div className="row-between">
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
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={r.locked || remixBusy}
                        title={r.locked ? 'Desbloqueá este round para editarlo' : `Editar round ${r.slot}`}
                        data-testid={`edit-round-${r.slot}`}
                        onClick={() =>
                          editingSlot === r.slot ? setEditingSlot(null) : openEditDrawer(r)
                        }
                      >
                        <Pencil size={14} aria-hidden="true" />
                        <span>Editar</span>
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={cannotRemove || remixBusy}
                        title={removeTitle}
                        aria-label={removeTitle}
                        data-testid={`remove-round-${r.slot}`}
                        onClick={() =>
                          void runManualRemix(
                            { operation: 'remove_round', slot: r.slot },
                            `Round R${r.slot} eliminado`
                          )
                        }
                      >
                        <Trash2 size={14} aria-hidden="true" />
                      </button>
                    </div>
                  </div>

                  {/* H10 Inline Edit Drawer */}
                  {editingSlot === r.slot && (
                    <form
                      onSubmit={(e) => void handleSaveEditRound(e, r.slot)}
                      className="stack"
                      style={{
                        marginTop: '0.75rem',
                        paddingTop: '0.75rem',
                        borderTop: '1px solid var(--line)',
                      }}
                      data-testid={`edit-round-form-${r.slot}`}
                    >
                      <div className="grid-2">
                        <div className="field">
                          <label htmlFor={`edit-label-${r.slot}`}>Nombre del round</label>
                          <input
                            id={`edit-label-${r.slot}`}
                            type="text"
                            className="input"
                            maxLength={60}
                            value={editLabel}
                            onChange={(e) => setEditLabel(e.target.value)}
                          />
                        </div>

                        <div className="field">
                          <label htmlFor={`edit-dur-${r.slot}`}>Duración ({editDurationMin} min)</label>
                          <input
                            id={`edit-dur-${r.slot}`}
                            type="number"
                            className="input mono"
                            min={1}
                            max={15}
                            value={editDurationMin}
                            onChange={(e) =>
                              setEditDurationMin(Math.max(1, Math.min(15, Number(e.target.value) || 1)))
                            }
                          />
                        </div>

                        <div className="field">
                          <label htmlFor={`edit-phase-${r.slot}`}>Fase</label>
                          <select
                            id={`edit-phase-${r.slot}`}
                            className="select"
                            value={editPhase}
                            onChange={(e) => setEditPhase(e.target.value as PhaseType)}
                          >
                            <option value="warmup">{PHASE_LABELS.warmup}</option>
                            <option value="core">{PHASE_LABELS.core}</option>
                            <option value="cooldown">{PHASE_LABELS.cooldown}</option>
                          </select>
                        </div>

                        <div className="field">
                          <label htmlFor={`edit-key-${r.slot}`}>Tonalidad</label>
                          <select
                            id={`edit-key-${r.slot}`}
                            className="select"
                            value={editKey}
                            onChange={(e) => setEditKey(e.target.value)}
                          >
                            {KEYS.map((k) => (
                              <option key={k} value={k}>
                                {formatKeyName(k, noteNaming)}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>

                      <div className="grid-2">
                        {catalog.length > 0 && (
                          <div className="field">
                            <label htmlFor={`edit-ex-${r.slot}`}>Cambiar ejercicio</label>
                            <select
                              id={`edit-ex-${r.slot}`}
                              className="select"
                              value={editExerciseId}
                              onChange={(e) => setEditExerciseId(e.target.value)}
                            >
                              <option value="">Mantener ejercicio actual</option>
                              {catalog.map((ex) => (
                                <option key={ex.id} value={ex.id}>
                                  {ex.label} ({TECHNIQUE_LABELS[ex.technique]})
                                </option>
                              ))}
                            </select>
                          </div>
                        )}

                        <div className="field">
                          <label htmlFor={`edit-prof-${r.slot}`}>Perfil de intensidad</label>
                          <select
                            id={`edit-prof-${r.slot}`}
                            className="select"
                            value={editTempoProfile}
                            onChange={(e) => setEditTempoProfile(e.target.value as TempoProfile)}
                          >
                            {Object.entries(TEMPO_PROFILE_LABELS).map(([k, lbl]) => (
                              <option key={k} value={k}>
                                {lbl}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>

                      <div className="row" style={{ justifyContent: 'flex-end' }}>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => setEditingSlot(null)}
                        >
                          Cancelar
                        </button>
                        <button
                          type="submit"
                          className="btn btn-sm btn-primary"
                          disabled={remixBusy}
                          data-testid={`save-round-${r.slot}`}
                        >
                          Guardar cambios
                        </button>
                      </div>
                    </form>
                  )}
                </div>
              );
            })}
          </div>

          {/* Global Manual Adjustments */}
          <div style={{ paddingTop: '0.75rem', borderTop: '1px solid var(--line)' }} className="stack">
            <div className="section-label">AJUSTES MANUALES</div>

            <div className="grid-2">
              <div className="field">
                <label htmlFor="remix-mins">Duración total ({targetMinutes} min)</label>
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
                        `Duración ajustada a ${targetMinutes} min`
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
                        `Transpuesta a ${formatKeyName(selectedKey, noteNaming)}`
                      )
                    }
                  >
                    Aplicar
                  </button>
                </div>
              </div>

              <div className="field">
                <label htmlFor="remix-profile">Perfil de intensidad</label>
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
                        `Perfil ${TEMPO_PROFILE_LABELS[selectedProfile]}`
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
                        `Afinación actualizada`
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

        {/* RIGHT: Routine Assistant (clean commercial copy, zero meta-jargon) */}
        <section className="card stack" aria-label="Asistente de rutinas">
          <div className="card-header">
            <h2 className="card-title" style={{ color: 'var(--ai-orange-ink)' }}>
              <Sparkles size={18} aria-hidden="true" />
              Asistente de rutinas
            </h2>
            <div className="row">
              <button
                type="button"
                className={`btn btn-sm ${assistantMode === 'edit' ? 'btn-ai' : ''}`}
                onClick={() => setAssistantMode('edit')}
              >
                Ajustar actual
              </button>
              <button
                type="button"
                className={`btn btn-sm ${assistantMode === 'generate' ? 'btn-ai' : ''}`}
                onClick={() => setAssistantMode('generate')}
              >
                Crear nueva
              </button>
            </div>
          </div>

          <div className="callout ai">
            <strong>Describí qué querés cambiar y revisá la propuesta antes de aplicarla</strong>
            <div style={{ fontSize: '0.82rem', marginTop: '0.2rem' }}>
              Podés aceptar todo, elegir solo algunos cambios o deshacer en cualquier momento.
            </div>
          </div>

          <div className="field">
            <label htmlFor="ai-prompt-input">
              {assistantMode === 'edit'
                ? 'Pedile un cambio sobre esta rutina'
                : 'Describí qué rutina nueva querés armar'}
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
              Consultas disponibles este mes: <strong className="mono">{remainingQuota} de {user?.ai_quota_limit ?? 0}</strong> · las canceladas no se descuentan
            </span>
            <div className="row">
              <button
                type="button"
                className="btn btn-sm"
                disabled={Boolean(activeJobId)}
                onClick={() => void handleSubmitPrompt('template')}
              >
                Restablecer rutina base
              </button>
              <button
                type="button"
                className="btn btn-ai"
                disabled={Boolean(activeJobId)}
                data-testid="ai-submit-btn"
                onClick={() => void handleSubmitPrompt('auto')}
              >
                <Send size={16} aria-hidden="true" />
                {assistantMode === 'edit' ? 'Proponer cambios' : 'Armar propuesta'}
              </button>
            </div>
          </div>

          {/* Live Stage Progress */}
          {activeJobId && (
            <div className="callout" role="status" aria-live="polite" data-testid="ai-sse-progress">
              <div className="row-between" style={{ marginBottom: '0.45rem' }}>
                <strong>{AI_STAGE_COPY[jobStage ?? 'queued'] ?? 'Preparando propuesta…'}</strong>
                <span className="mono">{jobProgress}%</span>
              </div>
              <div className="progress-track" style={{ marginBottom: '0.6rem' }}>
                <div className="progress-fill ai" style={{ width: `${Math.max(12, jobProgress)}%` }} />
              </div>
              <div className="row-between">
                <span style={{ fontSize: '0.82rem', color: 'var(--muted)' }}>
                  {slowWaitHint
                    ? 'Está tardando un poco más de lo normal. Podés esperar o restablecer una rutina base.'
                    : 'Calculando tempos y digitaciones sobre tu perfil…'}
                </span>
                <button type="button" className="btn btn-sm" onClick={() => void handleCancelJob()}>
                  <XCircle size={14} aria-hidden="true" />
                  Cancelar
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
                    <label
                      key={row.id}
                      className="diff-row"
                      style={{ cursor: row.locked ? 'default' : 'pointer' }}
                    >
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
                  {applyingDiff ? 'Aplicando cambios…' : 'Aplicar selección'}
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
