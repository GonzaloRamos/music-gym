/**
 * Music Gym — Post-Session Check-in & Deterministic Progression Preview
 * - Limpio / Casi / Sucio per core round + «Igual en todos» shortcut
 * - Optional pain 0–10 + body area + Ley 25.326 local-only default toggle (sync_pain_consent=false)
 * - Instant deterministic next-BPM preview (TS mirror + server authoritative update)
 * - Grounded <= 3-line AI or L2 template coaching summary
 */

import React, { useMemo, useState } from 'react';
import { CheckCircle2, Lock, ShieldAlert, ShieldCheck, Sparkles } from 'lucide-react';
import { apiClient, generateUuid } from '../../api/client';
import { computeProgressionPreview, SELF_RATING_SCORE } from '../../engine';
import { TECHNIQUE_LABELS, UX_COPY } from '../../i18n/esAR';
import { offlineDb } from '../../offline/db';
import { useApp } from '../../state/AppContext';
import { HealthSemaphoreBadge } from '../../components/StatusBadges';
import type { SelfRating, SessionCompleteResponse } from '../../types/api';

const BODY_AREAS = [
  'Sin zona específica',
  'Muñeca izquierda',
  'Muñeca derecha',
  'Antebrazo',
  'Dedos mano izquierda',
  'Hombro / cuello',
];

