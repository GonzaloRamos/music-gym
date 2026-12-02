/**
 * Music Gym — ADR-15 TypeScript Engine Mirror: Duration Rescaler & Cycle Quantizer
 * Exact parity with contracts/ENGINE_ABI.md §2.4 & contracts/golden/engine_vectors.json.
 */

import type { InvariantViolation, ManifestRound } from '../types/api';

export interface RescaleRoundInput {
  id: string;
  duration_s: number;
  min_s: number;
  priority: number;
  locked: boolean;
}

export interface RescalePhaseResult {
  durations_s: number[];
  lambda: number;
  dropped_ids: string[];
  kept_ids: string[];
}

export function rescalePhaseDurations(
  rounds: RescaleRoundInput[],
  phaseBudgetS: number
): RescalePhaseResult {
  const active = rounds.map((r) => ({ ...r }));
  const droppedIds: string[] = [];

  // 1. Drop lowest-priority (highest priority number) unlocked rounds while sum(min_s) > B
  while (active.reduce((acc, r) => acc + r.min_s, 0) > phaseBudgetS) {
    let dropIdx = -1;
    let worstPriority = -Infinity;
    for (let i = 0; i < active.length; i++) {
      if (!active[i].locked && active[i].priority >= worstPriority) {
        worstPriority = active[i].priority;
        dropIdx = i;
      }
    }
    if (dropIdx === -1) break;
    const [removed] = active.splice(dropIdx, 1);
    droppedIds.push(removed.id);
  }

  if (active.length === 0) {
    return { durations_s: [], lambda: 0, dropped_ids: droppedIds, kept_ids: [] };
  }

  // 2. Compute lambda
  const sumMin = active.reduce((acc, r) => acc + r.min_s, 0);
  const sumDur = active.reduce((acc, r) => acc + r.duration_s, 0);
  const denom = sumDur - sumMin;
  const lambda = denom === 0 ? 0.0 : (phaseBudgetS - sumMin) / denom;

  // 3. Largest-remainder integer quantization (tie-break by smallest index)
  const raws = active.map((r) => r.min_s + (r.duration_s - r.min_s) * lambda);
  const floors = raws.map((v) => Math.floor(v));
  const remainder = Math.round(phaseBudgetS - floors.reduce((acc, v) => acc + v, 0));

  const ranked = raws
    .map((v, idx) => ({ idx, frac: v - floors[idx] }))
    .sort((a, b) => {
      if (Math.abs(b.frac - a.frac) > 1e-12) return b.frac - a.frac;
      return a.idx - b.idx;
    });

  const durations = [...floors];
  for (let k = 0; k < Math.max(0, remainder) && k < ranked.length; k++) {
    durations[ranked[k].idx] += 1;
  }

  return {
    durations_s: durations,
    lambda: Number(lambda.toFixed(6)),
    dropped_ids: droppedIds,
    kept_ids: active.map((r) => r.id),
  };
}

export interface CycleQuantizationResult {
  cycle_s: number;
  passes: number;
  actual_s: number;
  remainder_s: number;
}

export function quantizeBlockCycles(
  blockDurationS: number,
  countinS: number,
  notesPerCycle: number,
  bpm: number,
  subdiv: number
): CycleQuantizationResult {
  const cycleS = notesPerCycle * (60.0 / (bpm * subdiv));
  const passes = Math.max(1, Math.floor((blockDurationS - countinS) / cycleS));
  const actualS = countinS + passes * cycleS;
  const remainderS = blockDurationS - actualS;
  return {
    cycle_s: Number(cycleS.toFixed(6)),
    passes,
    actual_s: Number(actualS.toFixed(6)),
    remainder_s: Number(remainderS.toFixed(6)),
  };
}

/**
 * Live client-side I1-I11 preview check for immediate editor feedback
 * (authoritative validation always runs on backend music_engine before commit).
 */
