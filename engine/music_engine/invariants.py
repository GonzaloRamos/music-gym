"""Validator (I1-I15) and deterministic repair solver for Music Gym routines."""

from __future__ import annotations

import math
from typing import Any

from .catalog import get_template_by_ref, list_catalog_templates
from .fretboard import fret_span_mm
from .mei_emitter import validate_mei_xml
from .models import (
    CORE_TECHNIQUE_FAMILIES,
    InstrumentSpec,
    InvariantViolation,
    RoundSpec,
    RoutineSpec,
    TechnicalProfileSpec,
    VALID_LICENSES,
)
from .theory import HEPTATONIC_SCALES, normalize_key_name, spell_scale

_PHASE_ORDER: dict[str, int] = {"warmup": 0, "core": 1, "cooldown": 2}


def validate_invariants(
    routine: RoutineSpec,
    manifest: dict[str, Any],
    mei_xml: str,
    profile: TechnicalProfileSpec,
) -> list[InvariantViolation]:
    """Validate all 15 hard invariants (I1-I15) against routine DSL, manifest.v1, MEI 5.1, and profile."""
    violations: list[InvariantViolation] = []
    rounds_dsl = routine.rounds
    rounds_m = list(manifest.get("rounds", []))
    rounds_m_by_id = {r["round_id"]: r for r in rounds_m}

    # --- I1: Phase order (WU+ -> CORE+ -> CD+) and total target duration range [600, 7200] ---
    if routine.target_s < 600 or routine.target_s > 7200:
        violations.append(
            InvariantViolation(
                code="I1_PHASE_ORDER_OR_RANGE",
                path="routine.target_s",
                message=f"Target duration {routine.target_s}s outside valid range [600, 7200]s.",
            )
        )
    if not (1 <= len(rounds_dsl) <= 14):
        violations.append(
            InvariantViolation(
                code="I1_PHASE_ORDER_OR_RANGE",
                path="routine.rounds",
                message=f"Routine must contain 1..14 rounds, got {len(rounds_dsl)}.",
            )
        )
    seen_phases: set[str] = set()
    max_phase_rank = -1
    for idx, rnd in enumerate(rounds_dsl):
        rank = _PHASE_ORDER.get(rnd.phase)
        if rank is None:
            violations.append(
                InvariantViolation(
                    code="I1_PHASE_ORDER_OR_RANGE",
                    path=f"rounds[{idx}].phase",
                    message=f"Unknown phase {rnd.phase!r}.",
                )
            )
            continue
        if rank < max_phase_rank:
            violations.append(
                InvariantViolation(
                    code="I1_PHASE_ORDER_OR_RANGE",
                    path=f"rounds[{idx}].phase",
                    message=f"Invalid phase ordering: {rnd.phase!r} appears after a later phase.",
                )
            )
        max_phase_rank = max(max_phase_rank, rank)
        seen_phases.add(rnd.phase)
    for req_phase in ("warmup", "core", "cooldown"):
        if req_phase not in seen_phases:
            violations.append(
                InvariantViolation(
                    code="I1_PHASE_ORDER_OR_RANGE",
                    path="routine.rounds",
                    message=f"Routine missing mandatory phase {req_phase!r}.",
                )
            )

    # --- I2: Physiological phase proportions (WU 17-27% & >=120s; CD 7-15% & >=60s) ---
    pb = manifest.get("phase_breakdown", {})
    total_s = float(manifest.get("total_duration_s", sum(r.duration_s for r in rounds_dsl)))
    wu_s = float(pb.get("warmup_s", sum(r.duration_s for r in rounds_dsl if r.phase == "warmup")))
    core_s = float(pb.get("core_s", sum(r.duration_s for r in rounds_dsl if r.phase == "core")))
    cd_s = float(pb.get("cooldown_s", sum(r.duration_s for r in rounds_dsl if r.phase == "cooldown")))
    denom = total_s if total_s > 0 else 1.0
    wu_pct = (wu_s * 100.0) / denom
    cd_pct = (cd_s * 100.0) / denom

    if wu_s < 120.0 - 1e-6 or not (17.0 - 1e-6 <= wu_pct <= 27.0 + 1e-6):
        violations.append(
            InvariantViolation(
                code="I2_PHASE_PROPORTION",
                path="phase_breakdown.warmup",
                message=f"Warmup {wu_s:.1f}s ({wu_pct:.1f}%) violates >=120s and 17-27% bounds.",
            )
        )
    if cd_s < 60.0 - 1e-6 or not (7.0 - 1e-6 <= cd_pct <= 15.0 + 1e-6):
        violations.append(
            InvariantViolation(
                code="I2_PHASE_PROPORTION",
                path="phase_breakdown.cooldown",
                message=f"Cooldown {cd_s:.1f}s ({cd_pct:.1f}%) violates >=60s and 7-15% bounds.",
            )
        )
    if core_s <= 0:
        violations.append(
            InvariantViolation(
                code="I2_PHASE_PROPORTION",
                path="phase_breakdown.core",
                message="Core phase duration must be positive.",
            )
        )

    # --- I3: Total duration tolerance (<=30s if T>=1800s else <=15s) ---
    tol_s = 30.0 if routine.target_s >= 1800 else 15.0
    if abs(total_s - routine.target_s) > tol_s + 1e-6:
        violations.append(
            InvariantViolation(
                code="I3_DURATION_TOLERANCE",
                path="manifest.total_duration_s",
                message=(
                    f"Actual total {total_s:.1f}s drifts {abs(total_s - routine.target_s):.1f}s "
                    f"from target {routine.target_s}s (max ±{tol_s:.0f}s)."
                ),
            )
        )

    # --- I4: Tempo ladder monotonicity, jump <= 1.20x, WU <= 0.65, CD <= 0.60, overspeed <= 1.05 & <= 25% ---
    # --- I10: Human tempo limit (30-300 BPM, <= 20 NPS) ---
    for rm in rounds_m:
        rid = rm["round_id"]
        phase = rm["phase"]
        passes = rm.get("passes", [])
        if not passes:
            continue

        # Aggregate unique stages in order
        stages_seen: list[dict[str, Any]] = []
        overspeed_s = 0.0
        for p in passes:
            bpm = int(p["bpm"])
            nps = float(p["nps"])
            ratio = float(p["stage_ratio"])
            dur = float(p["t1_s"]) - float(p["t0_s"])

            if bpm < 30 or bpm > 300 or nps > 20.0 + 1e-6:
                violations.append(
                    InvariantViolation(
                        code="I10_HUMAN_TEMPO_LIMIT",
                        path=f"rounds.{rid}.passes[{p['pass_index']}]",
                        message=f"Pass BPM={bpm} / NPS={nps} exceeds human limit (30-300 BPM, <=20 NPS).",
                    )
                )

            if ratio > 1.05 + 1e-6:
                violations.append(
                    InvariantViolation(
                        code="I4_TEMPO_LADDER",
                        path=f"rounds.{rid}.passes[{p['pass_index']}]",
                        message=f"Overspeed stage ratio {ratio} exceeds maximum 1.05.",
                    )
                )
            if ratio > 1.00 + 1e-6:
                overspeed_s += dur

            if not stages_seen or stages_seen[-1]["stage_id"] != p["stage_id"]:
                stages_seen.append(
                    {
                        "stage_id": p["stage_id"],
                        "bpm": bpm,
                        "nps": nps,
                        "ratio": ratio,
                    }
                )

        if phase == "warmup" and stages_seen and stages_seen[0]["ratio"] > 0.65 + 1e-6:
            violations.append(
                InvariantViolation(
                    code="I4_TEMPO_LADDER",
                    path=f"rounds.{rid}",
                    message=f"Warmup initial ratio {stages_seen[0]['ratio']} exceeds 0.65.",
                )
            )
        if phase == "cooldown" and any(s["ratio"] > 0.60 + 1e-6 for s in stages_seen):
            violations.append(
                InvariantViolation(
                    code="I4_TEMPO_LADDER",
                    path=f"rounds.{rid}",
                    message="Cooldown tempo ratio exceeds 0.60.",
                )
            )

        for prev_st, cur_st in zip(stages_seen, stages_seen[1:]):
            if cur_st["bpm"] < prev_st["bpm"]:
                violations.append(
                    InvariantViolation(
                        code="I4_TEMPO_LADDER",
                        path=f"rounds.{rid}.{cur_st['stage_id']}",
                        message=f"Non-monotonic tempo ladder: {prev_st['bpm']} -> {cur_st['bpm']} BPM.",
                    )
                )
            bpm_jump = cur_st["bpm"] / max(1, prev_st["bpm"])
            ratio_jump = cur_st["ratio"] / max(1e-6, prev_st["ratio"])
            if bpm_jump > 1.20 + 1e-6 or ratio_jump > 1.20 + 1e-6:
                violations.append(
                    InvariantViolation(
                        code="I4_TEMPO_LADDER",
                        path=f"rounds.{rid}.{cur_st['stage_id']}",
                        message=(
                            f"Tempo jump {prev_st['bpm']} -> {cur_st['bpm']} BPM "
                            f"(factor {max(bpm_jump, ratio_jump):.2f}x) exceeds 1.20x."
                        ),
                    )
                )

        round_dur = float(rm.get("duration_s", 0.0))
        if overspeed_s > 0 and round_dur > 0 and (overspeed_s / round_dur) > 0.25 + 1e-3:
            violations.append(
                InvariantViolation(
                    code="I4_TEMPO_LADDER",
                    path=f"rounds.{rid}",
                    message=(
                        f"Overspeed duration {overspeed_s:.1f}s exceeds 25% of round ({round_dur:.1f}s)."
                    ),
                )
            )

    # --- I5: Intensity & fatigue caps ---
    # High intensity = round.high_intensity or max stage_ratio >= 0.85
    high_total_s = 0.0
    consec_high_s = 0.0
    low_recovery_s = 60.0  # Ready before first high-intensity block
    had_high_before = False
    consec_hand: str | None = None
    consec_hand_count = 0

    for rm in rounds_m:
        rid = rm["round_id"]
        rdur = float(rm.get("duration_s", 0.0))
        max_ratio = max((float(p["stage_ratio"]) for p in rm.get("passes", [])), default=0.0)
        is_high = bool(rm.get("high_intensity", False)) or max_ratio >= 0.85 - 1e-6

        if is_high:
            if had_high_before and consec_high_s == 0.0 and low_recovery_s < 60.0 - 1e-6:
                violations.append(
                    InvariantViolation(
                        code="I5_INTENSITY_LOAD",
                        path=f"rounds.{rid}",
                        message=(
                            f"Insufficient recovery ({low_recovery_s:.1f}s < 60s) before high-intensity round {rid}."
                        ),
                    )
                )
            high_total_s += rdur
            consec_high_s += rdur
            had_high_before = True
            low_recovery_s = 0.0
            if consec_high_s > 600.0 + 1e-6:
                violations.append(
                    InvariantViolation(
                        code="I5_INTENSITY_LOAD",
                        path=f"rounds.{rid}",
                        message=(
                            f"Consecutive high-intensity streak {consec_high_s:.1f}s exceeds 600s (10 min) cap."
                        ),
                    )
                )
            hand = rm.get("primary_hand", "both")
            if hand in ("left", "right"):
                if hand == consec_hand:
                    consec_hand_count += 1
                else:
                    consec_hand = hand
                    consec_hand_count = 1
                if consec_hand_count > 2:
                    violations.append(
                        InvariantViolation(
                            code="I5_INTENSITY_LOAD",
                            path=f"rounds.{rid}",
                            message=f"More than 2 consecutive high-intensity rounds on {hand} hand.",
                        )
                    )
            else:
                consec_hand = None
                consec_hand_count = 0
        else:
            consec_high_s = 0.0
            low_recovery_s += rdur
            consec_hand = None
            consec_hand_count = 0

    if total_s > 0 and (high_total_s / total_s) > 0.45 + 1e-3:
        violations.append(
            InvariantViolation(
                code="I5_INTENSITY_LOAD",
                path="routine.rounds",
                message=(
                    f"Total high-intensity share {high_total_s*100/total_s:.1f}% exceeds 45% cap."
                ),
            )
        )

    # --- I6: Technique coverage ---
    core_rounds_m = [rm for rm in rounds_m if rm["phase"] == "core"]
    if core_rounds_m and core_s > 0:
        tech_durations: dict[str, float] = {}
        for rm in core_rounds_m:
            t = rm["technique"]
            tech_durations[t] = tech_durations.get(t, 0.0) + float(rm["duration_s"])

        if routine.routine_kind == "total":
            covered_families = [
                fam
                for fam in CORE_TECHNIQUE_FAMILIES
                if tech_durations.get(fam, 0.0) / core_s >= 0.08 - 1e-6
            ]
            if len(covered_families) < 5:
                violations.append(
                    InvariantViolation(
                        code="I6_TECHNIQUE_COVERAGE",
                        path="routine.rounds",
                        message=(
                            f"Total routine covers only {len(covered_families)} of 6 core families "
                            f"(>=8% each required, minimum 5): {covered_families}."
                        ),
                    )
                )
        elif routine.routine_kind == "focus" and routine.focus_techniques:
            focus_set = set(routine.focus_techniques)
            focus_s = sum(d for t, d in tech_durations.items() if t in focus_set)
            if (focus_s / core_s) < 0.50 - 1e-6:
                violations.append(
                    InvariantViolation(
                        code="I6_TECHNIQUE_COVERAGE",
                        path="routine.focus_techniques",
                        message=(
                            f"Focus techniques share {focus_s*100/core_s:.1f}% is below 50% of core."
                        ),
                    )
                )
            if len(core_rounds_m) >= 2:
                comp_max = max(
                    (d / core_s for t, d in tech_durations.items() if t not in focus_set),
                    default=0.0,
                )
                if comp_max < 0.10 - 1e-6:
                    violations.append(
                        InvariantViolation(
                            code="I6_TECHNIQUE_COVERAGE",
                            path="routine.rounds",
                            message="Focus routine missing complementary technique >=10% of core.",
                        )
                    )

    # --- I7: Instrument validity & I8: Playability span ---
    inst = routine.instrument
    expected_strings = 4 if inst.type == "bass_4" else 6
    if len(inst.open_midi) != expected_strings:
        violations.append(
            InvariantViolation(
                code="I7_INSTRUMENT_VALIDITY",
                path="routine.instrument.open_midi",
                message=f"Instrument {inst.type} requires {expected_strings} strings, got {len(inst.open_midi)}.",
            )
        )
    min_midi = min(inst.open_midi) if inst.open_midi else 0
    max_midi = (max(inst.open_midi) + inst.frets) if inst.open_midi else 127
    max_course = len(inst.open_midi)
    max_span = float(profile.max_span_mm)

    for rm in rounds_m:
        rid = rm["round_id"]
        notes = rm.get("notes", [])
        prev_fretted: int | None = None
        # Track contiguous same-string fretted runs within each measure for 3NPS / chord-box span detection
        run_course: int | None = None
        run_measure: int | None = None
        run_frets: list[int] = []

        def _check_run(frets_in_run: list[int], r_id: str, course_val: int) -> None:
            if len(frets_in_run) >= 2:
                lo_f, hi_f = min(frets_in_run), max(frets_in_run)
                span = fret_span_mm(inst.scale_mm, lo_f, hi_f)
                if (hi_f - lo_f) > 6 or span > max_span + 1e-6:
                    violations.append(
                        InvariantViolation(
                            code="I8_PLAYABILITY_SPAN",
                            path=f"rounds.{r_id}",
                            message=(
                                f"Frets {lo_f}..{hi_f} on course {course_val} ({inst.scale_mm}mm) "
                                f"require {span:.2f}mm > max {max_span:.1f}mm."
                            ),
                        )
                    )

        for n_idx, note in enumerate(notes):
            course = int(note["course"])
            fret = int(note["fret"])
            midi = int(note["midi"])
            m_n = int(note.get("measure_n", 1))

            if course < 1 or course > max_course or fret < 0 or fret > inst.frets:
                violations.append(
                    InvariantViolation(
                        code="I7_INSTRUMENT_VALIDITY",
                        path=f"rounds.{rid}.notes[{n_idx}]",
                        message=(
                            f"Invalid note position course={course}, fret={fret} "
                            f"for {inst.type} ({max_course} strings, {inst.frets} frets)."
                        ),
                    )
                )
            if midi < min_midi or midi > max_midi:
                violations.append(
                    InvariantViolation(
                        code="I7_INSTRUMENT_VALIDITY",
                        path=f"rounds.{rid}.notes[{n_idx}]",
                        message=f"MIDI pitch {midi} out of instrument range [{min_midi}, {max_midi}].",
                    )
                )

            if fret > 0:
                if prev_fretted is not None:
                    diff = abs(fret - prev_fretted)
                    span = fret_span_mm(inst.scale_mm, prev_fretted, fret)
                    if diff > 6 or span > max_span + 1e-6:
                        violations.append(
                            InvariantViolation(
                                code="I8_PLAYABILITY_SPAN",
                                path=f"rounds.{rid}.notes[{n_idx}]",
                                message=(
                                    f"Consecutive transition frets {prev_fretted}->{fret} "
                                    f"({span:.2f}mm, {diff} frets) exceeds limit ({max_span:.1f}mm / 6 frets)."
                                ),
                            )
                        )
                prev_fretted = fret

                if course == run_course and m_n == run_measure:
                    run_frets.append(fret)
                else:
                    if run_course is not None:
                        _check_run(run_frets, rid, run_course)
                    run_course = course
                    run_measure = m_n
                    run_frets = [fret]
            else:
                if run_course is not None:
                    _check_run(run_frets, rid, run_course)
                    run_course = None
                    run_frets = []

        if run_course is not None:
            _check_run(run_frets, rid, run_course)

    # --- I9: Harmony coherence (chord tones subset of scale; 7 distinct letters for heptatonic) ---
    for rnd in rounds_dsl:
        scale_type = rnd.params.get("scale_type")
        if not scale_type:
            continue
        scale_root = normalize_key_name(routine.key if rnd.key == "auto" else rnd.key)
        try:
            scale_info = spell_scale(scale_root, str(scale_type))
        except ValueError as exc:
            violations.append(
                InvariantViolation(
                    code="I9_HARMONY_COHERENCE",
                    path=f"rounds.{rnd.round_id}.params.scale_type",
                    message=str(exc),
                )
            )
            continue

        if scale_type in HEPTATONIC_SCALES and scale_info["distinct_letter_count"] != 7:
            violations.append(
                InvariantViolation(
                    code="I9_HARMONY_COHERENCE",
                    path=f"rounds.{rnd.round_id}",
                    message=f"Heptatonic scale {scale_root} {scale_type} failed 7-letter spelling.",
                )
            )

        scale_pc_set = set(scale_info["pitch_classes"])
        rm = rounds_m_by_id.get(rnd.round_id)
        if rm:
            for c_idx, hc in enumerate(rm.get("harmony_chords", [])):
                chord_pcs = [int(m) % 12 for m in hc.get("midi_notes", [])]
                missing = [pc for pc in chord_pcs if pc not in scale_pc_set]
                if missing:
                    violations.append(
                        InvariantViolation(
                            code="I9_HARMONY_COHERENCE",
                            path=f"rounds.{rnd.round_id}.harmony_chords[{c_idx}]",
                            message=(
                                f"Chord {hc.get('symbol')} has pitch classes {missing} "
                                f"outside {scale_root} {scale_type}."
                            ),
                        )
                    )

    # --- I11: Pain safety guardrail ---
    if profile.pain_restricted or profile.progression_frozen:
        for rnd in rounds_dsl:
            rm = rounds_m_by_id.get(rnd.round_id)
            max_ratio = (
                max((float(p["stage_ratio"]) for p in rm.get("passes", [])), default=0.0)
                if rm
                else 0.0
            )
            if (
                rnd.high_intensity
                or rnd.tempo_profile == "challenge"
                or max_ratio > 0.80 + 1e-6
            ):
                violations.append(
                    InvariantViolation(
                        code="I11_PAIN_SAFETY",
                        path=f"rounds.{rnd.round_id}",
                        message=(
                            f"High-intensity round {rnd.round_id} disallowed while pain_restricted=true."
                        ),
                    )
                )

    # --- I12: License provenance ---
    for rnd in rounds_dsl:
        if rnd.license not in VALID_LICENSES:
            violations.append(
                InvariantViolation(
                    code="I12_LICENSE_PROVENANCE",
                    path=f"rounds.{rnd.round_id}.license",
                    message=(
                        f"Untrusted exercise license {rnd.license!r}; "
                        f"allowed: {sorted(VALID_LICENSES)}."
                    ),
                )
            )

    # --- I13, I14, I15: MEI 5.1 XML integrity, pitch/tab parity, and duration sync ---
    violations.extend(validate_mei_xml(mei_xml, manifest))
    return violations


