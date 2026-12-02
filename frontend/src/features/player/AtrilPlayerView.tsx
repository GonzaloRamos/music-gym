/**
 * Music Gym — Hands-Free Atril Player (UX Principles 2, 3, 4, 5, 6)
 * - ZERO modals, ZERO upsells, ZERO AI calls during playback
 * - Screen Wake Lock + auto-pause on tab hide (resumes with 1-bar count-in)
 * - Bluetooth pedal / keyboard support: ArrowLeft (repeat stage), Space/ArrowRight (pause + count-in), ArrowDown/n (skip)
 * - >= 64px ergonomic bottom touch zone
 * - Live Verovio 6.4.1 dual staff+TAB + rAF cursor sync + live manual tempo slider (ZERO SVG re-render!)
 * - WCAG 2.3.1 pulse safety (<= 3 flashes/s: above 180 BPM flashes beat 1 only)
 * - Immediate «Siento molestia» cooldown valve
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  FastForward,
  Moon,
  Pause,
  Play,
  RotateCcw,
  SkipForward,
  Sun,
  Volume2,
  VolumeX,
} from 'lucide-react';
import { apiClient, generateUuid } from '../../api/client';
import { DEFAULT_MIX, sharedAudioEngine, type AudioMixSettings } from '../../audio/audioEngine';
import { cursorLookup } from '../../engine';
import {
  formatMmSs,
  formatNotasPorSegundo,
  PHASE_SHORT_LABELS,
  SUBDIV_LABELS,
  TECHNIQUE_LABELS,
} from '../../i18n/esAR';
import { ScoreViewport } from '../../mei/ScoreViewport';
import { offlineDb } from '../../offline/db';
import { useApp } from '../../state/AppContext';

export const AtrilPlayerView: React.FC = () => {
  const {
    routines,
    activeRoutine,
    activeMeiXml,
    backendConnected,
    isOnline,
    stageMode,
    setStageMode,
    selectRoutine,
    setCompletedSession,
    setView,
  } = useApp();

  const manifest = activeRoutine.manifest;
  const rounds = manifest.rounds;

  const [roundIdx, setRoundIdx] = useState<number>(0);
  const [isPlaying, setIsPlaying] = useState<boolean>(false);
  const [isCountIn, setIsCountIn] = useState<boolean>(false);
  const [countInBeat, setCountInBeat] = useState<number>(0);
  const [activeBeat, setActiveBeat] = useState<number>(1);
  const [manualFactor, setManualFactor] = useState<number>(1.0);
  const [mix, setMix] = useState<AudioMixSettings>(DEFAULT_MIX);
  const [layoutMode, setLayoutMode] = useState<'page' | 'ribbon'>('page');
  const [notationView, setNotationView] = useState<'dual' | 'tab' | 'staff'>('dual');
  const [wakeLockActive, setWakeLockActive] = useState<boolean>(false);
  const [valveBanner, setValveBanner] = useState<string | null>(null);

  // Real-time playback state updated from rAF cursor lookup
  const [elapsedRoundS, setElapsedRoundS] = useState<number>(0);
  const [activeNoteId, setActiveNoteId] = useState<string | null>(null);
  const [activeTabNoteId, setActiveTabNoteId] = useState<string | null>(null);
  const [currentStageLabel, setCurrentStageLabel] = useState<string>('Lento');
  const [currentStageId, setCurrentStageId] = useState<string>('');
  const [currentBpm, setCurrentBpm] = useState<number>(60);

  const sessionIdRef = useRef<string>(generateUuid());
  const sessionStartedAtRef = useRef<string>(new Date().toISOString());
  const sessionRegisteredRef = useRef<boolean>(false);
  const completedSlotsRef = useRef<Set<number>>(new Set());
  const manualFactorRef = useRef<number>(1.0);
  const pausedAtRoundSRef = useRef<number>(0);
  const lastStageIdRef = useRef<string>('');
  const announcedNextRoundRef = useRef<boolean>(false);
  const wakeLockSentinelRef = useRef<{ release: () => Promise<void> } | null>(null);

  const currentRound = rounds[Math.min(roundIdx, Math.max(0, rounds.length - 1))];
  const nextRound = rounds[roundIdx + 1] ?? null;

  // Unique tempo stages in current round for boxed Tempo Ladder UI
  const stages = useMemo(() => {
    if (!currentRound) return [];
    const seen = new Map<
      string,
      { stage_id: string; stage_label: string; bpm: number; t0_s: number; t1_s: number }
    >();
    for (const p of currentRound.passes) {
      const existing = seen.get(p.stage_id);
      if (!existing) {
        seen.set(p.stage_id, {
          stage_id: p.stage_id,
          stage_label: p.stage_label,
          bpm: p.bpm,
          t0_s: p.t0_s,
          t1_s: p.t1_s,
        });
      } else {
        existing.t1_s = Math.max(existing.t1_s, p.t1_s);
      }
    }
    return Array.from(seen.values());
  }, [currentRound]);

  // Register practice session once on first play (online or offline outbox)
  const ensureSessionRegistered = useCallback(async () => {
    if (sessionRegisteredRef.current) return;
    sessionRegisteredRef.current = true;
    const payload = {
      routine_version_id: activeRoutine.version_id,
      started_at: sessionStartedAtRef.current,
    };
    if (isOnline && backendConnected) {
      try {
        await apiClient.upsertSession(sessionIdRef.current, payload);
        return;
      } catch {
        // enqueue offline
      }
    }
    await offlineDb.enqueueOutbox({
      id: `session-${sessionIdRef.current}`,
      method: 'PUT',
      path: `/v1/sessions/${sessionIdRef.current}`,
      body: payload,
      idempotency_key: sessionIdRef.current,
      created_at: new Date().toISOString(),
      attempts: 0,
    });
  }, [activeRoutine.version_id, backendConnected, isOnline]);

  // Acquire / release Wake Lock while playing
  useEffect(() => {
    let active = true;
    const manageWakeLock = async () => {
      const nav = navigator as Navigator & {
        wakeLock?: { request: (type: 'screen') => Promise<{ release: () => Promise<void> }> };
      };
      if (isPlaying && nav.wakeLock) {
        try {
          const sentinel = await nav.wakeLock.request('screen');
          if (!active) {
            await sentinel.release();
            return;
          }
          wakeLockSentinelRef.current = sentinel;
          setWakeLockActive(true);
        } catch {
          setWakeLockActive(false);
        }
      } else if (!isPlaying && wakeLockSentinelRef.current) {
        try {
          await wakeLockSentinelRef.current.release();
        } catch {
          // ignore
        }
        wakeLockSentinelRef.current = null;
        setWakeLockActive(false);
      }
    };
    void manageWakeLock();
    return () => {
      active = false;
    };
  }, [isPlaying]);

  const finishSession = useCallback(
    (reason: 'completed' | 'discomfort' | 'stopped') => {
      sharedAudioEngine.stop();
      setIsPlaying(false);
      setCompletedSession({
        sessionId: sessionIdRef.current,
        routine: activeRoutine,
        completedRoundSlots: Array.from(completedSlotsRef.current),
        earlyExitReason: reason,
        startedAt: sessionStartedAtRef.current,
      });
      setView('postsession');
    },
    [activeRoutine, setCompletedSession, setView]
  );

  const startRoundPlayback = useCallback(
    async (targetIdx: number, startAtS = 0, withCountIn = true) => {
      const target = rounds[targetIdx];
      if (!target) {
        finishSession('completed');
        return;
      }
      await ensureSessionRegistered();

      const lookup = cursorLookup(target.passes, target.notes, startAtS, manualFactorRef.current);
      lastStageIdRef.current = lookup.stageId;
      announcedNextRoundRef.current = false;
      pausedAtRoundSRef.current = startAtS;

      setRoundIdx(targetIdx);
      setElapsedRoundS(startAtS);
      setCurrentStageId(lookup.stageId);
      setCurrentStageLabel(lookup.stageLabel);
      setCurrentBpm(lookup.bpm);
      setActiveNoteId(lookup.activeNoteId);
      setActiveTabNoteId(lookup.activeTabNoteId);
      setIsCountIn(withCountIn);
      setIsPlaying(true);

      await sharedAudioEngine.startRound(target, {
        bpm: lookup.bpm,
        manualFactor: manualFactorRef.current,
        startAtSeconds: startAtS,
        countInBeats: withCountIn ? target.meter_count : 0,
      });
    },
    [ensureSessionRegistered, finishSession, rounds]
  );

  const handleTogglePlayPause = useCallback(() => {
    if (isPlaying) {
      pausedAtRoundSRef.current = sharedAudioEngine.pause();
      setIsPlaying(false);
      setIsCountIn(false);
    } else {
      void startRoundPlayback(roundIdx, pausedAtRoundSRef.current, true);
    }
  }, [isPlaying, roundIdx, startRoundPlayback]);

  const handleRepeatStage = useCallback(() => {
    if (!currentRound) return;
    const st = stages.find((s) => s.stage_id === currentStageId) ?? stages[0];
    const startAt = st ? st.t0_s / Math.max(0.25, manualFactorRef.current) : 0;
    void startRoundPlayback(roundIdx, startAt, true);
  }, [currentRound, currentStageId, roundIdx, stages, startRoundPlayback]);

  const handleSkipNext = useCallback(() => {
    if (!currentRound) return;
    const curStageIdx = stages.findIndex((s) => s.stage_id === currentStageId);
    if (curStageIdx >= 0 && curStageIdx < stages.length - 1) {
      const nextStage = stages[curStageIdx + 1];
      const targetS = nextStage.t0_s / Math.max(0.25, manualFactorRef.current);
      void startRoundPlayback(roundIdx, targetS, false);
    } else if (roundIdx < rounds.length - 1) {
      completedSlotsRef.current.add(currentRound.slot);
      void startRoundPlayback(roundIdx + 1, 0, true);
    } else {
      completedSlotsRef.current.add(currentRound.slot);
      finishSession('completed');
    }
  }, [currentRound, currentStageId, finishSession, roundIdx, rounds.length, stages, startRoundPlayback]);

  // «Siento molestia» immediate cooldown valve (UX Principle 6)
  const handleDiscomfortValve = useCallback(() => {
    const cooldownIdx = rounds.findIndex((r) => r.phase === 'cooldown');
    if (cooldownIdx >= 0 && roundIdx < cooldownIdx) {
      setValveBanner('Molestia registrada: saltamos directo a la vuelta a la calma suave.');
      sharedAudioEngine.triggerTransitionCue('round', 'Pasamos a vuelta a la calma.');
      void startRoundPlayback(cooldownIdx, 0, true);
    } else {
      finishSession('discomfort');
    }
  }, [finishSession, roundIdx, rounds, startRoundPlayback]);

  // Auto-pause on tab hidden / incoming call (UX Principle 5)
  useEffect(() => {
    const onVisChange = () => {
      if (document.hidden && isPlaying) {
        pausedAtRoundSRef.current = sharedAudioEngine.pause();
        setIsPlaying(false);
        setIsCountIn(false);
      }
    };
    document.addEventListener('visibilitychange', onVisChange);
    return () => document.removeEventListener('visibilitychange', onVisChange);
  }, [isPlaying]);

  // Subscribe to sample-accurate AudioWorklet beats
  useEffect(() => {
    return sharedAudioEngine.onBeat((ev) => {
      if (ev.isCountIn) {
        setIsCountIn(true);
        setCountInBeat(ev.beat);
      } else {
        setIsCountIn(false);
        setActiveBeat(ev.beat);
      }
    });
  }, []);

  // Keyboard & Bluetooth pedal shortcuts (ArrowLeft repeat, Space/ArrowRight pause+count-in, ArrowDown/n skip)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return;

      if (e.code === 'Space' || e.code === 'ArrowRight') {
        e.preventDefault();
        handleTogglePlayPause();
      } else if (e.code === 'ArrowLeft') {
        e.preventDefault();
        handleRepeatStage();
      } else if (e.code === 'ArrowDown' || e.key === 'n' || e.key === 'N') {
        e.preventDefault();
        handleSkipNext();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [handleRepeatStage, handleSkipNext, handleTogglePlayPause]);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      sharedAudioEngine.stop();
      if (wakeLockSentinelRef.current) {
        void wakeLockSentinelRef.current.release().catch(() => undefined);
      }
    };
  }, []);

  // requestAnimationFrame cursor loop (hardware output timestamp -> passes -> dual staff highlight)
  useEffect(() => {
    if (!isPlaying || !currentRound) return;
    let rafId = 0;

    const noteById = new Map(currentRound.notes.map((n) => [n.note_id, n]));
    const lastPassEnd = currentRound.passes[currentRound.passes.length - 1]?.t1_s ?? currentRound.duration_s;

    const tick = () => {
      const elapsed = sharedAudioEngine.getElapsedRoundSeconds();
      const effectiveT = elapsed * manualFactorRef.current;

      if (effectiveT >= lastPassEnd) {
        completedSlotsRef.current.add(currentRound.slot);
        if (roundIdx < rounds.length - 1) {
          void startRoundPlayback(roundIdx + 1, 0, false);
        } else {
          finishSession('completed');
        }
        return;
      }

      const lookup = cursorLookup(
        currentRound.passes,
        currentRound.notes,
        elapsed,
        manualFactorRef.current
      );

      setElapsedRoundS(elapsed);
      setActiveNoteId(lookup.activeNoteId);
      setActiveTabNoteId(lookup.activeTabNoteId);
      setCurrentStageLabel(lookup.stageLabel);
      setCurrentStageId(lookup.stageId);
      setCurrentBpm(lookup.bpm);

      // Trigger plucked synth note on note transitions
      if (lookup.activeNoteId) {
        sharedAudioEngine.triggerPluckedNoteIfNew(
          noteById.get(lookup.activeNoteId) ?? null,
          lookup.passIndex
        );
      }

      // Tempo ladder automatic stage transition
      if (lookup.stageId && lookup.stageId !== lastStageIdRef.current) {
        lastStageIdRef.current = lookup.stageId;
        sharedAudioEngine.setTempo(lookup.bpm, manualFactorRef.current);
        sharedAudioEngine.triggerTransitionCue(
          'stage',
          `${lookup.stageLabel}, ${Math.round(lookup.bpm * manualFactorRef.current)}`
        );
      }

      // Announce upcoming round ~6s before round ends (never on beat 1)
      const remainingInRound = (lastPassEnd - effectiveT) / Math.max(0.25, manualFactorRef.current);
      if (nextRound && !announcedNextRoundRef.current && remainingInRound <= 6 && remainingInRound > 1) {
        announcedNextRoundRef.current = true;
        const nextBpm = nextRound.passes[0]?.bpm ?? 72;
        sharedAudioEngine.triggerTransitionCue(
          'round',
          `Próximo: ${nextRound.label}, ${nextBpm}`
        );
      }

      rafId = window.requestAnimationFrame(tick);
    };

    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [currentRound, finishSession, isPlaying, nextRound, roundIdx, rounds.length, startRoundPlayback]);

  // Manual tempo slider change — live q<->t rescale with ZERO Verovio SVG re-render!
  const handleManualFactorChange = (nextFactor: number) => {
    manualFactorRef.current = nextFactor;
    setManualFactor(nextFactor);
    sharedAudioEngine.setTempo(currentBpm, nextFactor);
  };

  const updateMix = (partial: Partial<AudioMixSettings>) => {
    setMix((prev) => {
      const next = { ...prev, ...partial };
      sharedAudioEngine.setMix(next);
      return next;
    });
  };

  if (!currentRound) {
    return (
      <div className="card">
        <p>No hay rounds cargados en esta rutina.</p>
        <button type="button" className="btn btn-primary" onClick={() => setView('home')}>
          Volver al inicio
        </button>
      </div>
    );
  }

  // Compute remaining stage seconds & total remaining routine seconds
  const activeStageObj = stages.find((s) => s.stage_id === currentStageId) ?? stages[0];
  const effectiveElapsed = elapsedRoundS * manualFactor;
  const stageRemainingS = activeStageObj
    ? Math.max(0, (activeStageObj.t1_s - effectiveElapsed) / Math.max(0.25, manualFactor))
    : Math.max(0, currentRound.duration_s - elapsedRoundS);

  const totalElapsedPieceS = Math.min(
    manifest.total_duration_s,
    currentRound.start_s + Math.min(currentRound.duration_s, effectiveElapsed)
  );
  const totalRemainingS = Math.max(0, manifest.total_duration_s - totalElapsedPieceS);
  const effectiveBpm = Math.round(currentBpm * manualFactor);
  const effectiveNps = Number(((effectiveBpm * currentRound.subdiv) / 60).toFixed(1));
  const isUrgentCountdown = isPlaying && !isCountIn && stageRemainingS <= 10;

  // WCAG 2.3.1: max 3 flashes/s -> above 180 BPM flash ONLY beat 1!
  const flashAllBeats = effectiveBpm <= 180;

  return (
    <div className="atril-shell" data-testid="atril-player">
      {/* Top Distraction-Free Atril Header */}
      <div className="card" style={{ padding: '0.75rem 1rem' }}>
        <div className="row-between">
          <div className="row">
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={() => {
                sharedAudioEngine.stop();
                setIsPlaying(false);
                setView('home');
              }}
            >
              <ArrowLeft size={16} aria-hidden="true" />
              Salir
            </button>
            <select
              className="select"
              aria-label="Cambiar práctica desde el atril"
              data-testid="atril-routine-switcher"
              value={activeRoutine.id}
              disabled={isPlaying}
              title={isPlaying ? 'Pausá para cambiar de práctica' : 'Cambiar práctica sin salir del atril'}
              style={{ minHeight: 36, padding: '0.25rem 0.6rem', fontWeight: 700, color: 'var(--petrol)' }}
              onChange={async (e) => {
                const nextId = e.target.value;
                sharedAudioEngine.stop();
                setIsPlaying(false);
                setRoundIdx(0);
                setElapsedRoundS(0);
                pausedAtRoundSRef.current = 0;
                await selectRoutine(nextId);
              }}
            >
              {routines.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.title} ({Math.round(r.total_seconds / 60)} min)
                </option>
              ))}
            </select>
            <span className="badge badge-petrol mono">
              Restan {formatMmSs(totalRemainingS)}
            </span>
          </div>

          <div className="row">
            {wakeLockActive && (
              <span className="badge badge-det" title="Pantalla activa sin bloqueo automático">
                Pantalla fija ON
              </span>
            )}
            <span className="badge badge-petrol" title="Funciona con teclado o pedal Bluetooth">
              Pedal / Teclado
            </span>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() =>
                setNotationView((v) => (v === 'dual' ? 'tab' : v === 'tab' ? 'staff' : 'dual'))
              }
            >
              Vista: {notationView === 'dual' ? 'Pentagrama + TAB' : notationView === 'tab' ? 'Solo TAB' : 'Solo Pentagrama'}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setLayoutMode((m) => (m === 'page' ? 'ribbon' : 'page'))}
            >
              {layoutMode === 'page' ? 'Modo Página' : 'Modo Cinta'}
            </button>
            <button
              type="button"
              className={`btn btn-sm ${stageMode ? 'btn-primary' : ''}`}
              onClick={() => setStageMode(!stageMode)}
              aria-pressed={stageMode}
            >
              {stageMode ? <Sun size={14} aria-hidden="true" /> : <Moon size={14} aria-hidden="true" />}
              {stageMode ? 'Día' : 'Modo Escenario'}
            </button>
          </div>
        </div>

        {/* 3-Phase Progress Bar (CALOR | NÚCLEO | CALMA) */}
        <div className="atril-phase-bar" style={{ marginTop: '0.65rem' }} aria-label="Progreso de fases">
          {(['warmup', 'core', 'cooldown'] as const).map((ph) => {
            const pct =
              ph === 'warmup'
                ? manifest.phase_breakdown.warmup_pct
                : ph === 'core'
                  ? manifest.phase_breakdown.core_pct
                  : manifest.phase_breakdown.cooldown_pct;
            const phS =
              ph === 'warmup'
                ? manifest.phase_breakdown.warmup_s
                : ph === 'core'
                  ? manifest.phase_breakdown.core_s
                  : manifest.phase_breakdown.cooldown_s;
            const phStart =
              ph === 'warmup'
                ? 0
                : ph === 'core'
                  ? manifest.phase_breakdown.warmup_s
                  : manifest.phase_breakdown.warmup_s + manifest.phase_breakdown.core_s;
            const fillRatio = Math.max(0, Math.min(1, (totalElapsedPieceS - phStart) / Math.max(1, phS)));

            return (
              <div
                key={ph}
                className={`atril-phase-seg ${ph}`}
                style={{ width: `${Math.max(10, pct)}%` }}
              >
                <div className="atril-phase-fill" style={{ width: `${Math.round(fillRatio * 100)}%` }} />
                <span style={{ position: 'relative', zIndex: 1 }}>
                  {PHASE_SHORT_LABELS[ph]} {Math.round(phS / 60)}&apos;
                </span>
              </div>
            );
          })}
        </div>
      </div>

      {valveBanner && (
        <div className="callout warn" role="status">
          {valveBanner}
        </div>
      )}

      {/* Main Split Stage: Left = Timer + Tempo Ladder; Right = Live Verovio MEI+TAB */}
      <div className="atril-stage-grid">
        {/* Left: Timer, Tempo Ladder & Manual Tempo Slider */}
        <section className="card stack" aria-label="Temporizador y escalera de tempo">
          <div className="row-between">
            <span className="section-label">
              ROUND {roundIdx + 1}/{rounds.length} · {TECHNIQUE_LABELS[currentRound.technique]}
            </span>
            <span className="badge badge-petrol">
              {SUBDIV_LABELS[currentRound.subdiv] ?? `${currentRound.subdiv}/pulso`}
            </span>
          </div>

          <h1 style={{ fontSize: '1.35rem', color: 'var(--petrol)' }}>{currentRound.label}</h1>

          {/* Giant Stage Timer Box (readable at 1–1.5m) */}
          <div className="atril-timer-box">
            {isCountIn ? (
              <>
                <div className="atril-timer-digits" style={{ color: 'var(--ai-orange)' }}>
                  {countInBeat || 1}
                </div>
                <div className="section-label" style={{ marginTop: '0.3rem' }}>
                  CUENTA DE ENTRADA · PREPARATE
                </div>
              </>
            ) : (
              <>
                <div
                  className={`atril-timer-digits ${isUrgentCountdown ? 'countdown-urgent' : ''}`}
                  data-testid="stage-timer"
                >
                  {formatMmSs(stageRemainingS)}
                </div>
                <div className="section-label" style={{ marginTop: '0.3rem' }}>
                  {isUrgentCountdown ? '¡CAMBIO EN BREVE!' : `RESTAN EN ETAPA ${currentStageLabel.toUpperCase()}`}
                </div>
              </>
            )}
          </div>

          {/* Boxed Tempo Ladder (not color-only — active stage boxed & uppercase!) */}
          <div className="tempo-ladder" aria-label="Escalera de tempo del round">
            {stages.map((st, idx) => {
              const isAct = st.stage_id === currentStageId || (!currentStageId && idx === 0);
              return (
                <React.Fragment key={st.stage_id}>
                  <span className={`tempo-ladder-step ${isAct ? 'active' : ''}`}>
                    {st.stage_label} {Math.round(st.bpm * manualFactor)}
                  </span>
                  {idx < stages.length - 1 && <span aria-hidden="true">›</span>}
                </React.Fragment>
              );
            })}
          </div>

          {/* BPM & notas/s Readout + WCAG 2.3.1 Beat Pulse */}
          <div className="row-between">
            <div>
              <div className="atril-bpm-readout" data-testid="atril-bpm">
                {effectiveBpm} BPM
              </div>
              <div className="mono" style={{ fontSize: '0.92rem', color: 'var(--muted)' }}>
                {formatNotasPorSegundo(effectiveNps)} · Compás {currentRound.meter_count}/{currentRound.meter_unit}
              </div>
            </div>

            <div>
              <div className="section-label" style={{ marginBottom: '0.25rem' }}>
                PULSO {flashAllBeats ? '' : '(>180 BPM: solo tiempo 1)'}
              </div>
              <div className="beat-pulse-strip" aria-label={`Pulso ${activeBeat} de ${currentRound.meter_count}`}>
                {Array.from({ length: currentRound.meter_count }, (_, idx) => {
                  const beatNum = idx + 1;
                  const lit = isPlaying && activeBeat === beatNum && (flashAllBeats || beatNum === 1);
                  return (
                    <span
                      key={beatNum}
                      className={`beat-box ${lit ? 'active' : ''} ${beatNum === 1 ? 'accent' : ''}`}
                    />
                  );
                })}
              </div>
            </div>
          </div>

          {/* Manual Tempo Slider (zero Verovio SVG re-render — live q<->t rescale!) */}
          <div className="field" style={{ paddingTop: '0.5rem', borderTop: '1px solid var(--line)' }}>
            <div className="row-between">
              <label htmlFor="manual-tempo-slider">
                Ajuste de velocidad en vivo
              </label>
              <span className="mono" style={{ fontWeight: 700, color: 'var(--petrol)' }}>
                {Math.round(manualFactor * 100)}%
              </span>
            </div>
            <div className="row">
              <input
                id="manual-tempo-slider"
                type="range"
                min={0.5}
                max={1.25}
                step={0.05}
                value={manualFactor}
                onChange={(e) => handleManualFactorChange(Number(e.target.value))}
                style={{ flex: 1 }}
              />
              {manualFactor !== 1.0 && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => handleManualFactorChange(1.0)}
                >
                  100%
                </button>
              )}
            </div>
          </div>
        </section>

        {/* Right: Verovio 6.4.1 Live Score + Audio Mix Strip */}
        <section className="card stack" aria-label="Partitura y tablatura sincronizada">
          <ScoreViewport
            meiXml={activeMeiXml}
            contentHash={manifest.content_hash}
            round={currentRound}
            instrument={manifest.instrument.type}
            activeNoteId={activeNoteId}
            activeTabNoteId={activeTabNoteId}
            layoutMode={layoutMode}
            notationView={notationView}
          />

          {/* Compact Offline Audio Mix Controls */}
          <div
            className="row-between"
            style={{
              paddingTop: '0.65rem',
              borderTop: '1px solid var(--line)',
              fontSize: '0.84rem',
            }}
          >
            <div className="row">
              <button
                type="button"
                className={`btn btn-sm ${!mix.metronomeMuted ? 'btn-primary' : ''}`}
                onClick={() => updateMix({ metronomeMuted: !mix.metronomeMuted })}
                aria-pressed={!mix.metronomeMuted}
              >
                {mix.metronomeMuted ? <VolumeX size={14} /> : <Volume2 size={14} />}
                Metrónomo
              </button>
              <button
                type="button"
                className={`btn btn-sm ${mix.synthEnabled ? 'btn-primary' : ''}`}
                onClick={() => updateMix({ synthEnabled: !mix.synthEnabled })}
                aria-pressed={mix.synthEnabled}
              >
                Guitarra/Bajo Synth
              </button>
              <button
                type="button"
                className={`btn btn-sm ${mix.padEnabled ? 'btn-primary' : ''}`}
                onClick={() => updateMix({ padEnabled: !mix.padEnabled })}
                aria-pressed={mix.padEnabled}
              >
                Pad armónico ({currentRound.harmony_chords[0]?.symbol ?? 'Am'})
              </button>
              <button
                type="button"
                className={`btn btn-sm ${mix.voiceCuesEnabled ? 'btn-primary' : ''}`}
                onClick={() => updateMix({ voiceCuesEnabled: !mix.voiceCuesEnabled })}
                aria-pressed={mix.voiceCuesEnabled}
              >
                Voz guía es-AR
              </button>
            </div>

            <button
              type="button"
              className="btn btn-sm"
              onClick={() => finishSession('stopped')}
            >
              Terminar e ir al check-in
            </button>
          </div>

          {/* Upcoming Round Preview Strip */}
          <div
            className="row-between"
            style={{
              background: 'var(--surface-elevated)',
              padding: '0.6rem 0.85rem',
              borderRadius: 'var(--radius-md)',
              border: '1px solid var(--line)',
              fontSize: '0.88rem',
            }}
          >
            {nextRound ? (
              <>
                <span>
                  <strong style={{ color: 'var(--petrol)' }}>PRÓXIMO:</strong> R{nextRound.slot} ·{' '}
                  {nextRound.label} ·{' '}
                  <span className="mono">{nextRound.passes[0]?.bpm ?? 60} BPM</span>
                </span>
                <span className="badge badge-petrol">{PHASE_SHORT_LABELS[nextRound.phase]}</span>
              </>
            ) : (
              <span>
                <strong style={{ color: 'var(--det-green)' }}>ÚLTIMO ROUND:</strong> Al terminar pasás directo a tu check-in post-sesión.
              </span>
            )}
          </div>
        </section>
      </div>

      {/* Bottom Hands-Free Touch Dock (>= 64px targets, keyboard & pedal bindings) */}
      <div className="atril-touch-dock" role="group" aria-label="Controles manos libres del atril">
        <button
          type="button"
          className="atril-touch-btn"
          onClick={handleRepeatStage}
        >
          <span className="row" style={{ gap: '0.4rem' }}>
            <RotateCcw size={20} aria-hidden="true" />
            Repetir etapa
          </span>
          <span className="atril-touch-hint">Pedal izq. / ←</span>
        </button>

        <button
          type="button"
          className="atril-touch-btn primary"
          data-testid="atril-play-pause"
          onClick={handleTogglePlayPause}
        >
          <span className="row" style={{ gap: '0.4rem' }}>
            {isPlaying ? <Pause size={22} aria-hidden="true" /> : <Play size={22} aria-hidden="true" />}
            {isPlaying ? 'Pausar' : pausedAtRoundSRef.current > 0 ? 'Reanudar (count-in)' : 'Empezar'}
          </span>
          <span className="atril-touch-hint">Espacio / Pedal der. →</span>
        </button>

        <button
          type="button"
          className="atril-touch-btn"
          onClick={handleSkipNext}
        >
          <span className="row" style={{ gap: '0.4rem' }}>
            {stages.findIndex((s) => s.stage_id === currentStageId) < stages.length - 1 ? (
              <>
                <FastForward size={20} aria-hidden="true" />
                Siguiente etapa
              </>
            ) : (
              <>
                <SkipForward size={20} aria-hidden="true" />
                Siguiente round
              </>
            )}
          </span>
          <span className="atril-touch-hint">↓ / Tecla N</span>
        </button>

        <button
          type="button"
          className="atril-touch-btn valve"
          data-testid="atril-discomfort-valve"
          onClick={handleDiscomfortValve}
        >
          <span className="row" style={{ gap: '0.4rem' }}>
            <AlertTriangle size={20} aria-hidden="true" />
            Siento molestia
          </span>
          <span className="atril-touch-hint">Pasar a calma segura</span>
        </button>
      </div>
    </div>
  );
};
