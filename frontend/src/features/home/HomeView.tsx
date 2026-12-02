import React, { useEffect, useState } from 'react';
import {
  CalendarCheck2,
  Compass,
  Play,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Sparkles,
  Volume2,
} from 'lucide-react';
import { apiClient } from '../../api/client';
import { OFFLINE_PROGRESS_SUMMARY } from '../../api/demoFallback';
import {
  formatKeyName,
  formatMinutes,
  formatNotasPorSegundo,
  INSTRUMENT_LABELS,
  PHASE_SHORT_LABELS,
  TECHNIQUE_LABELS,
  TUNING_LABELS,
  UX_COPY,
} from '../../i18n/esAR';
import { useApp } from '../../state/AppContext';
import type { AssignmentItem, ProgressSummary } from '../../types/api';

export const HomeView: React.FC = () => {
  const {
    user,
    profile,
    routines,
    activeRoutine,
    noteNaming,
    backendConnected,
    selectRoutine,
    setView,
  } = useApp();

  const [progress, setProgress] = useState<ProgressSummary>(OFFLINE_PROGRESS_SUMMARY);
  const [assignments, setAssignments] = useState<AssignmentItem[]>([]);
  const [switchingId, setSwitchingId] = useState<string | null>(null);

  useEffect(() => {
    if (!backendConnected) return;
    let active = true;
    void Promise.all([
      apiClient.getProgressSummary().catch(() => null),
      apiClient.listAssignments().catch(() => null),
    ]).then(([prog, asg]) => {
      if (!active) return;
      if (prog) setProgress(prog);
      if (asg?.items) setAssignments(asg.items);
    });
    return () => {
      active = false;
    };
  }, [backendConnected, user.user_id]);

  const manifest = activeRoutine.manifest;
  const firstCoreRound = manifest.rounds.find((r) => r.phase === 'core') ?? manifest.rounds[0];
  const coreMaxBpm = firstCoreRound
    ? Math.max(...firstCoreRound.passes.map((p) => p.bpm))
    : 90;
  const coreMaxNps = firstCoreRound
    ? Math.max(...firstCoreRound.passes.map((p) => p.nps))
    : 5.5;

  const handleSelectRoutine = async (id: string) => {
    setSwitchingId(id);
    await selectRoutine(id);
    setSwitchingId(null);
  };

  const weeklyGoal = progress.weekly_goal || profile.weekly_goal_sessions || 3;
  const weeklyDone = progress.weekly_sessions_completed;
  const weeklyPct = Math.min(100, Math.round((weeklyDone / Math.max(1, weeklyGoal)) * 100));

  return (
    <div className="stack">
      {/* Primary Hero: «Abrí y tocá» (<= 2 taps to first click) */}
      <section className="card" aria-label="Sesión recomendada de hoy">
        <div className="row-between" style={{ alignItems: 'flex-start', gap: '1.25rem' }}>
          <div className="stack" style={{ flex: '1 1 420px', gap: '0.65rem' }}>
            <div className="row">
              <span className="badge badge-petrol">Abrí y tocá · ≤ 2 toques</span>
              <span className="badge badge-det">
                <ShieldCheck size={13} aria-hidden="true" />
                Tempos calculados sobre tu perfil
              </span>
              {assignments.length > 0 && (
                <span className="badge badge-human">Asignada por docente</span>
              )}
            </div>

            <h1 style={{ fontSize: 'clamp(1.5rem, 2.8vw, 2.15rem)', color: 'var(--petrol)' }}>
              {activeRoutine.title}
            </h1>

            <p style={{ margin: 0, color: 'var(--ink-secondary)' }}>
              {formatMinutes(manifest.total_duration_s)} · Tonalidad{' '}
              <strong>{formatKeyName(manifest.key, noteNaming)}</strong> ·{' '}
              {INSTRUMENT_LABELS[manifest.instrument.type]} ({TUNING_LABELS[manifest.instrument.tuning_name]}) ·{' '}
              {manifest.rounds.length} rounds precargados con partitura MEI + tablatura.
            </p>

            {/* Phase strip preview */}
            <div className="atril-phase-bar" aria-label="Proporción de fases de la sesión">
              <div
                className="atril-phase-seg warmup"
                style={{ width: `${Math.max(16, manifest.phase_breakdown.warmup_pct)}%` }}
              >
                {PHASE_SHORT_LABELS.warmup} {Math.round(manifest.phase_breakdown.warmup_s / 60)}&apos;
              </div>
              <div
                className="atril-phase-seg core"
                style={{ width: `${Math.max(40, manifest.phase_breakdown.core_pct)}%` }}
              >
                {PHASE_SHORT_LABELS.core} {Math.round(manifest.phase_breakdown.core_s / 60)}&apos;
              </div>
              <div
                className="atril-phase-seg cooldown"
                style={{ width: `${Math.max(12, manifest.phase_breakdown.cooldown_pct)}%` }}
              >
                {PHASE_SHORT_LABELS.cooldown} {Math.round(manifest.phase_breakdown.cooldown_s / 60)}&apos;
              </div>
            </div>

            {profile.pain_restricted && (
              <div className="callout warn" role="status">
                <strong className="row" style={{ gap: '0.4rem' }}>
                  <ShieldAlert size={16} aria-hidden="true" />
                  Cuidado de tendones activo
                </strong>
                <div style={{ marginTop: '0.25rem' }}>
                  Registramos una molestia reciente: esta sesión evita alta intensidad hasta que vuelvas a estar cómodo.
                </div>
              </div>
            )}

            <div className="row" style={{ marginTop: '0.35rem' }}>
              <button
                type="button"
                className="btn btn-primary btn-hero"
                data-testid="cta-start-session"
                onClick={() => setView('player')}
              >
                <Play size={22} aria-hidden="true" />
                <span>Empezar sesión de hoy</span>
              </button>

              <button
                type="button"
                className="btn"
                onClick={() => setView('editor')}
              >
                <Sliders size={18} aria-hidden="true" />
                <span>Editar o pedir cambio a la IA</span>
              </button>

              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => setView('onboarding')}
              >
                <Compass size={18} aria-hidden="true" />
                <span>Calibrar tempo limpio</span>
              </button>
            </div>
          </div>

          {/* Side Metric Snapshot */}
          <div
            className="card"
            style={{
              flex: '0 1 330px',
              background: 'var(--surface-elevated)',
              boxShadow: 'none',
            }}
          >
            <div className="section-label" style={{ marginBottom: '0.5rem' }}>
              RESUMEN TÉCNICO DEL DÍA
            </div>
            <div className="stack" style={{ gap: '0.55rem' }}>
              <div className="row-between">
                <span style={{ color: 'var(--muted)' }}>Foco principal</span>
                <strong>
                  {firstCoreRound ? TECHNIQUE_LABELS[firstCoreRound.technique] : 'Técnica integral'}
                </strong>
              </div>
              <div className="row-between">
                <span style={{ color: 'var(--muted)' }}>Pico de núcleo</span>
                <strong className="mono">
                  {coreMaxBpm} BPM · {formatNotasPorSegundo(coreMaxNps)}
                </strong>
              </div>
              <div className="row-between">
                <span style={{ color: 'var(--muted)' }}>Audio precargado</span>
                <span className="row" style={{ gap: '0.3rem', fontSize: '0.84rem' }}>
                  <Volume2 size={14} aria-hidden="true" />
                  Metrónomo + Synth + Pad
                </span>
              </div>
              <div className="row-between">
                <span style={{ color: 'var(--muted)' }}>Cuota IA mensual</span>
                <strong className="mono">
                  {Math.max(0, user.ai_quota_limit - user.ai_quota_used)} / {user.ai_quota_limit} pedidos
                </strong>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Non-Punitive Weekly Consistency + Monthly Wildcard */}
      <div className="grid-2">
        <section className="card" aria-label="Constancia semanal no punitiva">
          <div className="card-header">
            <h2 className="card-title">
              <CalendarCheck2 size={18} aria-hidden="true" />
              Constancia semanal (sin castigo)
            </h2>
            <span className="badge badge-det">
              {progress.consistency_weeks} semanas cumplidas
            </span>
          </div>

          <div className="row-between" style={{ marginBottom: '0.45rem' }}>
            <span>
              Esta semana: <strong className="mono">{weeklyDone} / {weeklyGoal}</strong> sesiones
            </span>
            <span className="mono" style={{ fontWeight: 700, color: 'var(--det-green)' }}>
              {weeklyPct}%
            </span>
          </div>

          <div className="progress-track" aria-hidden="true" style={{ marginBottom: '0.75rem' }}>
            <div className="progress-fill det" style={{ width: `${weeklyPct}%` }} />
          </div>

          <div className="row-between" style={{ fontSize: '0.86rem', color: 'var(--ink-secondary)' }}>
            <span>{UX_COPY.nonPunitiveConsistency}</span>
            <span className={`badge ${progress.wildcard_available ? 'badge-blue' : 'badge-petrol'}`}>
              {progress.wildcard_available
                ? 'Comodín mensual automático disponible (gratis)'
                : 'Comodín mensual usado — tu progreso sigue intacto'}
            </span>
          </div>
        </section>

        {/* Teacher Assignments or Coverage Gaps */}
        <section className="card" aria-label="Asignaciones y próximos focos">
          <div className="card-header">
            <h2 className="card-title">
              <Sparkles size={18} aria-hidden="true" />
              {assignments.length > 0 ? 'Rutinas asignadas por tu docente' : 'Cobertura técnica de la semana'}
            </h2>
          </div>

          {assignments.length > 0 ? (
            <div className="stack" style={{ gap: '0.5rem' }}>
              {assignments.slice(0, 3).map((a) => (
                <div key={a.id} className="row-between" style={{ padding: '0.4rem 0', borderBottom: '1px solid var(--line)' }}>
                  <div>
                    <strong>{a.routine_title}</strong>
                    {a.notes && <div style={{ fontSize: '0.82rem', color: 'var(--muted)' }}>{a.notes}</div>}
                  </div>
                  <span className="badge badge-human">{a.due_date ?? 'Esta semana'}</span>
                </div>
              ))}
            </div>
          ) : (
            <div className="stack" style={{ gap: '0.55rem' }}>
              {progress.missing_families.length > 0 ? (
                <>
                  <p style={{ margin: 0, fontSize: '0.9rem' }}>
                    Esta semana todavía no entrenaste:{' '}
                    <strong>
                      {progress.missing_families
                        .map((f) => TECHNIQUE_LABELS[f as keyof typeof TECHNIQUE_LABELS] ?? f)
                        .join(', ')}
                    </strong>
                    . ¿Lo sumamos en tu próxima rutina?
                  </p>
                  <div className="row">
                    <button type="button" className="btn btn-sm btn-ai" onClick={() => setView('editor')}>
                      Sumarlo con el Editor / IA
                    </button>
                    <button type="button" className="btn btn-sm" onClick={() => setView('progress')}>
                      Ver curvas de notas/s
                    </button>
                  </div>
                </>
              ) : (
                <p style={{ margin: 0, fontSize: '0.9rem', color: 'var(--det-green-ink)' }}>
                  Cubriste todas las familias técnicas principales esta semana.
                </p>
              )}
            </div>
          )}
        </section>
      </div>

      {/* Routine Catalog / Tenant Presets */}
      <section className="card" aria-label="Biblioteca de rutinas disponibles">
        <div className="card-header">
          <h2 className="card-title">Tus rutinas y presets del catálogo ({routines.length})</h2>
          <span style={{ fontSize: '0.84rem', color: 'var(--muted)' }}>
            Elegí cualquiera para cargarla en el atril o editarla
          </span>
        </div>

        <div className="grid-3">
          {routines.map((r) => {
            const isSelected = r.id === activeRoutine.id;
            return (
              <article
                key={r.id}
                className="card"
                style={{
                  padding: '0.9rem 1rem',
                  borderColor: isSelected ? 'var(--petrol)' : 'var(--line)',
                  borderWidth: isSelected ? 2 : 1,
                  background: isSelected ? 'var(--petrol-soft)' : 'var(--surface-card)',
                }}
              >
                <div className="row-between" style={{ marginBottom: '0.35rem' }}>
                  <strong style={{ fontSize: '0.95rem' }}>{r.title}</strong>
                  <span className="badge badge-petrol mono">{formatMinutes(r.total_seconds)}</span>
                </div>
                <div className="row" style={{ fontSize: '0.8rem', color: 'var(--muted)', marginBottom: '0.65rem' }}>
                  <span>{r.instrument === 'bass_4' ? 'Bajo 4c' : 'Guitarra 6c'}</span>
                  <span>·</span>
                  <span>Tono {formatKeyName(r.key, noteNaming)}</span>
                  <span>·</span>
                  <span>v{r.version}</span>
                </div>
                <div className="row">
                  <button
                    type="button"
                    className={`btn btn-sm ${isSelected ? 'btn-primary' : ''}`}
                    disabled={switchingId === r.id}
                    onClick={() => void handleSelectRoutine(r.id)}
                  >
                    {switchingId === r.id
                      ? 'Cargando…'
                      : isSelected
                        ? 'Seleccionada'
                        : 'Seleccionar'}
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    onClick={async () => {
                      await handleSelectRoutine(r.id);
                      setView('player');
                    }}
                  >
                    Tocar
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      </section>
    </div>
  );
};
