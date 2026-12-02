/**
 * Music Gym — ADR-15 TypeScript Engine Mirror: Real-Time Cursor Sync
 * Zero Verovio SVG re-render on manual tempo changes: scales effectiveT = tAudibleS * manualFactor.
 * Validated against contracts/golden/engine_vectors.json (`cursor_sync_mirror`).
 */

export interface CursorPass {
  pass_index: number;
  stage_id: string;
  stage_label: string;
  bpm: number;
  t0_s: number;
  t1_s: number;
  beats: number;
}

export interface CursorNote {
  note_id: string;
  tab_note_id: string;
  qstamp: number;
  qdur: number;
}

export interface CursorLookupResult {
  passIndex: number;
  stageId: string;
  stageLabel: string;
  bpm: number;
  effectiveBpm: number;
  qstamp: number;
  activeNoteId: string | null;
  activeTabNoteId: string | null;
  progressInPass: number;
}

/**
 * Binary search over sorted passes (`t0_s <= effectiveT < t1_s`) and notes (`qstamp <= q`).
 */
export function cursorLookup(
  passes: CursorPass[],
  notes: CursorNote[],
  tAudibleS: number,
  manualFactor = 1.0
): CursorLookupResult {
  if (passes.length === 0) {
    return {
      passIndex: 0,
      stageId: '',
      stageLabel: 'Continuo',
      bpm: 60,
      effectiveBpm: Math.round(60 * manualFactor),
      qstamp: 0,
      activeNoteId: notes[0]?.note_id ?? null,
      activeTabNoteId: notes[0]?.tab_note_id ?? null,
      progressInPass: 0,
    };
  }

  const safeFactor = Math.max(0.25, Math.min(2.0, manualFactor));
  const effectiveT = Math.max(0, tAudibleS * safeFactor);

  // Binary search pass where pass.t0_s <= effectiveT < pass.t1_s
  let lo = 0;
  let hi = passes.length - 1;
  let foundIdx = passes.length - 1;

  if (effectiveT < passes[0].t0_s) {
    foundIdx = 0;
  } else {
    while (lo <= hi) {
      const mid = (lo + hi) >>> 1;
      const p = passes[mid];
      if (effectiveT < p.t0_s) {
        hi = mid - 1;
      } else if (effectiveT >= p.t1_s) {
        lo = mid + 1;
      } else {
        foundIdx = mid;
        break;
      }
    }
  }

  const pass = passes[foundIdx];
  const dt = Math.max(0, effectiveT - pass.t0_s);
  const rawQ = (dt * pass.bpm) / 60.0;
  const qstamp = Number(rawQ.toFixed(4));
  const passDur = Math.max(0.001, pass.t1_s - pass.t0_s);
  const progressInPass = Math.max(0, Math.min(1, dt / passDur));

  // Binary search latest note with note.qstamp <= qstamp
  let activeNote: CursorNote | null = null;
  if (notes.length > 0) {
    let nLo = 0;
    let nHi = notes.length - 1;
    let nIdx = 0;
    while (nLo <= nHi) {
      const mid = (nLo + nHi) >>> 1;
      if (notes[mid].qstamp <= rawQ + 1e-6) {
        nIdx = mid;
        nLo = mid + 1;
      } else {
        nHi = mid - 1;
      }
    }
    activeNote = notes[nIdx];
  }

  return {
    passIndex: pass.pass_index,
    stageId: pass.stage_id,
    stageLabel: pass.stage_label,
    bpm: pass.bpm,
    effectiveBpm: Math.round(pass.bpm * safeFactor),
    qstamp,
    activeNoteId: activeNote?.note_id ?? null,
    activeTabNoteId: activeNote?.tab_note_id ?? null,
    progressInPass,
  };
}
