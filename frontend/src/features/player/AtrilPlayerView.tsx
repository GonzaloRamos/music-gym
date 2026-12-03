/**
 * Music Gym — Self-Contained Zero-Scroll Score-Centered Atril Player (H14 + H15)
 * - 3-row viewport-locked layout on desktop (>=1024px):
 *     Row 1: Slim Top Bar (~62px) with Salir, Routine Switcher, Round info, Restan, View/Notation/Stage toggles + 3-phase bar
 *     Row 2: 1fr Main Stage — Giant Verovio 6.4.1 Score/TAB Hero (~75%) + Compact Right Annex Rail (290px)
 *     Row 3: Fixed Bottom Transport Dock (~62px, ALWAYS visible, zero scroll!)
 * - Syncs initial BPM/stage immediately from currentRound.passes[0]
 * - Keyboard & Bluetooth pedal support: ArrowLeft (repeat stage), Space/ArrowRight (play/pause + count-in), ArrowDown/n (next)
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  CheckSquare,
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
  TECHNIQUE_LABELS,
} from '../../i18n/esAR';
import {
  SCORE_ZOOM_DEFAULT,
  SCORE_ZOOM_MAX,
  SCORE_ZOOM_MIN,
  SCORE_ZOOM_STEP,
  ScoreViewport,
} from '../../mei/ScoreViewport';

const SCORE_ZOOM_STORAGE_KEY = 'mgym.scoreZoom';

function readStoredScoreZoom(): number {
  try {
    const raw = localStorage.getItem(SCORE_ZOOM_STORAGE_KEY);
    if (!raw) return SCORE_ZOOM_DEFAULT;
    const parsed = Number(raw);
    if (Number.isFinite(parsed)) {
      return Math.max(SCORE_ZOOM_MIN, Math.min(SCORE_ZOOM_MAX, Math.round(parsed)));
    }
  } catch {
    // ignore storage errors
  }
  return SCORE_ZOOM_DEFAULT;
}
import { offlineDb } from '../../offline/db';
import { useApp } from '../../state/AppContext';

export const AtrilPlayerView: React.FC = () => {
  const {
    routines,
    activeRoutine,
    activeMeiXml,
    backendConnected,
    isOnline,
    noteNaming,
    setNoteNaming,
    stageMode,
    setStageMode,
    selectRoutine,
    setCompletedSession,
    setView,
  } = useApp();

  const manifest = activeRoutine.manifest;
  const rounds = manifest.rounds;

  const [roundIdx, setRoundIdx] = useState<number>(0);
  const currentRound = rounds[Math.min(roundIdx, Math.max(0, rounds.length - 1))];
  const nextRound = rounds[roundIdx + 1] ?? null;
  const initialPass = currentRound?.passes[0];

  const [isPlaying, setIsPlaying] = useState<boolean>(false);
  const [isCountIn, setIsCountIn] = useState<boolean>(false);
  const [countInBeat, setCountInBeat] = useState<number>(0);
  const [activeBeat, setActiveBeat] = useState<number>(1);
  const [manualFactor, setManualFactor] = useState<number>(1.0);
  const [mix, setMix] = useState<AudioMixSettings>(DEFAULT_MIX);
  const [layoutMode, setLayoutMode] = useState<'page' | 'ribbon'>('page');
  const [notationView, setNotationView] = useState<'dual' | 'tab' | 'staff'>('dual');
  const [scoreZoom, setScoreZoom] = useState<number>(() => readStoredScoreZoom());
  const [wakeLockActive, setWakeLockActive] = useState<boolean>(false);
  const [valveBanner, setValveBanner] = useState<string | null>(null);

  // Real-time playback state — initialized from currentRound.passes[0] & notes[0]
  const [elapsedRoundS, setElapsedRoundS] = useState<number>(0);
  const [activeNoteId, setActiveNoteId] = useState<string | null>(currentRound?.notes[0]?.note_id ?? null);
  const [activeTabNoteId, setActiveTabNoteId] = useState<string | null>(
    currentRound?.notes[0]?.tab_note_id ?? null
  );
  const [currentStageLabel, setCurrentStageLabel] = useState<string>(initialPass?.stage_label ?? 'Continuo');
  const [currentStageId, setCurrentStageId] = useState<string>(initialPass?.stage_id ?? '');
  const [currentBpm, setCurrentBpm] = useState<number>(initialPass?.bpm ?? 72);

  const handleChangeZoom = useCallback((nextZoom: number) => {
    const clamped = Math.max(SCORE_ZOOM_MIN, Math.min(SCORE_ZOOM_MAX, Math.round(nextZoom)));
    setScoreZoom(clamped);
    try {
      localStorage.setItem(SCORE_ZOOM_STORAGE_KEY, String(clamped));
    } catch {
      // ignore storage errors
    }
  }, []);

  const sessionIdRef = useRef<string>(generateUuid());
  const sessionStartedAtRef = useRef<string>(new Date().toISOString());
  const sessionRegisteredRef = useRef<boolean>(false);
  const completedSlotsRef = useRef<Set<number>>(new Set());
  const manualFactorRef = useRef<number>(1.0);
  const pausedAtRoundSRef = useRef<number>(0);
  const lastStageIdRef = useRef<string>('');
  const announcedNextRoundRef = useRef<boolean>(false);
  const wakeLockSentinelRef = useRef<{ release: () => Promise<void> } | null>(null);

  // Sync BPM, stage & initial note playhead immediately whenever active routine or round changes (while stopped)
  useEffect(() => {
    const firstPass = currentRound?.passes[0];
    if (!firstPass) return;
    if (!isPlaying) {
      setCurrentBpm(firstPass.bpm);
      setCurrentStageId(firstPass.stage_id);
      setCurrentStageLabel(firstPass.stage_label);
      lastStageIdRef.current = firstPass.stage_id;
      const firstNote = currentRound.notes[0];
      setActiveNoteId(firstNote?.note_id ?? null);
      setActiveTabNoteId(firstNote?.tab_note_id ?? null);
    }
  }, [activeRoutine.id, roundIdx, currentRound, isPlaying]);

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

  // Wake Lock while playing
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

  // Auto-pause on tab hidden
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

  // Keyboard & Bluetooth pedal shortcuts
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
      } else if (e.key === '-' || e.key === '_') {
        e.preventDefault();
        handleChangeZoom(scoreZoom - SCORE_ZOOM_STEP);
      } else if (e.key === '+' || e.key === '=') {
        e.preventDefault();
        handleChangeZoom(scoreZoom + SCORE_ZOOM_STEP);
      } else if (e.key === '0') {
        e.preventDefault();
        handleChangeZoom(SCORE_ZOOM_DEFAULT);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [handleChangeZoom, handleRepeatStage, handleSkipNext, handleTogglePlayPause, scoreZoom]);

  useEffect(() => {
    return () => {
      sharedAudioEngine.stop();
      if (wakeLockSentinelRef.current) {
        void wakeLockSentinelRef.current.release().catch(() => undefined);
      }
    };
  }, []);

  // requestAnimationFrame cursor loop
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

      if (lookup.activeNoteId) {
        sharedAudioEngine.triggerPluckedNoteIfNew(
          noteById.get(lookup.activeNoteId) ?? null,
          lookup.passIndex
        );
      }

      if (lookup.stageId && lookup.stageId !== lastStageIdRef.current) {
        lastStageIdRef.current = lookup.stageId;
        sharedAudioEngine.setTempo(lookup.bpm, manualFactorRef.current);
        sharedAudioEngine.triggerTransitionCue(
          'stage',
          `${lookup.stageLabel}, ${Math.round(lookup.bpm * manualFactorRef.current)}`
        );
      }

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
  const flashAllBeats = effectiveBpm <= 180;

  return (
    <div className="atril-viewport" data-testid="atril-player">
      {/* ROW 1: Slim Self-Contained Top Bar + Integrated 3-Phase Progress Bar */}
      <header className="atril-top-bar">
        <div className="atril-top-row">
          <div className="row" style={{ gap: '0.5rem' }}>
            <button
              type="button"
              className="btn btn-sm btn-ghost"
              onClick={() => {
                sharedAudioEngine.stop();
                setIsPlaying(false);
                setView('home');
              }}
            >
              <ArrowLeft size={15} aria-hidden="true" />
              Salir
            </button>

            <select
              className="select"
              aria-label="Cambiar práctica desde el atril"
              data-testid="atril-routine-switcher"
              value={activeRoutine.id}
              disabled={isPlaying}
              title={isPlaying ? 'Pausá para cambiar de práctica' : 'Cambiar práctica sin salir del atril'}
              style={{ minHeight: 34, padding: '0.2rem 0.55rem', fontWeight: 700, color: 'var(--petrol)', fontSize: '0.86rem' }}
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

            <span className="badge badge-petrol">
              Round {roundIdx + 1}/{rounds.length} · {TECHNIQUE_LABELS[currentRound.technique]}
            </span>

            <span className="badge badge-petrol mono">
              Restan {formatMmSs(totalRemainingS)}
            </span>

            {wakeLockActive && (
              <span className="badge badge-det" title="Pantalla activa sin bloqueo automático">
                Pantalla fija
              </span>
            )}
          </div>

          <div className="row" style={{ gap: '0.35rem' }}>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() =>
                setNotationView((v) => (v === 'dual' ? 'tab' : v === 'tab' ? 'staff' : 'dual'))
              }
            >
              {notationView === 'dual' ? 'Pentagrama + TAB' : notationView === 'tab' ? 'Solo TAB' : 'Solo Pentagrama'}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setLayoutMode((m) => (m === 'page' ? 'ribbon' : 'page'))}
            >
              {layoutMode === 'page' ? 'Página' : 'Cinta'}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setNoteNaming(noteNaming === 'cde' ? 'doremi' : 'cde')}
              title="Alternar cifrado C-D-E / Do-Re-Mi"
            >
              <span className="mono">{noteNaming === 'cde' ? 'C-D-E' : 'Do-Re-Mi'}</span>
            </button>
            <button
              type="button"
              className={`btn btn-sm ${stageMode ? 'btn-primary' : ''}`}
              onClick={() => setStageMode(!stageMode)}
              aria-pressed={stageMode}
            >
              {stageMode ? <Sun size={14} aria-hidden="true" /> : <Moon size={14} aria-hidden="true" />}
              {stageMode ? 'Día' : 'Escenario'}
            </button>
          </div>
        </div>

        {/* Integrated Slim 3-Phase Bar */}
        <div className="atril-phase-bar" style={{ height: 16 }} aria-label="Progreso de fases">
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
      </header>

      {/* ROW 2: 1fr Main Stage — Score/TAB Hero on Left/Center (~75%), Compact Annex Rail on Right (290px) */}
      <div className="atril-center-stage">
        {/* CENTER HERO: Partitura + TAB */}
        <section className="card atril-score-panel" aria-label="Partitura y tablatura sincronizada">
          {valveBanner && (
            <div className="callout warn" role="status" style={{ padding: '0.45rem 0.75rem', fontSize: '0.84rem' }}>
              {valveBanner}
            </div>
          )}

          <ScoreViewport
            meiXml={activeMeiXml}
            contentHash={manifest.content_hash}
            round={currentRound}
            instrument={manifest.instrument.type}
            effectiveBpm={effectiveBpm}
            activeNoteId={activeNoteId}
            activeTabNoteId={activeTabNoteId}
            layoutMode={layoutMode}
            notationView={notationView}
            activeBeat={activeBeat}
            isPlaying={isPlaying}
            flashAllBeats={flashAllBeats}
            scoreZoom={scoreZoom}
            onChangeZoom={handleChangeZoom}
          />

          {/* Compact Audio Mixer Strip at bottom of score hero */}
          <div className="atril-mixer-bar">
            <div className="row" style={{ gap: '0.35rem' }}>
              <button
                type="button"
                className={`btn btn-sm ${!mix.metronomeMuted ? 'btn-primary' : ''}`}
                onClick={() => updateMix({ metronomeMuted: !mix.metronomeMuted })}
                aria-pressed={!mix.metronomeMuted}
              >
                {mix.metronomeMuted ? <VolumeX size={13} /> : <Volume2 size={13} />}
                Metrónomo
              </button>
              <button
                type="button"
                className={`btn btn-sm ${mix.synthEnabled ? 'btn-primary' : ''}`}
                onClick={() => updateMix({ synthEnabled: !mix.synthEnabled })}
                aria-pressed={mix.synthEnabled}
              >
                Guitarra/Bajo
              </button>
              <button
                type="button"
                className={`btn btn-sm ${mix.padEnabled ? 'btn-primary' : ''}`}
                onClick={() => updateMix({ padEnabled: !mix.padEnabled })}
                aria-pressed={mix.padEnabled}
              >
                Pad ({currentRound.harmony_chords[0]?.symbol ?? 'Am'})
              </button>
              <button
                type="button"
                className={`btn btn-sm ${mix.voiceCuesEnabled ? 'btn-primary' : ''}`}
                onClick={() => updateMix({ voiceCuesEnabled: !mix.voiceCuesEnabled })}
                aria-pressed={mix.voiceCuesEnabled}
              >
                Voz guía
              </button>
            </div>
            <span className="atril-shortcut-legend mono">
              Espacio: Pausa · ← Repetir · ↓/N: Siguiente
            </span>
          </div>
        </section>

        {/* RIGHT ANNEX RAIL: Timer, BPM, Pulse, Tempo Ladder, Live Speed & Next Round */}
        <aside className="card atril-annex-rail" aria-label="Controles anexos de tiempo y velocidad">
          {/* Compact Stage Timer */}
          <div className="atril-timer-compact">
            {isCountIn ? (
              <>
                <div className="atril-timer-digits-sm" style={{ color: 'var(--ai-orange)' }}>
                  {countInBeat || 1}
                </div>
                <div className="section-label">CUENTA DE ENTRADA</div>
              </>
            ) : (
              <>
                <div
                  className={`atril-timer-digits-sm ${isUrgentCountdown ? 'countdown-urgent' : ''}`}
                  data-testid="stage-timer"
                >
                  {formatMmSs(stageRemainingS)}
                </div>
                <div className="section-label">
                  {isUrgentCountdown ? '¡CAMBIO EN BREVE!' : `ETAPA ${currentStageLabel.toUpperCase()}`}
                </div>
              </>
            )}
          </div>

          {/* Live BPM + notas/s + Beat Pulse */}
          <div className="atril-annex-block">
            <div className="row-between">
              <div className="atril-bpm-compact" data-testid="atril-bpm">
                {effectiveBpm} <span style={{ fontSize: '0.9rem' }}>BPM</span>
              </div>
              <span className="mono" style={{ fontSize: '0.84rem', color: 'var(--muted)' }}>
                {formatNotasPorSegundo(effectiveNps)}
              </span>
            </div>

            <div className="beat-pulse-strip" style={{ marginTop: '0.45rem' }} aria-label={`Pulso ${activeBeat} de ${currentRound.meter_count}`}>
              {Array.from({ length: currentRound.meter_count }, (_, idx) => {
                const beatNum = idx + 1;
                const lit = isPlaying && activeBeat === beatNum && (flashAllBeats || beatNum === 1);
                return (
                  <span
                    key={beatNum}
                    className={`beat-box ${lit ? 'active' : ''} ${beatNum === 1 ? 'accent' : ''}`}
                    style={{ flex: 1, height: 16 }}
                  />
                );
              })}
            </div>
          </div>

          {/* Boxed Tempo Ladder */}
          <div className="atril-annex-block">
            <div className="section-label" style={{ marginBottom: '0.35rem' }}>
              ESCALERA DE TEMPO
            </div>
            <div className="tempo-ladder" style={{ gap: '0.35rem' }}>
              {stages.map((st, idx) => {
                const isAct = st.stage_id === currentStageId || (!currentStageId && idx === 0);
                return (
                  <React.Fragment key={st.stage_id}>
                    <span
                      className={`tempo-ladder-step ${isAct ? 'active' : ''}`}
                      style={{ padding: '0.25rem 0.5rem', fontSize: '0.8rem' }}
                    >
                      {st.stage_label} {Math.round(st.bpm * manualFactor)}
                    </span>
                    {idx < stages.length - 1 && <span aria-hidden="true">›</span>}
                  </React.Fragment>
                );
              })}
            </div>
          </div>

          {/* Manual Live Speed Slider */}
          <div className="atril-annex-block">
            <div className="row-between" style={{ marginBottom: '0.25rem' }}>
              <label htmlFor="manual-tempo-slider" className="section-label">
                VELOCIDAD EN VIVO
              </label>
              <span className="mono" style={{ fontWeight: 700, fontSize: '0.84rem', color: 'var(--petrol)' }}>
                {Math.round(manualFactor * 100)}%
              </span>
            </div>
            <div className="row" style={{ gap: '0.4rem' }}>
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

          {/* Compact Next Round Preview */}
          <div className="atril-annex-next">
            {nextRound ? (
              <>
                <div className="section-label">PRÓXIMO ROUND</div>
                <div style={{ fontSize: '0.84rem', fontWeight: 700, marginTop: '0.15rem' }}>
                  R{nextRound.slot} · {nextRound.label}
                </div>
                <div className="mono" style={{ fontSize: '0.78rem', color: 'var(--muted)' }}>
                  {nextRound.passes[0]?.bpm ?? 60} BPM · {PHASE_SHORT_LABELS[nextRound.phase]}
                </div>
              </>
            ) : (
              <>
                <div className="section-label">ÚLTIMO ROUND</div>
                <div style={{ fontSize: '0.82rem', color: 'var(--det-green-ink)', marginTop: '0.15rem' }}>
                  Al terminar pasás a tu resumen post-sesión.
                </div>
              </>
            )}
          </div>
        </aside>
      </div>

      {/* ROW 3: Fixed Bottom Transport Dock (ALWAYS visible above fold, zero scroll!) */}
      <footer className="atril-transport-dock" role="group" aria-label="Controles de reproducción del atril">
        <button
          type="button"
          className="btn btn-primary atril-dock-btn atril-dock-primary"
          data-testid="atril-play-pause"
          onClick={handleTogglePlayPause}
        >
          {isPlaying ? <Pause size={19} aria-hidden="true" /> : <Play size={19} aria-hidden="true" />}
          <span>{isPlaying ? 'Pausar' : pausedAtRoundSRef.current > 0 ? 'Reanudar' : 'Iniciar'}</span>
        </button>

        <button type="button" className="btn atril-dock-btn" onClick={handleRepeatStage}>
          <RotateCcw size={17} aria-hidden="true" />
          <span>Repetir etapa</span>
        </button>

        <button type="button" className="btn atril-dock-btn" onClick={handleSkipNext}>
          {stages.findIndex((s) => s.stage_id === currentStageId) < stages.length - 1 ? (
            <>
              <FastForward size={17} aria-hidden="true" />
              <span>Siguiente etapa</span>
            </>
          ) : (
            <>
              <SkipForward size={17} aria-hidden="true" />
              <span>Siguiente round</span>
            </>
          )}
        </button>

        <button
          type="button"
          className="btn atril-dock-btn atril-dock-valve"
          data-testid="atril-discomfort-valve"
          onClick={handleDiscomfortValve}
        >
          <AlertTriangle size={17} aria-hidden="true" />
          <span>Siento molestia</span>
        </button>

        <button
          type="button"
          className="btn atril-dock-btn"
          onClick={() => finishSession('stopped')}
        >
          <CheckSquare size={17} aria-hidden="true" />
          <span>Finalizar</span>
        </button>
      </footer>
    </div>
  );
};