def _adapt_round_to_instrument(rnd: RoundSpec, instrument: InstrumentSpec) -> RoundSpec:
    """Adapt a round template cleanly if switching between guitar_6 and bass_4."""
    tpl = get_template_by_ref(rnd.template_ref)
    if tpl is not None and tpl.instrument == instrument.type:
        return rnd
    if instrument.type == "bass_4":
        if rnd.phase == "warmup":
            new_ref = "bass-warmup-im@1"
        elif rnd.phase == "cooldown":
            new_ref = "bass-walking-cooldown@1"
        elif rnd.technique == "chromatic":
            new_ref = "bass-chromatic-124@1"
        elif rnd.technique == "intervals":
            new_ref = "bass-intervals@1"
        elif rnd.technique == "string_skipping":
            new_ref = "bass-octaves@1"
        else:
            new_ref = "bass-simandl@1"
        new_tpl = get_template_by_ref(new_ref)
        assert new_tpl is not None
        return rnd.model_copy(
            update={
                "template_ref": new_tpl.template_ref,
                "label": new_tpl.label,
                "technique": new_tpl.technique,
                "subdiv": int(new_tpl.theory_spec.get("subdiv", 2)),
                "primary_hand": new_tpl.primary_hand,
                "license": new_tpl.license,
                "params": dict(new_tpl.theory_spec),
            }
        )
    # Switching bass_4 -> guitar_6 (preserve technique diversity for I6)
    if rnd.phase == "warmup":
        new_ref = "repeated-notes@1"
    elif rnd.phase == "cooldown":
        new_ref = "arp-chords@1"
    elif rnd.technique == "chromatic":
        new_ref = "perm-1324-core@1"
    elif rnd.technique == "intervals":
        new_ref = "interval-seq@1"
    elif "octaves" in rnd.template_ref:
        new_ref = "string-skip@1"
    else:
        new_ref = "scale-3nps@1"
    new_tpl = get_template_by_ref(new_ref)
    assert new_tpl is not None
    return rnd.model_copy(
        update={
            "template_ref": new_tpl.template_ref,
            "label": new_tpl.label,
            "technique": new_tpl.technique,
            "subdiv": int(new_tpl.theory_spec.get("subdiv", 4)),
            "primary_hand": new_tpl.primary_hand,
            "license": new_tpl.license,
            "params": dict(new_tpl.theory_spec),
        }
    )


