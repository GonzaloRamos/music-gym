import { describe, expect, it } from 'vitest';
import vectors from '../../../contracts/golden/engine_vectors.json';
import {
  bpmFromNps,
  computeProgressionPreview,
  cursorLookup,
  fretSpanMm,
  isPlayableSpan,
  noteDurationMs,
  npsFromBpm,
  quantizeBlockCycles,
  rescalePhaseDurations,
  SELF_RATING_SCORE,
} from '../engine';

describe('ADR-15 TypeScript Engine Mirror vs contracts/golden/engine_vectors.json', () => {
  it('matches every tempo_math vector exactly', () => {
    for (const v of vectors.tempo_math) {
      if ('expected_bpm' in v && v.expected_bpm !== undefined) {
        const bpm = bpmFromNps(v.clean_nps, v.stage_ratio, v.subdiv);
        expect(bpm, v.id).toBe(v.expected_bpm);
        expect(npsFromBpm(bpm, v.subdiv), v.id).toBeCloseTo(v.expected_effective_nps, 3);
        expect(noteDurationMs(bpm, v.subdiv), v.id).toBeCloseTo(v.expected_note_ms, 2);
      } else if ('stage_ratios' in v && v.stage_ratios) {
        const bpms = v.stage_ratios.map((ratio) => bpmFromNps(v.clean_nps, ratio, v.subdiv));
        expect(bpms, v.id).toEqual(v.expected_bpms);
        const npsList = bpms.map((b) => npsFromBpm(b, v.subdiv));
        npsList.forEach((n, idx) => {
          expect(n, `${v.id}[${idx}]`).toBeCloseTo(v.expected_nps[idx], 3);
        });
      }
    }
  });

  it('matches every fret_geometry vector and level playability limits', () => {
    for (const fg of vectors.fret_geometry) {
      const span = fretSpanMm(fg.scale_mm, fg.fret_a, fg.fret_b);
      expect(span, fg.id).toBeCloseTo(fg.expected_span_mm, 2);
      expect(isPlayableSpan(fg.scale_mm, fg.fret_a, fg.fret_b, 100.0), `${fg.id} beg`).toBe(
        fg.playable_beginner_100mm
      );
      expect(isPlayableSpan(fg.scale_mm, fg.fret_a, fg.fret_b, 110.0), `${fg.id} int`).toBe(
        fg.playable_intermediate_110mm
      );
      expect(isPlayableSpan(fg.scale_mm, fg.fret_a, fg.fret_b, 125.0), `${fg.id} adv`).toBe(
        fg.playable_advanced_125mm
      );
    }
  });

  it('matches duration_rescaling and cycle_quantization vectors exactly', () => {
    for (const dr of vectors.duration_rescaling) {
      if ('rounds' in dr && dr.rounds && dr.phase_budget_s !== undefined) {
        const res = rescalePhaseDurations(dr.rounds, dr.phase_budget_s);
        expect(res.lambda, dr.id).toBeCloseTo(dr.expected_lambda, 5);
        expect(res.durations_s, dr.id).toEqual(dr.expected_durations_s);
        expect(res.dropped_ids, dr.id).toEqual(dr.expected_dropped_ids);
      } else if ('block_duration_s' in dr && dr.block_duration_s !== undefined) {
        const q = quantizeBlockCycles(
          dr.block_duration_s,
          dr.countin_s,
          dr.notes_per_cycle,
          dr.bpm,
          dr.subdiv
        );
        expect(q.cycle_s, dr.id).toBeCloseTo(dr.expected_cycle_s, 4);
        expect(q.passes, dr.id).toBe(dr.expected_passes);
        expect(q.actual_s, dr.id).toBeCloseTo(dr.expected_actual_s, 4);
        expect(q.remainder_s, dr.id).toBeCloseTo(dr.expected_remainder_s, 4);
      }
    }
  });

  it('matches every progression_rules vector including Ley 25.326 pain guardrails', () => {
    for (const pr of vectors.progression_rules) {
      if ('ratings' in pr && pr.ratings) {
        expect(SELF_RATING_SCORE).toEqual(pr.ratings);
        continue;
      }
      if (pr.current_bpm === undefined) continue;
      const out = computeProgressionPreview({
        current_bpm: pr.current_bpm,
        week_start_bpm: pr.week_start_bpm,
        recent_scores: pr.recent_scores,
        slow_stage_score: pr.slow_stage_score,
        pain_score: pr.pain_score,
        pain_events_7d: pr.pain_events_7d,
      });
      expect(out.next_bpm_target, pr.id).toBe(pr.expected_next_bpm);
      expect(out.rule, pr.id).toBe(pr.expected_rule);
      expect(out.pain_restricted, pr.id).toBe(pr.expected_pain_restricted);
      expect(out.progression_frozen, pr.id).toBe(pr.expected_progression_frozen);
      if ('expected_semaphore' in pr && pr.expected_semaphore) {
        expect(out.semaphore, pr.id).toBe(pr.expected_semaphore);
      }
      if ('expected_medical_advisory' in pr && pr.expected_medical_advisory !== undefined) {
        expect(out.medical_advisory, pr.id).toBe(pr.expected_medical_advisory);
      }
    }
  });

  it('matches every cursor_sync_mirror probe including manual tempo rescaling', () => {
    const { round_passes, notes, probes } = vectors.cursor_sync_mirror;
    for (const probe of probes) {
      const res = cursorLookup(round_passes, notes, probe.t_audible_s, probe.manual_factor);
      expect(res.passIndex).toBe(probe.expected_pass_index);
      expect(res.stageLabel).toBe(probe.expected_stage_label);
      expect(res.qstamp).toBeCloseTo(probe.expected_qstamp, 3);
      expect(res.activeNoteId).toBe(probe.expected_note_id);
      expect(res.activeTabNoteId).toBe(probe.expected_tab_note_id);
    }
  });
});
