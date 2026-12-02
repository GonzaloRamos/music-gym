/**
 * Music Gym — ADR-15 TypeScript Engine Mirror: Tempo, Fret Geometry & Progression
 * Validated by Vitest against contracts/golden/engine_vectors.json.
 */

import type { HealthSemaphore, SelfRating, SkillLevel, TempoProfile } from '../types/api';

export interface TempoProfileSpec {
  ratios: number[];
  split: number[];
  labels: Array<'Lento' | 'A tempo' | 'Rápido' | 'Continuo'>;
}

export const TEMPO_PROFILES: Record<TempoProfile, TempoProfileSpec> = {
  steady: {
    ratios: [0.6],
    split: [1.0],
    labels: ['Continuo'],
  },
  conservative: {
    ratios: [0.6, 0.7, 0.8],
    split: [0.4, 0.35, 0.25],
    labels: ['Lento', 'A tempo', 'Rápido'],
  },
  standard: {
    ratios: [0.7, 0.84, 1.0],
    split: [0.4, 0.35, 0.25],
    labels: ['Lento', 'A tempo', 'Rápido'],
  },
  challenge: {
    ratios: [0.75, 0.9, 1.05],
    split: [0.4, 0.35, 0.25],
    labels: ['Lento', 'A tempo', 'Rápido'],
  },
};

export const SELF_RATING_SCORE: Record<SelfRating, number> = {
  clean: 0.95,
  almost: 0.85,
  dirty: 0.6,
};

export const MAX_SPAN_BY_LEVEL_MM: Record<SkillLevel, number> = {
  beginner: 100.0,
  intermediate: 110.0,
  advanced: 125.0,
};

/**
 * Python-compatible round-half-to-even for integer rounding parity.
 */
export function roundHalfEven(x: number): number {
  const floor = Math.floor(x);
  const diff = x - floor;
  if (Math.abs(diff - 0.5) < 1e-12) {
    return floor % 2 === 0 ? floor : floor + 1;
  }
  return Math.round(x);
}

export function bpmFromNps(cleanNps: number, stageRatio: number, subdiv: number): number {
  return roundHalfEven((cleanNps * stageRatio * 60.0) / subdiv);
}

export function npsFromBpm(bpm: number, subdiv: number): number {
  return Number(((bpm * subdiv) / 60.0).toFixed(4));
}

export function noteDurationMs(bpm: number, subdiv: number): number {
  return Number((60000.0 / (bpm * subdiv)).toFixed(3));
}

export function fretPositionMm(scaleMm: number, fret: number): number {
  return scaleMm * (1.0 - Math.pow(2.0, -fret / 12.0));
}

export function fretSpanMm(scaleMm: number, fretA: number, fretB: number): number {
  const lo = Math.min(fretA, fretB);
  const hi = Math.max(fretA, fretB);
  if (lo === 0) return 0.0;
  const span = scaleMm * (Math.pow(2.0, -lo / 12.0) - Math.pow(2.0, -hi / 12.0));
  return Number(span.toFixed(2));
}

export function isPlayableSpan(scaleMm: number, fretA: number, fretB: number, maxSpanMm: number): boolean {
  if (fretA === 0 || fretB === 0) return true;
  if (Math.abs(fretB - fretA) > 6) return false;
  return fretSpanMm(scaleMm, fretA, fretB) <= maxSpanMm;
}

export interface ProgressionInput {
  current_bpm: number;
  week_start_bpm: number;
  recent_scores: number[];
  slow_stage_score: number;
  pain_score: number;
  pain_events_7d: number;
}

export interface ProgressionPreview {
  next_bpm_target: number;
  rule: string;
  explanation: string;
  pain_restricted: boolean;
  progression_frozen: boolean;
  semaphore: HealthSemaphore;
  medical_advisory: boolean;
}

/**
 * Deterministic progression & Ley 25.326 health guardrail preview (instant offline L3 parity).
 * Follows exact precedence order from contracts/ENGINE_ABI.md §2.5.
 */
