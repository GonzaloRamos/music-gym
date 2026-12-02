import React, { useEffect, useMemo, useState } from 'react';
import {
  CalendarCheck2,
  Compass,
  Play,
  ShieldAlert,
  Sliders,
  Sparkles,
} from 'lucide-react';
import { apiClient } from '../../api/client';
import { OFFLINE_PROGRESS_SUMMARY } from '../../api/demoFallback';
import {
  formatKeyName,
  formatMinutes,
  PHASE_SHORT_LABELS,
  TECHNIQUE_LABELS,
} from '../../i18n/esAR';
import { useApp } from '../../state/AppContext';
import type { AssignmentItem, ProgressSummary } from '../../types/api';

type DurationFilter = 'all' | 'short' | 'medium' | 'long';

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
  const [launchingId, setLaunchingId] = useState<string | null>(null);
  const [durationFilter, setDurationFilter] = useState<DurationFilter>('all');

  useEffect(() => {
    if (!backendConnected || !user) return;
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
  }, [backendConnected, user]);

  const manifest = activeRoutine.manifest;

  const filteredRoutines = useMemo(() => {
    return routines.filter((r) => {
      const mins = Math.round(r.total_seconds / 60);
      if (durationFilter === 'short') return mins <= 20;
      if (durationFilter === 'medium') return mins > 20 && mins <= 40;
      if (durationFilter === 'long') return mins > 40;
      return true;
    });
  }, [routines, durationFilter]);

  const handleLaunchAtril = async (routineId: string) => {
    setLaunchingId(routineId);
    if (routineId !== activeRoutine.id) {
      await selectRoutine(routineId);
    }
    setLaunchingId(null);
    setView('player');
  };

  const handleOpenEditor = async (routineId: string) => {
    setLaunchingId(routineId);
    if (routineId !== activeRoutine.id) {
      await selectRoutine(routineId);
    }
    setLaunchingId(null);
    setView('editor');
  };

  const weeklyGoal = progress.weekly_goal || profile.weekly_goal_sessions || 3;
  const weeklyDone = progress.weekly_sessions_completed;
  const weeklyPct = Math.min(100, Math.round((weeklyDone / Math.max(1, weeklyGoal)) * 100));

  return (
    <div className="stack" style={{ gap: '0.85rem' }}>
      {/* Compact Above-the-Fold Quick Launch Bar */}
      <section className="card home-hero-compact" aria-label="Acceso rápido al atril">
        <div className="home-hero-row">
          <div className="home-hero-info">
            <div className="row" style={{ gap: '0.45rem' }}>
              <h1 style={{ fontSize: '1.25rem', color: 'var(--petrol)' }}>
                Elegí tu práctica y tocá
              </h1>
              {assignments.length > 0 && (
                <span className="badge badge-human">Asignada por docente</span>
              )}
              {profile.pain_restricted && (
                <span className="badge badge-amber">
                  <ShieldAlert size={13} aria-hidden="true" />
                  Modo cuidado físico
                </span>
              )}
            </div>
            <div className="home-hero-meta">
              <span>
                Actual: <strong>{activeRoutine.title}</strong> ({formatMinutes(manifest.total_duration_s)} · Tono{' '}
                {formatKeyName(manifest.key, noteNaming)} · {PHASE_SHORT_LABELS.warmup}{' '}
                {Math.round(manifest.phase_breakdown.warmup_s / 60)}&apos; / {PHASE_SHORT_LABELS.core}{' '}
                {Math.round(manifest.phase_breakdown.core_s / 60)}&apos; / {PHASE_SHORT_LABELS.cooldown}{' '}
                {Math.round(manifest.phase_breakdown.cooldown_s / 60)}&apos;)
              </span>
            </div>
          </div>

          <div className="home-hero-controls">
            <label htmlFor="quick-routine-select" className="skip-link">
              Seleccionar rutina rápida
            </label>
            <select
              id="quick-routine-select"
              className="select"
              aria-label="Seleccionar rutina"
              value={activeRoutine.id}
              onChange={(e) => void selectRoutine(e.target.value)}
              style={{ minWidth: 220 }}
            >
              {routines.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.title} ({formatMinutes(r.total_seconds)})
                </option>
              ))}
            </select>

            <button
              type="button"
              className="btn btn-primary"
              data-testid="cta-start-session"
              onClick={() => setView('player')}
              style={{ minHeight: 44, fontWeight: 900, paddingInline: '1.25rem' }}
            >
              <Play size={18} aria-hidden="true" />
              <span>Ir al Atril</span>
            </button>

            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setView('onboarding')}
              title="Calibrar tu tempo limpio"
            >
              <Compass size={15} aria-hidden="true" />
              <span>Calibrar</span>
            </button>
          </div>
        </div>
      </section>

      {/* Above-the-Fold Routine Selector Grid (1-click «Tocar en Atril» per card!) */}
      <section className="card" aria-label="Seleccionar práctica" style={{ padding: '0.95rem 1.1rem' }}>
        <div className="row-between" style={{ marginBottom: '0.75rem' }}>
          <h2 className="card-title" style={{ fontSize: '1rem' }}>
            Tus prácticas ({filteredRoutines.length})
          </h2>

          <div className="row" role="group" aria-label="Filtrar prácticas por duración" style={{ gap: '0.35rem' }}>
            {(
              [
                { id: 'all', label: 'Todas' },
                { id: 'short', label: '≤20 min' },
                { id: 'medium', label: '30 min' },
                { id: 'long', label: '60 min' },
              ] as const
            ).map((f) => (
              <button
                key={f.id}
                type="button"
                className={`btn btn-sm ${durationFilter === f.id ? 'btn-primary' : ''}`}
                aria-pressed={durationFilter === f.id}
                onClick={() => setDurationFilter(f.id)}
              >
                {f.label}
              </button>
            ))}
          </div>
        </div>

        <div className="routine-grid-dense" data-testid="home-routine-grid">
          {filteredRoutines.map((r) => {
            const isSelected = r.id === activeRoutine.id;
            const isBusy = launchingId === r.id;
            return (
              <article
                key={r.id}
                className={`routine-card-compact ${isSelected ? 'selected' : ''}`}
                data-testid={`routine-card-${r.slug ?? r.id}`}
              >
                <div className="row-between" style={{ gap: '0.4rem' }}>
                  <strong className="routine-card-title">{r.title}</strong>
                  <span className="badge badge-petrol mono">{formatMinutes(r.total_seconds)}</span>
                </div>

                <div className="routine-card-meta">
                  <span>{r.instrument === 'bass_4' ? 'Bajo 4c' : 'Guitarra 6c'}</span>
                  <span>·</span>
                  <span>Tono {formatKeyName(r.key, noteNaming)}</span>
                  <span>·</span>
                  <span>v{r.version}</span>
                </div>

                <div className="row" style={{ gap: '0.4rem', marginTop: 'auto' }}>
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    style={{ flex: 1 }}
                    disabled={isBusy}
                    data-testid={`play-routine-${r.slug ?? r.id}`}
                    onClick={() => void handleLaunchAtril(r.id)}
                  >
                    <Play size={14} aria-hidden="true" />
                    <span>{isBusy ? 'Abriendo…' : 'Tocar en Atril'}</span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={isBusy}
                    onClick={() => void handleOpenEditor(r.id)}
                  >
                    <Sliders size={14} aria-hidden="true" />
                    <span>Editar</span>
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      </section>

      {/* Compact Single-Row Footer Strip: Consistency & Weekly Focus */}
      <section className="card home-footer-strip" aria-label="Resumen semanal">
        <div className="row" style={{ gap: '0.75rem', flex: '1 1 320px' }}>
          <CalendarCheck2 size={18} color="var(--det-green)" aria-hidden="true" />
          <span style={{ fontSize: '0.88rem' }}>
            Constancia semanal: <strong className="mono">{weeklyDone}/{weeklyGoal}</strong> ({weeklyPct}%) ·{' '}
            <strong>{progress.consistency_weeks}</strong> semanas cumplidas
          </span>
          {progress.wildcard_available && (
            <span className="badge badge-blue">Comodín mensual libre</span>
          )}
        </div>

        <div className="row" style={{ gap: '0.6rem', fontSize: '0.85rem' }}>
          {assignments.length > 0 ? (
            <span className="badge badge-human">
              Asignada: {assignments[0].routine_title} ({assignments[0].due_date ?? 'esta semana'})
            </span>
          ) : (progress.missing_families ?? []).length > 0 ? (
            <span style={{ color: 'var(--ink-secondary)' }}>
              <Sparkles size={14} style={{ verticalAlign: '-2px', marginRight: 4, color: 'var(--ai-orange)' }} />
              Pendiente esta semana:{' '}
              <strong>
                {(progress.missing_families ?? [])
                  .slice(0, 2)
                  .map((f) => TECHNIQUE_LABELS[f as keyof typeof TECHNIQUE_LABELS] ?? f)
                  .join(', ')}
              </strong>
            </span>
          ) : null}
          <button type="button" className="btn btn-sm btn-ghost" onClick={() => setView('progress')}>
            Ver progreso
          </button>
        </div>
      </section>
    </div>
  );
};
