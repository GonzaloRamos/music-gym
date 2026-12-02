import React, { useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle2, Compass, Play, Square, Volume2 } from 'lucide-react';
import { apiClient } from '../../api/client';
import { sharedAudioEngine } from '../../audio/audioEngine';
import { npsFromBpm } from '../../engine';
import {
  formatNotasPorSegundo,
  INSTRUMENT_LABELS,
  LEVEL_LABELS,
  SUBDIV_LABELS,
  TECHNIQUE_LABELS,
  TUNING_LABELS,
} from '../../i18n/esAR';
import { useApp } from '../../state/AppContext';
import type {
  CalibrationResult,
  InstrumentType,
  SkillLevel,
  Technique,
  TuningName,
} from '../../types/api';

const GOAL_CHIPS = [
  'Quiero velocidad en púa alternada para rock/metal; 30 min',
  'Mejorar precisión en legato y cambio de cuerdas; 20 min',
  'Consolidar fundamentos de bajo eléctrico; 30 min',
  'Mantener técnica limpia sin sobrecargar tendones; 15 min',
];

export const OnboardingRampView: React.FC = () => {
  const { profile, backendConnected, refreshProfile, refreshRoutines, setView } = useApp();

  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [instrument, setInstrument] = useState<InstrumentType>(profile.instrument);
  const [tuning, setTuning] = useState<TuningName>(profile.tuning);
  const [level, setLevel] = useState<SkillLevel>(profile.level);
  const [minutesPerDay, setMinutesPerDay] = useState<number>(profile.minutes_per_day);
  const [weeklyGoal, setWeeklyGoal] = useState<number>(profile.weekly_goal_sessions);
  const [goalText, setGoalText] = useState<string>(GOAL_CHIPS[0]);
  const [savingSetup, setSavingSetup] = useState<boolean>(false);
  const [setupSavedMsg, setSetupSavedMsg] = useState<string | null>(null);

  // Ramp Calibration Test (+4 BPM every 8 bars)
  const [rampTechnique, setRampTechnique] = useState<Technique>('alt_picking');
  const [rampSubdiv, setRampSubdiv] = useState<2 | 3 | 4 | 6>(4);
  const [rampRunning, setRampRunning] = useState<boolean>(false);
  const [rampBpm, setRampBpm] = useState<number>(60);
  const [rampBar, setRampBar] = useState<number>(1);
  const [rampBeat, setRampBeat] = useState<number>(1);
  const [calibrationResult, setCalibrationResult] = useState<CalibrationResult | null>(null);

  const beatCountRef = useRef<number>(0);
  const currentBpmRef = useRef<number>(60);

  const stopRampAndCommit = useCallback(async () => {
    if (!rampRunning) return;
    sharedAudioEngine.stop();
    setRampRunning(false);
    const cutoffBpm = currentBpmRef.current;
    const cleanBpm = Math.max(30, cutoffBpm - 4);
    const cleanNps = npsFromBpm(cleanBpm, rampSubdiv);

    if (backendConnected) {
      try {
        const res = await apiClient.commitCalibration({
          technique: rampTechnique,
          cutoff_bpm: cutoffBpm,
          subdiv: rampSubdiv,
        });
        setCalibrationResult(res);
        await refreshProfile();
        return;
      } catch {
        // fall through to deterministic local calculation
      }
    }

    setCalibrationResult({
      technique: rampTechnique,
      clean_bpm: cleanBpm,
      clean_nps: cleanNps,
      message: `Tu tempo limpio en ${TECHNIQUE_LABELS[rampTechnique]}: ${formatNotasPorSegundo(cleanNps)} (${cleanBpm} BPM en ${SUBDIV_LABELS[rampSubdiv]}).`,
    });
  }, [rampRunning, rampSubdiv, rampTechnique, backendConnected, refreshProfile]);

  const startRampTest = async () => {
    setCalibrationResult(null);
    const startBpm = level === 'beginner' ? 52 : level === 'advanced' ? 84 : 64;
    currentBpmRef.current = startBpm;
    beatCountRef.current = 0;
    setRampBpm(startBpm);
    setRampBar(1);
    setRampBeat(1);
    setRampRunning(true);
    await sharedAudioEngine.startMetronomeOnly(startBpm, 4, 4);
  };

  useEffect(() => {
    if (!rampRunning) return;
    const unsub = sharedAudioEngine.onBeat((ev) => {
      if (ev.isCountIn) return;
      beatCountRef.current += 1;
      const totalBeats = beatCountRef.current;
      const barInStep = (Math.floor((totalBeats - 1) / 4) % 8) + 1;
      setRampBeat(ev.beat);
      setRampBar(barInStep);

      // Every 8 bars (32 beats in 4/4), increment +4 BPM
      if (totalBeats > 1 && (totalBeats - 1) % 32 === 0) {
        const nextBpm = Math.min(260, currentBpmRef.current + 4);
        currentBpmRef.current = nextBpm;
        setRampBpm(nextBpm);
        sharedAudioEngine.setTempo(nextBpm, 1.0);
        sharedAudioEngine.triggerTransitionCue('stage', `${nextBpm}`);
      }
    });

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.code === 'Space' || e.code === 'ArrowRight' || e.code === 'Enter') {
        e.preventDefault();
        void stopRampAndCommit();
      }
    };
    window.addEventListener('keydown', onKeyDown);

    return () => {
      unsub();
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [rampRunning, stopRampAndCommit]);

  useEffect(() => {
    return () => {
      sharedAudioEngine.stop();
    };
  }, []);

  const handleSaveProfileAndPlan = async () => {
    setSavingSetup(true);
    setSetupSavedMsg(null);
    try {
      if (backendConnected) {
        await apiClient.updateProfile({
          instrument,
          tuning,
          level,
          minutes_per_day: minutesPerDay,
          weekly_goal_sessions: weeklyGoal,
        });
        await refreshProfile();
        if (goalText.trim().length >= 3) {
          // Kick off AI plan in background without blocking the musician!
          void apiClient
            .generateRoutine({
              prompt: goalText.trim(),
              instrument,
              tuning,
              strategy: 'auto',
              locale: 'es-AR',
            })
            .then(() => refreshRoutines())
            .catch(() => undefined);
        }
      }
      setSetupSavedMsg(
        'Perfil actualizado. Si pediste un plan personalizado, se genera en segundo plano sin frenarte.'
      );
      setStep(3);
    } finally {
      setSavingSetup(false);
    }
  };

  return (
    <div className="stack">
      <div className="card">
        <div className="card-header">
          <h1 className="card-title" style={{ fontSize: '1.25rem' }}>
            <Compass size={20} aria-hidden="true" />
            Configuración inicial y Test de Rampa
          </h1>
          <div className="row">
            {([1, 2, 3] as const).map((n) => (
              <button
                key={n}
                type="button"
                className={`btn btn-sm ${step === n ? 'btn-primary' : ''}`}
                onClick={() => setStep(n)}
              >
                {n}. {n === 1 ? 'Instrumento y nivel' : n === 2 ? 'Objetivo' : 'Test de Rampa'}
              </button>
            ))}
          </div>
        </div>

        {/* Step 1: Instrument, Tuning, Level with audible previews */}
        {step === 1 && (
          <div className="stack">
            <div className="grid-2">
              <div className="field">
                <label htmlFor="onb-instrument">Instrumento</label>
                <select
                  id="onb-instrument"
                  className="select"
                  value={instrument}
                  onChange={(e) => {
                    const next = e.target.value as InstrumentType;
                    setInstrument(next);
                    if (next === 'bass_4') {
                      setTuning('bass_4_standard');
                      setRampTechnique('bass_fundamentals');
                    } else if (tuning === 'bass_4_standard') {
                      setTuning('E_standard');
                      setRampTechnique('alt_picking');
                    }
                  }}
                >
                  <option value="guitar_6">{INSTRUMENT_LABELS.guitar_6}</option>
                  <option value="bass_4">{INSTRUMENT_LABELS.bass_4}</option>
                </select>
              </div>

              <div className="field">
                <label htmlFor="onb-tuning">Afinación</label>
                <select
                  id="onb-tuning"
                  className="select"
                  value={tuning}
                  onChange={(e) => setTuning(e.target.value as TuningName)}
                >
                  {instrument === 'bass_4' ? (
                    <option value="bass_4_standard">{TUNING_LABELS.bass_4_standard}</option>
                  ) : (
                    <>
                      <option value="E_standard">{TUNING_LABELS.E_standard}</option>
                      <option value="Eb_standard">{TUNING_LABELS.Eb_standard}</option>
                      <option value="D_standard">{TUNING_LABELS.D_standard}</option>
                      <option value="drop_D">{TUNING_LABELS.drop_D}</option>
                    </>
                  )}
                </select>
              </div>
            </div>

            <div className="field">
              <label>Nivel actual (escuchá los ejemplos de referencia antes de elegir)</label>
              <div className="grid-3">
                {(['beginner', 'intermediate', 'advanced'] as const).map((lvl) => (
                  <div
                    key={lvl}
                    className="card"
                    style={{
                      padding: '0.85rem',
                      borderColor: level === lvl ? 'var(--petrol)' : 'var(--line)',
                      borderWidth: level === lvl ? 2 : 1,
                      background: level === lvl ? 'var(--petrol-soft)' : 'var(--surface-card)',
                    }}
                  >
                    <div className="row-between" style={{ marginBottom: '0.4rem' }}>
                      <strong>{LEVEL_LABELS[lvl]}</strong>
                      <span className="mono" style={{ fontSize: '0.78rem', color: 'var(--muted)' }}>
                        {lvl === 'beginner' ? '≤ 100 mm' : lvl === 'intermediate' ? '≤ 110 mm' : '≤ 125 mm'}
                      </span>
                    </div>
                    <p style={{ margin: '0 0 0.65rem', fontSize: '0.82rem', color: 'var(--ink-secondary)' }}>
                      {lvl === 'beginner'
                        ? 'Posiciones cómodas, control de pulso y 3–4 notas/s.'
                        : lvl === 'intermediate'
                          ? 'Escalas 3NPS, legato y alternada estable a 5–7 notas/s.'
                          : 'Desplazamientos amplios, sweep y exigencia 8+ notas/s.'}
                    </p>
                    <div className="row">
                      <button
                        type="button"
                        className={`btn btn-sm ${level === lvl ? 'btn-primary' : ''}`}
                        onClick={() => setLevel(lvl)}
                      >
                        {level === lvl ? 'Elegido' : 'Elegir'}
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => void sharedAudioEngine.playLevelPreview(lvl)}
                      >
                        <Volume2 size={14} aria-hidden="true" />
                        Escuchar
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="row" style={{ justifyContent: 'flex-end' }}>
              <button type="button" className="btn btn-primary" onClick={() => setStep(2)}>
                Continuar a objetivo
              </button>
            </div>
          </div>
        )}

        {/* Step 2: Daily minutes, weekly goal & free-text objective */}
        {step === 2 && (
          <div className="stack">
            <div className="grid-2">
              <div className="field">
                <label htmlFor="onb-mins">Minutos por sesión ({minutesPerDay} min)</label>
                <input
                  id="onb-mins"
                  type="range"
                  min={10}
                  max={120}
                  step={5}
                  value={minutesPerDay}
                  onChange={(e) => setMinutesPerDay(Number(e.target.value))}
                />
                <span style={{ fontSize: '0.8rem', color: 'var(--muted)' }}>
                  Mantiene siempre proporciones equilibradas de calor, núcleo y vuelta a la calma.
                </span>
              </div>

              <div className="field">
                <label htmlFor="onb-weekly">Meta semanal (constancia no punitiva)</label>
                <select
                  id="onb-weekly"
                  className="select"
                  value={weeklyGoal}
                  onChange={(e) => setWeeklyGoal(Number(e.target.value))}
                >
                  {[2, 3, 4, 5, 6].map((d) => (
                    <option key={d} value={d}>
                      {d} sesiones por semana
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="field">
              <label htmlFor="onb-goal">Tu objetivo (elegí un atajo o escribilo con tus palabras)</label>
              <div className="row" style={{ marginBottom: '0.35rem' }}>
                {GOAL_CHIPS.map((chip) => (
                  <button
                    key={chip}
                    type="button"
                    className="btn btn-sm"
                    onClick={() => setGoalText(chip)}
                  >
                    {chip}
                  </button>
                ))}
              </div>
              <textarea
                id="onb-goal"
                className="textarea"
                value={goalText}
                onChange={(e) => setGoalText(e.target.value)}
                maxLength={600}
              />
            </div>

            <div className="row-between">
              <button type="button" className="btn" onClick={() => setStep(1)}>
                Volver
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={savingSetup}
                onClick={() => void handleSaveProfileAndPlan()}
              >
                {savingSetup ? 'Guardando…' : 'Guardar y pasar al Test de Rampa'}
              </button>
            </div>
          </div>
        )}

        {/* Step 3: Interactive Ramp Calibration Test (+4 BPM / 8 bars) */}
        {step === 3 && (
          <div className="stack">
            {setupSavedMsg && (
              <div className="callout det" role="status">
                {setupSavedMsg}
              </div>
            )}

            <div className="callout">
              <strong>Calibración como en el gimnasio (+4 BPM cada 8 compases):</strong> tocá el patrón al pulso del metrónomo.
              Cuando deje de salir limpio, <strong>pisá el pedal, apretá Barra Espaciadora o tocá el botón «Cortar aquí»</strong>.
              Tu tempo limpio queda fijado en el escalón anterior al corte.
            </div>

            <div className="grid-2">
              <div className="field">
                <label htmlFor="ramp-tech">Técnica a calibrar</label>
                <select
                  id="ramp-tech"
                  className="select"
                  value={rampTechnique}
                  disabled={rampRunning}
                  onChange={(e) => setRampTechnique(e.target.value as Technique)}
                >
                  {Object.entries(TECHNIQUE_LABELS).map(([k, lbl]) => (
                    <option key={k} value={k}>
                      {lbl}
                    </option>
                  ))}
                </select>
              </div>

              <div className="field">
                <label htmlFor="ramp-subdiv">Subdivisión</label>
                <select
                  id="ramp-subdiv"
                  className="select"
                  value={rampSubdiv}
                  disabled={rampRunning}
                  onChange={(e) => setRampSubdiv(Number(e.target.value) as 2 | 3 | 4 | 6)}
                >
                  <option value={2}>Corcheas (2 notas/pulso)</option>
                  <option value={3}>Tresillos (3 notas/pulso)</option>
                  <option value={4}>Semicorcheas (4 notas/pulso)</option>
                  <option value={6}>Seisillos (6 notas/pulso)</option>
                </select>
              </div>
            </div>

            <div className="atril-timer-box">
              <div className="section-label">ESCALÓN ACTUAL DE RAMPA</div>
              <div className="atril-timer-digits" data-testid="ramp-bpm">
                {rampBpm} <span style={{ fontSize: '1.35rem' }}>BPM</span>
              </div>
              <div className="mono" style={{ fontSize: '1.1rem', color: 'var(--petrol)', marginTop: '0.25rem' }}>
                {formatNotasPorSegundo(npsFromBpm(rampBpm, rampSubdiv))} · Compás {rampBar} de 8 · Pulso {rampBeat}/4
              </div>

              <div className="row" style={{ justifyContent: 'center', marginTop: '1rem' }}>
                {!rampRunning ? (
                  <button
                    type="button"
                    className="btn btn-primary btn-hero"
                    onClick={() => void startRampTest()}
                  >
                    <Play size={20} aria-hidden="true" />
                    Iniciar rampa (+4 BPM / 8 compases)
                  </button>
                ) : (
                  <button
                    type="button"
                    className="btn btn-ai btn-hero"
                    data-testid="ramp-stop-btn"
                    onClick={() => void stopRampAndCommit()}
                  >
                    <Square size={20} aria-hidden="true" />
                    Dejó de salir limpio · Cortar aquí (Espacio / Pedal)
                  </button>
                )}
              </div>
            </div>

            {calibrationResult && (
              <div className="callout det" role="status" data-testid="calibration-result">
                <div className="row-between">
                  <strong className="row" style={{ gap: '0.4rem' }}>
                    <CheckCircle2 size={18} aria-hidden="true" />
                    Calibración guardada en tu perfil técnico
                  </strong>
                  <span className="badge badge-det mono">
                    {calibrationResult.clean_bpm} BPM · {formatNotasPorSegundo(calibrationResult.clean_nps)}
                  </span>
                </div>
                <p style={{ margin: '0.35rem 0 0.65rem' }}>{calibrationResult.message}</p>
                <div className="row">
                  <button type="button" className="btn btn-primary" onClick={() => setView('player')}>
                    Aceptar e ir al atril
                  </button>
                  <button type="button" className="btn" onClick={() => setView('home')}>
                    Volver al inicio
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
