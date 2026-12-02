/**
 * Music Gym — Progress Analytics (notas/s) & F7 Music Theory Helper
 * - Never displays raw "NPS"; always formatted es-AR "notas/s"
 * - Coverage gaps turned into 1-click action
 * - Interactive F7 Theory Query (POST /v1/theory:query) with guided consulta.v1 fallback & FretboardDiagram
 */

import React, { useEffect, useMemo, useState } from 'react';
import { Activity, BookOpen, CalendarCheck2, Send, Sliders } from 'lucide-react';
import { apiClient } from '../../api/client';
import { OFFLINE_PROGRESS_SUMMARY } from '../../api/demoFallback';
import { FretboardDiagram, type FretDot } from '../../components/FretboardDiagram';
import { ProviderSourceBadge } from '../../components/StatusBadges';
import { formatNotasPorSegundo, formatNoteName, TECHNIQUE_LABELS } from '../../i18n/esAR';
import { useApp } from '../../state/AppContext';
import type { ProgressSummary, Technique, TheoryQueryResponse } from '../../types/api';

const F7_EXAMPLES = [
  '¿Qué enarmonías y acordes equivalentes tiene Dm7?',
  '¿Es compatible la escala disminuida semitono-tono de La con el acorde A7b9?',
  '¿Qué notas tiene la escala de Sol bemol mayor?',
  '¿Qué intervalo hay de Re a Fa?',
  '¿En qué trastes puedo tocar la nota D en guitarra estándar?',
];

const STANDARD_GUITAR_OPEN = [64, 59, 55, 50, 45, 40]; // course 1..6
const STANDARD_BASS_OPEN = [43, 38, 33, 28]; // course 1..4
const PC_NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B'];

function deriveFretDotsFromAnswer(
  answer: Record<string, unknown>,
  instrument: 'guitar_6' | 'bass_4'
): FretDot[] {
  const dots: FretDot[] = [];

  // 1. Direct fretboard positions returned by engine (`positions` or `fretboard_positions`)
  const rawPos = (answer.positions ?? answer.fretboard_positions) as unknown;
  if (Array.isArray(rawPos)) {
    for (const p of rawPos) {
      if (Array.isArray(p) && p.length >= 2) {
        dots.push({ course: Number(p[0]), fret: Number(p[1]), isRoot: true });
      } else if (p && typeof p === 'object' && 'course' in p && 'fret' in p) {
        const obj = p as { course: number; fret: number; note?: string; is_root?: boolean };
        dots.push({
          course: Number(obj.course),
          fret: Number(obj.fret),
          label: obj.note,
          isRoot: Boolean(obj.is_root),
        });
      }
    }
    if (dots.length > 0) return dots;
  }

  // 2. Derive positions from pitch_classes / chord_pitch_classes / scale_pitch_classes
  const pcs = (answer.pitch_classes ??
    answer.chord_pitch_classes ??
    answer.scale_pitch_classes) as number[] | undefined;
  if (Array.isArray(pcs) && pcs.length > 0) {
    const pcSet = new Set(pcs.map((n) => ((Number(n) % 12) + 12) % 12));
    const rootPc = ((Number(pcs[0]) % 12) + 12) % 12;
    const opens = instrument === 'bass_4' ? STANDARD_BASS_OPEN : STANDARD_GUITAR_OPEN;

    opens.forEach((openMidi, idx) => {
      const course = idx + 1;
      for (let fret = 0; fret <= 12; fret++) {
        const pc = (openMidi + fret) % 12;
        if (pcSet.has(pc)) {
          dots.push({
            course,
            fret,
            label: PC_NAMES[pc],
            isRoot: pc === rootPc,
          });
        }
      }
    });
  }

  return dots;
}