export function computeProgressionPreview(inp: ProgressionInput): ProgressionPreview {
  const {
    current_bpm,
    week_start_bpm,
    recent_scores,
    slow_stage_score,
    pain_score,
    pain_events_7d,
  } = inp;

  // 1. Severe pain >= 7
  if (pain_score >= 7) {
    return {
      next_bpm_target: current_bpm,
      rule: 'PAIN_SEVERE_MEDICAL_ADVISORY',
      explanation:
        'Se detectó dolor fuerte: congelamos la progresión y retiramos alta intensidad. Consultá a un médico o kinesiólogo.',
      pain_restricted: true,
      progression_frozen: true,
      semaphore: 'red',
      medical_advisory: true,
    };
  }

  // 2. Pain >= 3 and >= 2 events in 7 days
  if (pain_score >= 3 && pain_events_7d >= 2) {
    return {
      next_bpm_target: current_bpm,
      rule: 'PAIN_FREEZE_2_EVENTS_7D',
      explanation:
        'Dos reportes de molestia en 7 días: congelamos la progresión y pausamos alta intensidad. Recomendamos consultar a un profesional.',
      pain_restricted: true,
      progression_frozen: true,
      semaphore: 'red',
      medical_advisory: true,
    };
  }

  // 3. Pain >= 3 (first event)
  if (pain_score >= 3) {
    return {
      next_bpm_target: current_bpm,
      rule: 'PAIN_GUARDRAIL_STRIP_HIGH_INTENSITY',
      explanation:
        'Molestia notoria (≥ 3): mantenemos el tempo y sacamos los rounds de alta intensidad por seguridad.',
      pain_restricted: true,
      progression_frozen: false,
      semaphore: 'amber',
      medical_advisory: false,
    };
  }

  // 4. Single score < 0.60 -> decrease 5%
  if (recent_scores.length > 0 && recent_scores[recent_scores.length - 1] < 0.6) {
    const nextBpm = Math.max(30, roundHalfEven(current_bpm * 0.95));
    return {
      next_bpm_target: nextBpm,
      rule: 'DECREASE_5PCT_SINGLE_BELOW_60',
      explanation: `Bajamos 5% (a ${nextBpm} BPM) para consolidar control limpio antes de volver a subir.`,
      pain_restricted: false,
      progression_frozen: false,
      semaphore: 'green',
      medical_advisory: false,
    };
  }

  // 5. Two consecutive scores < 0.80 -> decrease 5%
  if (
    recent_scores.length >= 2 &&
    recent_scores[recent_scores.length - 1] < 0.8 &&
    recent_scores[recent_scores.length - 2] < 0.8
  ) {
    const nextBpm = Math.max(30, roundHalfEven(current_bpm * 0.95));
    return {
      next_bpm_target: nextBpm,
      rule: 'DECREASE_5PCT_CONSECUTIVE_BELOW_80',
      explanation: `Dos sesiones por debajo del 80%: bajamos 5% (a ${nextBpm} BPM) para afianzar precisión.`,
      pain_restricted: false,
      progression_frozen: false,
      semaphore: 'green',
      medical_advisory: false,
    };
  }

  // 6. Two consecutive scores >= 0.90 and slow_stage_score >= 0.95 -> increase
  if (
    recent_scores.length >= 2 &&
    recent_scores[recent_scores.length - 1] >= 0.9 &&
    recent_scores[recent_scores.length - 2] >= 0.9 &&
    slow_stage_score >= 0.95
  ) {
    const threePctRaw = current_bpm * 1.03;
    const threePctRounded = roundHalfEven(threePctRaw);
    const minStep = current_bpm + 2;
    const rawUp = Math.max(threePctRounded, minStep);
    const weeklyCap = roundHalfEven(week_start_bpm * 1.1);

    if (rawUp > weeklyCap) {
      const capped = Math.min(300, weeklyCap);
      return {
        next_bpm_target: capped,
        rule: 'INCREASE_CAPPED_10PCT_WEEKLY',
        explanation: `Subimos hasta el tope semanal de +10% (${capped} BPM) para proteger tus tendones.`,
        pain_restricted: false,
        progression_frozen: false,
        semaphore: 'green',
        medical_advisory: false,
      };
    }

    if (threePctRaw < minStep) {
      const stepped = Math.min(300, minStep);
      return {
        next_bpm_target: stepped,
        rule: 'INCREASE_MIN_2BPM',
        explanation: `Subimos +2 BPM (a ${stepped} BPM): dos sesiones seguidas limpias.`,
        pain_restricted: false,
        progression_frozen: false,
        semaphore: 'green',
        medical_advisory: false,
      };
    }

    const nextBpm = Math.min(300, rawUp);
    return {
      next_bpm_target: nextBpm,
      rule: 'INCREASE_3PCT',
      explanation: `Subimos 3% (a ${nextBpm} BPM): dos sesiones seguidas limpias.`,
      pain_restricted: false,
      progression_frozen: false,
      semaphore: 'green',
      medical_advisory: false,
    };
  }

  // 7. Hold accuracy band
  return {
    next_bpm_target: current_bpm,
    rule: 'HOLD_ACCURACY_BAND',
    explanation: `Mantenemos ${current_bpm} BPM hasta completar dos sesiones seguidas limpias.`,
    pain_restricted: false,
    progression_frozen: false,
    semaphore: 'green',
    medical_advisory: false,
  };
}