export function validateRoundsPreview(
  rounds: ManifestRound[],
  targetTotalS: number,
  painRestricted: boolean
): InvariantViolation[] {
  const violations: InvariantViolation[] = [];
  if (rounds.length === 0) {
    violations.push({
      code: 'I1_PHASE_ORDER_OR_RANGE',
      path: 'rounds',
      message: 'La rutina debe tener al menos un round.',
    });
    return violations;
  }

  // I1: Phase order warmup -> core -> cooldown & range 10..120 min
  const phaseRank: Record<string, number> = { warmup: 0, core: 1, cooldown: 2 };
  let lastRank = -1;
  for (const r of rounds) {
    const rank = phaseRank[r.phase] ?? 1;
    if (rank < lastRank) {
      violations.push({
        code: 'I1_PHASE_ORDER_OR_RANGE',
        path: `rounds[${r.slot}]`,
        message: 'Las fases deben respetar el orden: Entrada en calor → Núcleo → Vuelta a la calma.',
      });
      break;
    }
    lastRank = rank;
  }
  if (targetTotalS < 600 || targetTotalS > 7200) {
    violations.push({
      code: 'I1_PHASE_ORDER_OR_RANGE',
      path: 'total_duration_s',
      message: 'La duración total debe estar entre 10 y 120 minutos.',
    });
  }

  // I2: Warmup >= 120s (17%-27%), Cooldown >= 60s (7%-15%)
  const wuS = rounds.filter((r) => r.phase === 'warmup').reduce((a, r) => a + r.duration_s, 0);
  const cdS = rounds.filter((r) => r.phase === 'cooldown').reduce((a, r) => a + r.duration_s, 0);
  const totalS = rounds.reduce((a, r) => a + r.duration_s, 0);
  const wuPct = totalS > 0 ? (wuS / totalS) * 100 : 0;
  const cdPct = totalS > 0 ? (cdS / totalS) * 100 : 0;
  if (wuS < 120 || wuPct < 17 || wuPct > 27) {
    violations.push({
      code: 'I2_PHASE_PROPORTION',
      path: 'phase_breakdown.warmup',
      message: `La entrada en calor es ${Math.round(wuS / 60)} min (${wuPct.toFixed(0)}%); debe ser ≥ 2 min y entre 17% y 27%.`,
    });
  }
  if (cdS < 60 || cdPct < 7 || cdPct > 15) {
    violations.push({
      code: 'I2_PHASE_PROPORTION',
      path: 'phase_breakdown.cooldown',
      message: `La vuelta a la calma es ${Math.round(cdS / 60)} min (${cdPct.toFixed(0)}%); debe ser ≥ 1 min y entre 7% y 15%.`,
    });
  }

  // I5: Max 10 min (600s) consecutive high intensity
  let highStreak = 0;
  for (const r of rounds) {
    if (r.high_intensity) {
      highStreak += r.duration_s;
      if (highStreak > 600) {
        violations.push({
          code: 'I5_INTENSITY_LOAD',
          path: `rounds[${r.slot}]`,
          message: `Hay ${Math.round(highStreak / 60)} min seguidos de alta intensidad (tope: 10 min). Sumá un round suave.`,
        });
        break;
      }
    } else {
      highStreak = 0;
    }
  }

  // I10: Human tempo limit <= 300 BPM / <= 20 notas/s
  for (const r of rounds) {
    for (const p of r.passes) {
      if (p.bpm > 300 || p.nps > 20) {
        violations.push({
          code: 'I10_HUMAN_TEMPO_LIMIT',
          path: `rounds[${r.slot}]`,
          message: `El round "${r.label}" supera el límite fisiológico (300 BPM / 20 notas/s).`,
        });
        break;
      }
    }
  }

  // I11: Pain safety
  if (painRestricted && rounds.some((r) => r.high_intensity)) {
    violations.push({
      code: 'I11_PAIN_SAFETY',
      path: 'rounds',
      message: 'Hay rounds de alta intensidad activos con restricción por molestia.',
    });
  }

  return violations;
}