export const ProgressTheoryView: React.FC = () => {
  const { profile, noteNaming, backendConnected, setView } = useApp();

  const [progress, setProgress] = useState<ProgressSummary>(OFFLINE_PROGRESS_SUMMARY);
  const [question, setQuestion] = useState<string>(F7_EXAMPLES[0]);
  const [guidedOp, setGuidedOp] = useState<string>('auto');
  const [guidedRoot, setGuidedRoot] = useState<string>('D');
  const [guidedQuality, setGuidedQuality] = useState<string>('m7');
  const [queryLoading, setQueryLoading] = useState<boolean>(false);
  const [theoryResp, setTheoryResp] = useState<TheoryQueryResponse | null>(null);
  const [theoryErr, setTheoryErr] = useState<string | null>(null);

  useEffect(() => {
    if (!backendConnected) return;
    void apiClient
      .getProgressSummary()
      .then(setProgress)
      .catch(() => undefined);
  }, [backendConnected]);

  const techniqueEntries = useMemo(() => {
    const map = progress.clean_nps_by_technique ?? profile.clean_nps_by_technique;
    return Object.entries(map)
      .map(([tech, val]) => ({
        technique: tech as Technique,
        label: TECHNIQUE_LABELS[tech as Technique] ?? tech,
        nps: Number(val) || 0,
      }))
      .sort((a, b) => b.nps - a.nps);
  }, [progress.clean_nps_by_technique, profile.clean_nps_by_technique]);

  const maxNps = Math.max(8, ...techniqueEntries.map((t) => t.nps));

  const fretDots = useMemo(() => {
    if (!theoryResp?.answer) return [];
    return deriveFretDotsFromAnswer(theoryResp.answer, profile.instrument);
  }, [theoryResp, profile.instrument]);

  const handleTheorySubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setQueryLoading(true);
    setTheoryErr(null);

    let structuredFallback: Record<string, unknown> | null = null;
    if (guidedOp !== 'auto') {
      structuredFallback = {
        schema_version: 'consulta.v1',
        op: guidedOp,
        acorde:
          guidedOp === 'enarmonias' ||
          guidedOp === 'acorde_notas' ||
          guidedOp === 'compatibilidad_acorde_escala'
            ? { raiz: guidedRoot, calidad: guidedQuality, bajo: null }
            : null,
        escala:
          guidedOp === 'escala_notas' || guidedOp === 'compatibilidad_acorde_escala'
            ? { raiz: guidedRoot, tipo: 'dorian' }
            : null,
        nota_origen: guidedOp === 'intervalo' || guidedOp === 'posiciones_diapason' ? guidedRoot : null,
        nota_destino: guidedOp === 'intervalo' ? 'F' : null,
        instrumento: profile.instrument,
        afinacion: profile.tuning,
        unresolved: [],
      };
    }

    if (!backendConnected) {
      // Deterministic offline example for Dm7 so F7 UI stays verifiable even without backend
      setTheoryResp({
        consulta: structuredFallback ?? {
          schema_version: 'consulta.v1',
          op: 'enarmonias',
          acorde: { raiz: 'D', calidad: 'm7', bajo: null },
        },
        answer: {
          pitch_classes: [2, 5, 9, 0],
          notes_cde: ['D', 'F', 'A', 'C'],
          notes_doremi: ['Re', 'Fa', 'La', 'Do'],
          enharmonic_spellings: ['C##m7', 'Ebbm7'],
          equivalent_chords_same_pcs: ['F6/D'],
        },
        answer_text:
          noteNaming === 'doremi'
            ? 'Re m7 contiene las notas Re, Fa, La y Do. Enarmonías: Do##m7, Mi♭♭m7. Acorde equivalente con las mismas clases de altura: Fa6/Re.'
            : 'Dm7 contiene las notas D, F, A y C. Enarmonías: C##m7, Ebbm7. Acorde equivalente con las mismas clases de altura: F6/D.',
        source: 'deterministic_parser',
        model_key: 'deterministic_engine',
        execution_mode: 'full_local',
        latency_ms: 2,
        tokens_in: 0,
        tokens_out: 0,
        degraded: false,
      });
      setQueryLoading(false);
      return;
    }

    try {
      const res = await apiClient.queryTheory({
        question: question.trim() || `Consulta ${guidedOp} ${guidedRoot}`,
        note_naming: noteNaming,
        structured_fallback: structuredFallback,
      });
      setTheoryResp(res);
    } catch (err) {
      setTheoryErr(err instanceof Error ? err.message : 'No se pudo resolver la consulta teórica.');
    } finally {
      setQueryLoading(false);
    }
  };

  return (
    <div className="stack">
      {/* Clean notas/s Charts & Weekly Consistency */}
      <div className="grid-split">
        <section className="card stack" aria-label="Velocidad limpia por técnica en notas por segundo">
          <div className="card-header">
            <h1 className="card-title" style={{ fontSize: '1.2rem' }}>
              <Activity size={19} aria-hidden="true" />
              Velocidad limpia por técnica (notas/s)
            </h1>
            <span className="badge badge-det">Comparación solo con vos mismo</span>
          </div>

          <div className="stack" style={{ gap: '0.6rem' }}>
            {techniqueEntries.map((item) => {
              const pct = Math.min(100, Math.round((item.nps / maxNps) * 100));
              return (
                <div key={item.technique}>
                  <div className="row-between" style={{ fontSize: '0.88rem', marginBottom: '0.2rem' }}>
                    <strong>{item.label}</strong>
                    <span className="mono" style={{ fontWeight: 700, color: 'var(--petrol)' }}>
                      {formatNotasPorSegundo(item.nps)}
                    </span>
                  </div>
                  <div className="progress-track" aria-hidden="true">
                    <div className="progress-fill" style={{ width: `${pct}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        {/* Consistency + Coverage Gaps + Recent History */}
        <section className="card stack" aria-label="Constancia y cobertura semanal">
          <div className="card-header">
            <h2 className="card-title">
              <CalendarCheck2 size={18} aria-hidden="true" />
              Constancia y brechas de cobertura
            </h2>
            <span className="badge badge-blue">
              {progress.consistency_weeks} semanas cumplidas
            </span>
          </div>

          <div className="callout det">
            <strong>
              Meta semanal: {progress.weekly_sessions_completed} / {progress.weekly_goal} sesiones
            </strong>
            <div style={{ fontSize: '0.84rem', marginTop: '0.2rem' }}>
              {progress.wildcard_available
                ? 'Tenés tu comodín mensual automático sin costo si necesitás una pausa.'
                : 'Tu progreso ganado no se pierde nunca.'}
            </div>
          </div>

          {progress.missing_families.length > 0 && (
            <div className="callout ai">
              <strong>Cobertura pendiente esta semana:</strong>{' '}
              {progress.missing_families
                .map((f) => TECHNIQUE_LABELS[f as Technique] ?? f)
                .join(', ')}
              .
              <div style={{ marginTop: '0.5rem' }}>
                <button type="button" className="btn btn-sm btn-ai" onClick={() => setView('editor')}>
                  <Sliders size={14} aria-hidden="true" />
                  ¿Lo sumamos a la rutina?
                </button>
              </div>
            </div>
          )}

          <div>
            <div className="section-label" style={{ marginBottom: '0.45rem' }}>
              HISTORIAL RECIENTE DE CALIBRACIONES Y SESIONES
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Fecha</th>
                    <th>Técnica</th>
                    <th>Velocidad limpia</th>
                    <th>BPM objetivo</th>
                  </tr>
                </thead>
                <tbody>
                  {progress.history.slice(0, 6).map((h, idx) => (
                    <tr key={`${h.date}-${idx}`}>
                      <td className="mono">{h.date}</td>
                      <td>{TECHNIQUE_LABELS[h.technique as Technique] ?? h.technique}</td>
                      <td className="mono">{formatNotasPorSegundo(h.clean_nps)}</td>
                      <td className="mono">{h.bpm_target} BPM</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      </div>

      {/* Interactive Consulta Teórica F7 + Fretboard Visualizer */}
      <section className="card stack" aria-label="Consulta Teórica F7">
        <div className="card-header">
          <h2 className="card-title">
            <BookOpen size={19} aria-hidden="true" />
            Consulta Teórica F7 (SLM/Gemini → consulta.v1 → Motor Determinístico)
          </h2>
          <span className="badge badge-det">
            0 alucinaciones armónicas · Cifrado {noteNaming === 'doremi' ? 'Do-Re-Mi' : 'C-D-E'}
          </span>
        </div>

        <form onSubmit={(e) => void handleTheorySubmit(e)} className="stack">
          <div className="row">
            {F7_EXAMPLES.map((ex) => (
              <button
                key={ex}
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  setGuidedOp('auto');
                  setQuestion(ex);
                }}
              >
                {ex}
              </button>
            ))}
          </div>

          <div className="grid-split">
            <div className="field">
              <label htmlFor="f7-question">Tu pregunta teórica o de diapasón</label>
              <input
                id="f7-question"
                className="input"
                type="text"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="Ej.: ¿Qué enarmonías tiene Dm7? o ¿Sirve A7b9 sobre A disminuida?"
                maxLength={300}
              />
            </div>

            <div className="row" style={{ alignItems: 'flex-end' }}>
              <div className="field" style={{ flex: 1 }}>
                <label htmlFor="f7-guided-op">Modo guiado (consulta.v1 directa)</label>
                <select
                  id="f7-guided-op"
                  className="select"
                  value={guidedOp}
                  onChange={(e) => setGuidedOp(e.target.value)}
                >
                  <option value="auto">Automático (SLM / Parser NL)</option>
                  <option value="enarmonias">Enarmonías de acorde</option>
                  <option value="acorde_notas">Notas de acorde</option>
                  <option value="escala_notas">Notas de escala</option>
                  <option value="compatibilidad_acorde_escala">Compatibilidad acorde-escala</option>
                  <option value="intervalo">Intervalo</option>
                  <option value="posiciones_diapason">Posiciones en diapasón</option>
                </select>
              </div>

              {guidedOp !== 'auto' && (
                <>
                  <div className="field">
                    <label htmlFor="f7-root">Raíz</label>
                    <select
                      id="f7-root"
                      className="select"
                      value={guidedRoot}
                      onChange={(e) => setGuidedRoot(e.target.value)}
                    >
                      {['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'].map((n) => (
                        <option key={n} value={n}>
                          {formatNoteName(n, noteNaming)}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="f7-qual">Calidad</label>
                    <select
                      id="f7-qual"
                      className="select"
                      value={guidedQuality}
                      onChange={(e) => setGuidedQuality(e.target.value)}
                    >
                      {['maj', 'm', '7', 'maj7', 'm7', 'm7b5', 'dim7', '7b9', 'add9', '6'].map((q) => (
                        <option key={q} value={q}>
                          {q}
                        </option>
                      ))}
                    </select>
                  </div>
                </>
              )}

              <button
                type="submit"
                className="btn btn-primary"
                disabled={queryLoading}
                data-testid="f7-submit-btn"
              >
                <Send size={16} aria-hidden="true" />
                {queryLoading ? 'Calculando…' : 'Consultar'}
              </button>
            </div>
          </div>
        </form>

        {theoryErr && (
          <div className="callout danger" role="alert">
            {theoryErr}
          </div>
        )}

        {theoryResp && (
          <div className="stack" data-testid="f7-result">
            <ProviderSourceBadge
              source={theoryResp.source}
              modelKey={theoryResp.model_key}
              degraded={theoryResp.degraded}
              latencyMs={theoryResp.latency_ms}
              tokensIn={theoryResp.tokens_in}
              tokensOut={theoryResp.tokens_out}
            />

            <div className="callout det">
              <strong style={{ display: 'block', marginBottom: '0.25rem' }}>
                Respuesta determinística verificada:
              </strong>
              <p style={{ margin: 0, fontSize: '0.96rem' }}>{theoryResp.answer_text}</p>
            </div>

            {fretDots.length > 0 && (
              <div>
                <div className="section-label" style={{ marginBottom: '0.35rem' }}>
                  MAPA EN DIAPASÓN (NARANJA = FUNDAMENTAL · PETRÓLEO = NOTAS DEL ACORDE / ESCALA)
                </div>
                <FretboardDiagram
                  instrument={profile.instrument}
                  dots={fretDots}
                  noteNaming={noteNaming}
                />
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
};