def repair_routine(
    routine: RoutineSpec,
    profile: TechnicalProfileSpec,
    *,
    preserve_user_durations: bool = False,
    protected_round_ids: set[str] | None = None,
) -> tuple[RoutineSpec, list[str]]:
    """Deterministic repair solver guaranteeing I1..I12 prior to canonical MEI emission.

    When preserve_user_durations=True (used by add_round/edit_round/remove_round), exact user-authored
    round durations are kept verbatim whenever phase proportions already sit comfortably inside I2
    bounds; otherwise phase budgets clamp gently to valid I2 bounds without dropping protected rounds.
    """
    from .rescaler import rescale_phase_durations

    target_s = max(600, min(7200, int(routine.target_s)))
    instrument = routine.instrument
    norm_key = normalize_key_name(routine.key)
    protected = set(protected_round_ids or set())

    # 1. Adapt incompatible templates & sanitize licenses / phases
    adapted: list[RoundSpec] = []
    for rnd in routine.rounds:
        r = _adapt_round_to_instrument(rnd, instrument)
        if r.phase not in _PHASE_ORDER:
            r = r.model_copy(update={"phase": "core"})
        if r.license not in VALID_LICENSES:
            r = r.model_copy(update={"license": "original"})
        if r.key == "auto":
            r = r.model_copy(update={"key": norm_key})
        else:
            r = r.model_copy(update={"key": normalize_key_name(r.key)})
        adapted.append(r)

    # 2. Ensure all 3 mandatory phases exist (WU, CORE, CD)
    catalog = list_catalog_templates()
    by_phase: dict[str, list[RoundSpec]] = {"warmup": [], "core": [], "cooldown": []}
    for r in adapted:
        by_phase[r.phase].append(r)

    def _default_round_for_phase(phase: str) -> RoundSpec:
        cand = next(
            (t for t in catalog if t.phase_default == phase and t.instrument == instrument.type),
            catalog[0],
        )
        return RoundSpec(
            round_id="r00",
            slot=1,
            phase=phase,
            label=cand.label,
            technique=cand.technique,
            template_ref=cand.template_ref,
            duration_s=180 if phase == "warmup" else (60 if phase == "cooldown" else 360),
            min_s=int(cand.theory_spec.get("min_s", 60)),
            priority=5,
            tempo_profile="steady" if phase in ("warmup", "cooldown") else "standard",
            key=norm_key,
            subdiv=int(cand.theory_spec.get("subdiv", 4)),  # type: ignore[arg-type]
            primary_hand=cand.primary_hand,
            high_intensity=False,
            license=cand.license,
            params=dict(cand.theory_spec),
        )

    for phase in ("warmup", "core", "cooldown"):
        if not by_phase[phase]:
            by_phase[phase].append(_default_round_for_phase(phase))

    # 3. Compute physiological phase budgets (22% / 68% / 10%, WU >= 120s, CD >= 60s)
    wu_sum = sum(max(30, int(r.duration_s)) for r in by_phase["warmup"])
    core_sum = sum(max(30, int(r.duration_s)) for r in by_phase["core"])
    cd_sum = sum(max(30, int(r.duration_s)) for r in by_phase["cooldown"])
    total_actual = wu_sum + core_sum + cd_sum

    wu_min_safe = max(120, math.ceil(target_s * 0.18))
    wu_max_safe = max(wu_min_safe, math.floor(target_s * 0.26))
    cd_min_safe = max(60, math.ceil(target_s * 0.08))
    cd_max_safe = max(cd_min_safe, math.floor(target_s * 0.14))

    exact_user_fit = (
        preserve_user_durations
        and total_actual == target_s
        and wu_min_safe <= wu_sum <= wu_max_safe
        and cd_min_safe <= cd_sum <= cd_max_safe
        and core_sum > 0
    )

    if exact_user_fit:
        wu_budget, core_budget, cd_budget = wu_sum, core_sum, cd_sum
    elif preserve_user_durations:
        # Clamp gently to valid I2 bounds closest to user-authored phase totals
        wu_budget = max(wu_min_safe, min(wu_max_safe, wu_sum))
        cd_budget = max(cd_min_safe, min(cd_max_safe, cd_sum))
        core_budget = target_s - wu_budget - cd_budget
    else:
        wu_budget = max(120, int(round(target_s * 0.22)))
        cd_budget = max(60, int(round(target_s * 0.10)))
        # Ensure bounds stay inside 17-27% and 7-15%
        wu_budget = max(math.ceil(target_s * 0.17), min(math.floor(target_s * 0.27), wu_budget))
        cd_budget = max(math.ceil(target_s * 0.07), min(math.floor(target_s * 0.15), cd_budget))
        core_budget = target_s - wu_budget - cd_budget

    coverage_debt: list[str] = []
    ordered_rounds: list[RoundSpec] = []

    for phase, budget in (("warmup", wu_budget), ("core", core_budget), ("cooldown", cd_budget)):
        phase_rounds = by_phase[phase]
        if exact_user_fit:
            for r in phase_rounds:
                ordered_rounds.append(r.model_copy(update={"duration_s": max(30, int(r.duration_s))}))
            continue

        # Ensure unique internal IDs for rescale_phase_durations and protect user-added/edited rounds
        locked_sum = sum(max(30, int(r.duration_s)) for r in phase_rounds if r.locked)
        unlocked_cnt = sum(1 for r in phase_rounds if not r.locked)
        unlocked_budget = max(30, budget - locked_sum)
        per_round_cap = max(30, unlocked_budget // max(1, unlocked_cnt))
        payload = [
            {
                "id": f"{phase}-{idx}-{r.round_id or r.template_ref}",
                "duration_s": max(30, int(r.duration_s)),
                "min_s": (
                    min(per_round_cap, max(30, int(r.min_s)))
                    if preserve_user_durations
                    else min(budget, max(30, int(r.min_s)))
                ),
                "priority": 0 if r.round_id in protected else int(r.priority),
                "locked": bool(r.locked),
            }
            for idx, r in enumerate(phase_rounds)
        ]
        new_durs, _, dropped = rescale_phase_durations(payload, budget)
        dropped_set = set(dropped)
        for item in payload:
            if item["id"] in dropped_set:
                # Report clean round_id/template_ref in coverage_debt
                parts = item["id"].split("-", 2)
                coverage_debt.append(parts[2] if len(parts) == 3 else item["id"])

        surviving: list[RoundSpec] = []
        for r, item in zip(phase_rounds, payload):
            if item["id"] not in dropped_set:
                surviving.append(r)
        # Apply rescaled durations
        for r, new_d in zip(surviving, new_durs):
            ordered_rounds.append(r.model_copy(update={"duration_s": int(new_d)}))

    # Enforce max 14 rounds
    ordered_rounds = ordered_rounds[:14]

    # 4. Enforce I11 pain safety & I4/I5 intensity/fatigue limits
    repaired_rounds: list[RoundSpec] = []
    high_budget_s = target_s * 0.44  # Comfortably under 45% ceiling
    high_used_s = 0.0
    consec_high_s = 0.0
    prev_was_high = False
    low_recovery_s = 60.0
    consec_hand: str | None = None
    consec_hand_count = 0

    for idx, rnd in enumerate(ordered_rounds):
        slot = idx + 1
        r = rnd.model_copy(update={"slot": slot, "round_id": f"r{slot:02d}"})

        if r.phase == "warmup":
            r = r.model_copy(update={"tempo_profile": "steady", "high_intensity": False})
        elif r.phase == "cooldown":
            r = r.model_copy(update={"tempo_profile": "steady", "high_intensity": False})
        else:
            # Core round checks
            if profile.pain_restricted or profile.progression_frozen or routine.routine_kind == "deload":
                r = r.model_copy(update={"tempo_profile": "conservative", "high_intensity": False})
            else:
                wants_high = r.high_intensity or r.tempo_profile in ("standard", "challenge")
                if wants_high:
                    would_exceed_total = (high_used_s + r.duration_s) > high_budget_s
                    would_exceed_streak = (consec_high_s + r.duration_s) > 600.0
                    insufficient_rec = prev_was_high and consec_high_s == 0.0 and low_recovery_s < 60.0
                    hand_conflict = (
                        r.primary_hand in ("left", "right")
                        and r.primary_hand == consec_hand
                        and consec_hand_count >= 2
                    )
                    if would_exceed_total or would_exceed_streak or insufficient_rec or hand_conflict:
                        r = r.model_copy(update={"tempo_profile": "conservative", "high_intensity": False})
                    else:
                        r = r.model_copy(update={"high_intensity": True})

        if r.high_intensity:
            high_used_s += r.duration_s
            consec_high_s += r.duration_s
            prev_was_high = True
            low_recovery_s = 0.0
            if r.primary_hand in ("left", "right"):
                if r.primary_hand == consec_hand:
                    consec_hand_count += 1
                else:
                    consec_hand = r.primary_hand
                    consec_hand_count = 1
            else:
                consec_hand = None
                consec_hand_count = 0
        else:
            consec_high_s = 0.0
            low_recovery_s += r.duration_s
            consec_hand = None
            consec_hand_count = 0

        repaired_rounds.append(r)

    # Check if dropping core rounds or instrument adaptation altered coverage -> reclassify cleanly
    routine_kind = routine.routine_kind
    focus_techniques = list(routine.focus_techniques)
    core_rounds = [r for r in repaired_rounds if r.phase == "core"]
    if core_rounds:
        core_tot = max(1, sum(r.duration_s for r in core_rounds))
        fam_durs: dict[str, int] = {}
        for r in core_rounds:
            fam_durs[r.technique] = fam_durs.get(r.technique, 0) + r.duration_s
        ranked = sorted(fam_durs.items(), key=lambda kv: -kv[1])

        if routine_kind == "total":
            covered = [f for f in CORE_TECHNIQUE_FAMILIES if fam_durs.get(f, 0) / core_tot >= 0.08]
            if len(covered) < 5:
                routine_kind = "focus"
                focus_techniques = []

        if routine_kind == "focus":
            # Ensure focus_techniques >= 50% of core while leaving >=1 complementary >=10% if >=2 techniques exist
            valid_focus = [t for t in focus_techniques if t in fam_durs]
            focus_sum = sum(fam_durs[t] for t in valid_focus)
            comp_max = max((d / core_tot for t, d in fam_durs.items() if t not in valid_focus), default=0.0)
            if not valid_focus or (focus_sum / core_tot) < 0.50 or (len(fam_durs) >= 2 and comp_max < 0.10):
                picked: list[str] = []
                acc = 0
                for idx_t, (t_name, t_dur) in enumerate(ranked):
                    if len(ranked) >= 2 and idx_t == len(ranked) - 1:
                        break  # Keep at least one complementary technique
                    picked.append(t_name)
                    acc += t_dur
                    if acc / core_tot >= 0.50:
                        break
                focus_techniques = picked or ([ranked[0][0]] if ranked else [])

    repaired = routine.model_copy(
        update={
            "target_s": target_s,
            "key": norm_key,
            "routine_kind": routine_kind,
            "focus_techniques": focus_techniques,
            "rounds": repaired_rounds,
        }
    )
    return repaired, coverage_debt