export const PostSessionView: React.FC = () => {
  const {
    activeRoutine,
    profile,
    completedSession,
    backendConnected,
    isOnline,
    refreshProfile,
    setView,
  } = useApp();

  const routine = completedSession?.routine ?? activeRoutine;
  const sessionId = completedSession?.sessionId ?? generateUuid();
  const coreRounds = useMemo(() => {
    const core = routine.manifest.rounds.filter((r) => r.phase === 'core');
    return core.length > 0 ? core : routine.manifest.rounds;
  }, [routine]);

  const [ratings, setRatings] = useState<Record<number, SelfRating>>(() => {
    const init: Record<number, SelfRating> = {};
    for (const r of coreRounds) init[r.slot] = 'clean';
    return init;
  });

  const [painScore, setPainScore] = useState<number>(
    completedSession?.earlyExitReason === 'discomfort' ? 3 : 0
  );
  const [bodyArea, setBodyArea] = useState<string>('Muñeca izquierda');
  const [syncPainConsent, setSyncPainConsent] = useState<boolean>(false); // Ley 25.326 default: LOCAL ONLY!
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [completionResult, setCompletionResult] = useState<SessionCompleteResponse | null>(null);
  const [savedOfflineNotice, setSavedOfflineNotice] = useState<boolean>(false);

  const applyAllRatings = (rating: SelfRating) => {
    const next: Record<number, SelfRating> = {};
    for (const r of coreRounds) next[r.slot] = rating;
    setRatings(next);
  };

  // Live deterministic progression preview per core round (works offline in L3 too!)
  const previews = useMemo(() => {
    return coreRounds.map((r) => {
      const rating = ratings[r.slot] ?? 'clean';
      const score = SELF_RATING_SCORE[rating];
      const targetBpm = Math.max(...r.passes.map((p) => p.bpm));
      const preview = computeProgressionPreview({
        current_bpm: targetBpm,
        week_start_bpm: targetBpm,
        recent_scores: [0.95, score],
        slow_stage_score: rating === 'dirty' ? 0.85 : 0.96,
        pain_score: painScore,
        pain_events_7d: profile.pain_events_7d + (painScore >= 3 ? 1 : 0),
      });
      return { round: r, targetBpm, rating, preview };
    });
  }, [coreRounds, painScore, profile.pain_events_7d, ratings]);

  const derivedSemaphore =
    painScore >= 7 || (painScore >= 3 && profile.pain_events_7d + 1 >= 2)
      ? 'red'
      : painScore >= 3
        ? 'amber'
        : 'green';

  const handleSubmitCheckin = async () => {
    setSubmitting(true);
    setSavedOfflineNotice(false);
    const nowIso = new Date().toISOString();

    // Always store numeric pain score locally on device (Ley 25.326)
    if (painScore > 0) {
      await offlineDb.saveLocalPain({
        id: generateUuid(),
        session_id: sessionId,
        recorded_at: nowIso,
        pain_score: painScore,
        body_area: bodyArea,
        synced_with_consent: syncPainConsent,
      });
    }

    const completePayload = {
      completed_at: nowIso,
      pain_semaphore: derivedSemaphore as 'green' | 'amber' | 'red',
      // Ley 25.326: NEVER send raw pain score unless user explicitly opted in
      pain_score_consented: syncPainConsent ? painScore : null,
      pain_body_area: syncPainConsent && painScore > 0 ? bodyArea : null,
      sync_pain_consent: syncPainConsent,
    };

    if (isOnline && backendConnected) {
      try {
        await apiClient.upsertSession(sessionId, {
          routine_version_id: routine.version_id,
          started_at: completedSession?.startedAt ?? nowIso,
        });

        for (const item of previews) {
          await apiClient.recordRoundResult(sessionId, item.round.slot, {
            client_result_id: generateUuid(),
            routine_version_id: routine.version_id,
            technique: item.round.technique,
            self_rating: item.rating,
            bpm_target: item.targetBpm,
            bpm_reached: item.targetBpm,
          });
        }

        const resp = await apiClient.completeSession(sessionId, completePayload);
        setCompletionResult(resp);
        await refreshProfile();
        setSubmitting(false);
        return;
      } catch {
        // Fall through to offline outbox persistence
      }
    }

    // Offline outbox queue (idempotent replay when back online)
    for (const item of previews) {
      const clientResultId = generateUuid();
      await offlineDb.enqueueOutbox({
        id: `round-${sessionId}-${item.round.slot}`,
        method: 'POST',
        path: `/v1/sessions/${sessionId}/rounds/${item.round.slot}/results`,
        body: {
          client_result_id: clientResultId,
          routine_version_id: routine.version_id,
          technique: item.round.technique,
          self_rating: item.rating,
          bpm_target: item.targetBpm,
          bpm_reached: item.targetBpm,
        },
        idempotency_key: clientResultId,
        created_at: nowIso,
        attempts: 0,
      });
    }

    await offlineDb.enqueueOutbox({
      id: `complete-${sessionId}`,
      method: 'POST',
      path: `/v1/sessions/${sessionId}:complete`,
      body: completePayload,
      idempotency_key: `complete-${sessionId}`,
      created_at: nowIso,
      attempts: 0,
    });

    const first = previews[0];
    setSavedOfflineNotice(true);
    setCompletionResult({
      session_id: sessionId,
      pain_semaphore: derivedSemaphore,
      pain_restricted: derivedSemaphore !== 'green',
      progression_frozen: derivedSemaphore === 'red',
      medical_advisory: derivedSemaphore === 'red',
      coaching_text:
        derivedSemaphore === 'red'
          ? UX_COPY.medicalAdvisory
          : `Sesión registrada (${coreRounds.length} rounds). ${first?.preview.explanation ?? 'Seguimos consolidando el pulso.'}`,
      coaching_source: 'template',
      degraded: false,
      next_step_hint: 'Próxima sesión sugerida: 30 min con foco equilibrado.',
    });
    setSubmitting(false);
  };

  return (
    <div className="stack">
      <section className="card">
        <div className="card-header">
          <h1 className="card-title" style={{ fontSize: '1.25rem' }}>
            <CheckCircle2 size={20} aria-hidden="true" />
            Check-in post-sesión · {routine.title}
          </h1>
          <div className="row">
            <span style={{ fontSize: '0.84rem', color: 'var(--muted)' }}>Igual en todos:</span>
            <button type="button" className="btn btn-sm btn-det" onClick={() => applyAllRatings('clean')}>
              Limpio
            </button>
            <button type="button" className="btn btn-sm" onClick={() => applyAllRatings('almost')}>
              Casi
            </button>
            <button type="button" className="btn btn-sm" onClick={() => applyAllRatings('dirty')}>
              Sucio
            </button>
          </div>
        </div>

        {/* Round Self-Assessment + Deterministic Next-BPM Preview */}
        <div className="stack" style={{ gap: '0.75rem' }}>
          {previews.map(({ round, targetBpm, rating, preview }) => (
            <div
              key={round.round_id}
              className="card"
              style={{ padding: '0.85rem 1rem', background: 'var(--surface-elevated)' }}
            >
              <div className="row-between" style={{ marginBottom: '0.5rem' }}>
                <div>
                  <strong>
                    R{round.slot} · {round.label}
                  </strong>{' '}
                  <span style={{ color: 'var(--muted)', fontSize: '0.85rem' }}>
                    ({TECHNIQUE_LABELS[round.technique]} · objetivo {targetBpm} BPM)
                  </span>
                </div>

                <div className="row" role="group" aria-label={`Autoevaluación ${round.label}`}>
                  {(
                    [
                      { id: 'clean', label: 'Limpio (≥90%)' },
                      { id: 'almost', label: 'Casi (80–89%)' },
                      { id: 'dirty', label: 'Sucio (<80%)' },
                    ] as const
                  ).map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      className={`btn btn-sm ${rating === opt.id ? 'btn-primary' : ''}`}
                      aria-pressed={rating === opt.id}
                      onClick={() => setRatings((prev) => ({ ...prev, [round.slot]: opt.id }))}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="row-between" style={{ fontSize: '0.85rem' }}>
                <span style={{ color: 'var(--ink-secondary)' }}>
                  <ShieldCheck size={14} style={{ verticalAlign: '-2px', marginRight: 4 }} />
                  {preview.explanation}
                </span>
                <span className="badge badge-petrol mono">
                  Próximo objetivo: {preview.next_bpm_target} BPM
                </span>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Optional Pain Check + Ley 25.326 Local-Only Default */}
      <section className="card">
        <div className="card-header">
          <h2 className="card-title">
            <Lock size={18} aria-hidden="true" />
            Control de molestias (opcional · privacidad Ley 25.326)
          </h2>
          <HealthSemaphoreBadge semaphore={derivedSemaphore} showDetail />
        </div>

        <div className="grid-2">
          <div className="field">
            <label htmlFor="pain-slider">
              Nivel de molestia hoy: <strong className="mono">{painScore} / 10</strong>
            </label>
            <input
              id="pain-slider"
              type="range"
              min={0}
              max={10}
              step={1}
              value={painScore}
              onChange={(e) => setPainScore(Number(e.target.value))}
            />
            <div className="row-between" style={{ fontSize: '0.78rem', color: 'var(--muted)' }}>
              <span>0 · Nada</span>
              <span>3 · Molestia notoria (sin alta int.)</span>
              <span>7+ · Dolor fuerte (pausa médica)</span>
            </div>
          </div>

          <div className="field">
            <label htmlFor="pain-area">Zona del cuerpo</label>
            <select
              id="pain-area"
              className="select"
              value={bodyArea}
              disabled={painScore === 0}
              onChange={(e) => setBodyArea(e.target.value)}
            >
              {BODY_AREAS.map((area) => (
                <option key={area} value={area}>
                  {area}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="callout human" style={{ marginTop: '0.85rem' }}>
          <label className="row" style={{ cursor: 'pointer', fontWeight: 600 }}>
            <input
              type="checkbox"
              checked={syncPainConsent}
              onChange={(e) => setSyncPainConsent(e.target.checked)}
              style={{ width: 20, height: 20 }}
            />
            <span>
              Dar consentimiento explícito para sincronizar detalle de molestia (desactivado por defecto = solo en tu dispositivo)
            </span>
          </label>
          <p style={{ margin: '0.35rem 0 0', fontSize: '0.83rem' }}>{UX_COPY.ley25326Privacy}</p>
        </div>

        {derivedSemaphore === 'red' && (
          <div className="callout danger" style={{ marginTop: '0.75rem' }} role="alert">
            <strong className="row" style={{ gap: '0.4rem' }}>
              <ShieldAlert size={16} aria-hidden="true" />
              Aviso de salud prioritario
            </strong>
            <p style={{ margin: '0.25rem 0 0' }}>{UX_COPY.medicalAdvisory}</p>
          </div>
        )}

        <div className="row" style={{ marginTop: '1rem', justifyContent: 'flex-end' }}>
          <button type="button" className="btn" onClick={() => setView('home')}>
            Omitir por ahora
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={submitting}
            data-testid="submit-checkin-btn"
            onClick={() => void handleSubmitCheckin()}
          >
            {submitting ? 'Guardando sesión…' : 'Guardar check-in y actualizar tempos'}
          </button>
        </div>
      </section>

      {/* Grounded <=3-line AI / Template Summary */}
      {completionResult && (
        <section className="card" data-testid="postsession-summary">
          <div className="card-header">
            <h2 className="card-title">
              <Sparkles size={18} aria-hidden="true" />
              Resumen de sesión ({completionResult.coaching_source === 'ai' ? 'IA fundamentada en tus reglas' : 'Plantilla determinística'})
            </h2>
            {savedOfflineNotice && (
              <span className="badge badge-petrol">Guardado en cola local [sin red OK]</span>
            )}
          </div>
          <p style={{ margin: '0 0 0.65rem', fontSize: '0.96rem' }}>
            {completionResult.coaching_text}
          </p>
          {completionResult.next_step_hint && (
            <p style={{ margin: '0 0 0.85rem', color: 'var(--petrol)', fontWeight: 700 }}>
              Próximo paso: {completionResult.next_step_hint}
            </p>
          )}
          <div className="row">
            <button type="button" className="btn btn-primary" onClick={() => setView('progress')}>
              Ver mi progreso en notas/s
            </button>
            <button type="button" className="btn" onClick={() => setView('home')}>
              Volver al inicio
            </button>
          </div>
        </section>
      )}
    </div>
  );
};
