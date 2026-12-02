"""All 9 deterministic music exercise generators (100% original / public-domain primitives)."""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass
from typing import Any

from .fretboard import assign_fingers, fret_span_mm, fretboard_candidates, viterbi_finger
from .models import InstrumentSpec
from .theory import (
    CHORD_FORMULAS,
    normalize_key_name,
    note_to_pc,
    prefer_flats_for_key,
    resolve_roman_degree,
    scale_midi_pitches,
    spell_scale,
)

ALL_PERMS_1234: tuple[tuple[int, int, int, int], ...] = tuple(
    itertools.permutations((1, 2, 3, 4))
)

SCALE_DEFAULT_HARMONY: dict[str, list[str]] = {
    "aeolian": ["im7"],
    "ionian": ["Imaj7"],
    "dorian": ["im7"],
    "phrygian": ["im7"],
    "lydian": ["Imaj7"],
    "mixolydian": ["I7"],
    "locrian": ["im7b5"],
    "melodic_minor": ["im6"],
    "harmonic_minor": ["i", "V7b9"],
    "diminished_hw": ["I7b9"],
    "diminished_wh": ["idim7"],
    "whole_tone": ["Iaug"],
    "pentatonic_minor": ["im7"],
    "pentatonic_major": ["Imaj7"],
}


@dataclass(frozen=True)
class GeneratedNote:
    """Single deterministic musical event for both staff 1 (CMN) and staff 2 (TAB)."""

    midi: int
    course: int
    fret: int
    finger: int
    artic: str  # dnbow | upbow | hammer | pull | none
    qstamp: float
    qdur: float
    measure_n: int
    slur_start: bool = False
    slur_end: bool = False


@dataclass(frozen=True)
class GeneratedExercise:
    """Complete generated exercise cell ready for MEI 5.1 emission & manifest.v1 projection."""

    notes: list[GeneratedNote]
    measures_count: int
    meter_count: int
    meter_unit: int
    beats_per_pass: float
    subdiv: int
    harmony_chords: list[dict[str, Any]]
    scale_type: str | None
    scale_root: str
    pc_spelling: dict[int, tuple[str, int]]
    prefer_flat: bool
    exercise_slug: str


def _safe_base_fret(scale_mm: int, max_span_mm: float, fret_width: int, preferred: int = 5) -> int:
    """Choose the lowest fret >= preferred where a fret_width stretch fits within max_span_mm."""
    fret = max(1, preferred)
    while fret <= 15 and fret_span_mm(scale_mm, fret, fret + fret_width) > max_span_mm:
        fret += 1
    return fret


def _resolve_harmony_list(
    key: str,
    degrees: list[str],
    scale_type: str | None,
    base_octave: int = 3,
) -> list[dict[str, Any]]:
    is_minor = (scale_type or "") in {
        "aeolian",
        "dorian",
        "phrygian",
        "locrian",
        "melodic_minor",
        "harmonic_minor",
        "pentatonic_minor",
    }
    chords: list[dict[str, Any]] = []
    for deg in degrees:
        resolved = resolve_roman_degree(
            key, deg, base_octave=base_octave, is_minor_context=is_minor
        )
        chords.append(
            {
                "degree": resolved["degree"],
                "symbol": resolved["symbol"],
                "midi_notes": resolved["midi_notes"],
                "root": resolved["root"],
                "quality": resolved["quality"],
                "pitch_classes": resolved["pitch_classes"],
            }
        )
    return chords


def _pick_root_midi(
    key: str,
    instrument: InstrumentSpec,
    preferred_fret: int,
    lowest_course: int | None = None,
    allow_open: bool = False,
) -> int:
    """Pick a comfortable starting root MIDI note across the lower two strings near preferred_fret."""
    tmap = instrument.tuning_map()
    target_pc = note_to_pc(key)
    courses_desc = sorted(tmap.keys(), reverse=True)
    cand_courses = [lowest_course] if lowest_course is not None else courses_desc[:2]
    min_fret = 0 if allow_open else max(1, preferred_fret - 1)
    # Avoid starting below the 2nd-lowest string open pitch if gap > 5 semitones (e.g. Drop D open D2)
    second_open = tmap[courses_desc[1]] if len(courses_desc) >= 2 else min(tmap.values())

    best: tuple[float, int] | None = None
    for idx, course in enumerate(cand_courses):
        open_p = tmap[course]
        base_f = (target_pc - open_p) % 12
        for oct_shift in (0, 12):
            fret = base_f + oct_shift
            midi = open_p + fret
            if min_fret <= fret <= instrument.frets - 6:
                if not allow_open and course == courses_desc[0] and (second_open - midi) > 5:
                    continue
                score = abs(fret - preferred_fret) + 0.4 * idx
                if best is None or score < best[0]:
                    best = (score, midi)
    if best is not None:
        return best[1]
    open_p = tmap[courses_desc[0]]
    return open_p + max(1, (target_pc - open_p) % 12)


def _path_satisfies_i8(
    path: list[tuple[int, int]],
    scale_mm: int,
    max_span_mm: float,
) -> bool:
    """Check both consecutive fretted transition span AND contiguous same-string run span."""
    prev_f: int | None = None
    run_c: int | None = None
    run_frets: list[int] = []

    def _run_ok(frets_list: list[int]) -> bool:
        if len(frets_list) < 2:
            return True
        lo_f, hi_f = min(frets_list), max(frets_list)
        return (hi_f - lo_f) <= 6 and fret_span_mm(scale_mm, lo_f, hi_f) <= max_span_mm + 1e-6

    for course, fret in path:
        if fret > 0:
            if prev_f is not None:
                if abs(fret - prev_f) > 6 or fret_span_mm(scale_mm, prev_f, fret) > max_span_mm + 1e-6:
                    return False
            prev_f = fret
            if course == run_c:
                run_frets.append(fret)
            else:
                if not _run_ok(run_frets):
                    return False
                run_c = course
                run_frets = [fret]
        else:
            if not _run_ok(run_frets):
                return False
            run_c = None
            run_frets = []
    return _run_ok(run_frets)


def _enforce_playable_path(
    pitches: list[int],
    instrument: InstrumentSpec,
    max_span_mm: float,
    preferred_fret: int,
    allow_open: bool,
) -> list[tuple[int, int]]:
    """Run Viterbi fingering and automatically shift position/octave if any transition or run exceeds I8."""
    tmap = instrument.tuning_map()
    min_open = min(tmap.values())
    max_playable = max(tmap.values()) + instrument.frets

    def _clamp(seq: list[int]) -> list[int]:
        out = []
        for p in seq:
            v = p
            while v < min_open:
                v += 12
            while v > max_playable:
                v -= 12
            out.append(v)
        return out

    base_seq = _clamp(pitches)
    candidate_seqs = [base_seq]
    # Also try +12 octave shift if base sequence can fit inside upper fretboard (narrower fret spacing)
    if all(p + 12 <= max_playable for p in base_seq):
        candidate_seqs.append([p + 12 for p in base_seq])
    if all(p - 12 >= min_open for p in base_seq):
        candidate_seqs.append([p - 12 for p in base_seq])

    best_fallback: list[tuple[int, int]] | None = None
    for seq in candidate_seqs:
        for open_flag in ([allow_open, False] if allow_open else [False]):
            for pf in (preferred_fret, max(preferred_fret, 5), 7, 9, 12):
                path, cost = viterbi_finger(
                    seq,
                    tmap,
                    scale_mm=instrument.scale_mm,
                    frets=instrument.frets,
                    max_span_mm=max_span_mm,
                    preferred_fret=pf,
                    allow_open=open_flag,
                )
                if best_fallback is None:
                    best_fallback = path
                if cost < 900.0 and _path_satisfies_i8(path, instrument.scale_mm, max_span_mm):
                    return path
    assert best_fallback is not None
    return best_fallback


def _build_notes_from_path(
    path: list[tuple[int, int]],
    instrument: InstrumentSpec,
    subdiv: int,
    meter_count: int,
    max_span_mm: float,
    artics: list[str] | None = None,
    slur_starts: set[int] | None = None,
    slur_ends: set[int] | None = None,
) -> tuple[list[GeneratedNote], int, float]:
    tmap = instrument.tuning_map()
    fingers = assign_fingers(path, scale_mm=instrument.scale_mm, max_span_mm=max_span_mm)
    qdur = 1.0 / subdiv
    notes_per_measure = meter_count * subdiv
    notes: list[GeneratedNote] = []

    for idx, (course, fret) in enumerate(path):
        midi = tmap[course] + fret
        measure_n = (idx // notes_per_measure) + 1
        qstamp = round(idx * qdur, 6)
        artic = artics[idx] if artics is not None else ("dnbow" if idx % 2 == 0 else "upbow")
        notes.append(
            GeneratedNote(
                midi=midi,
                course=course,
                fret=fret,
                finger=fingers[idx],
                artic=artic,
                qstamp=qstamp,
                qdur=round(qdur, 6),
                measure_n=measure_n,
                slur_start=(idx in slur_starts) if slur_starts else False,
                slur_end=(idx in slur_ends) if slur_ends else False,
            )
        )

    measures_count = max(1, (len(path) + notes_per_measure - 1) // notes_per_measure)
    beats_per_pass = float(measures_count * meter_count)
    return notes, measures_count, beats_per_pass


def _gen_repeated_notes(
    key: str,
    instrument: InstrumentSpec,
    max_span_mm: float,
    subdiv: int,
    meter_count: int,
    meter_unit: int,
    params: dict[str, Any],
) -> GeneratedExercise:
    scale_type = str(params.get("scale_type", "aeolian"))
    notes_per_pitch = int(params.get("notes_per_pitch", subdiv))
    allow_open = bool(params.get("allow_open", False))
    pref = _safe_base_fret(instrument.scale_mm, max_span_mm, 3, int(params.get("preferred_fret", 5)))
    scale_info = spell_scale(key, scale_type)

    total_notes = meter_count * subdiv
    distinct_count = max(1, (total_notes + notes_per_pitch - 1) // notes_per_pitch)
    root_midi = _pick_root_midi(key, instrument, pref)
    pool = scale_midi_pitches(key, scale_type, root_midi, root_midi + 24)
    if len(pool) < distinct_count:
        pool = scale_midi_pitches(key, scale_type, min(instrument.open_midi), max(instrument.open_midi) + 12)
    selected = pool[:distinct_count]

    pitches: list[int] = []
    for p in selected:
        pitches.extend([p] * notes_per_pitch)
    pitches = pitches[:total_notes]

    path = _enforce_playable_path(pitches, instrument, max_span_mm, pref, allow_open)
    notes, measures_count, beats_per_pass = _build_notes_from_path(
        path, instrument, subdiv, meter_count, max_span_mm
    )
    degrees = list(params.get("harmony_degrees", SCALE_DEFAULT_HARMONY.get(scale_type, ["im7"])))
    base_oct = 2 if instrument.type == "bass_4" else 3
    chords = _resolve_harmony_list(key, degrees, scale_type, base_octave=base_oct)
    return GeneratedExercise(
        notes=notes,
        measures_count=measures_count,
        meter_count=meter_count,
        meter_unit=meter_unit,
        beats_per_pass=beats_per_pass,
        subdiv=subdiv,
        harmony_chords=chords,
        scale_type=scale_type,
        scale_root=key,
        pc_spelling=scale_info["pc_spelling"],
        prefer_flat=prefer_flats_for_key(key),
        exercise_slug=f"rep{subdiv}",
    )


def _gen_perm_1234(
    key: str,
    instrument: InstrumentSpec,
    max_span_mm: float,
    subdiv: int,
    meter_count: int,
    meter_unit: int,
    params: dict[str, Any],
) -> GeneratedExercise:
    perm_idx = int(params.get("perm_index", 0)) % len(ALL_PERMS_1234)
    perm = tuple(params.get("perm", ALL_PERMS_1234[perm_idx]))
    # Ensure physical span for 3-fret box (e.g. frets f..f+3) fits max_span_mm
    width = max(perm) - min(perm)
    pref = _safe_base_fret(instrument.scale_mm, max_span_mm, width, int(params.get("start_fret", 5)))
    tmap = instrument.tuning_map()
    courses_desc = sorted(tmap.keys(), reverse=True)
    total_notes = meter_count * subdiv

    # Walk across up to 4 adjacent strings
    chosen_courses = courses_desc[: min(4, len(courses_desc))]
    path: list[tuple[int, int]] = []
    idx = 0
    while len(path) < total_notes:
        course = chosen_courses[idx % len(chosen_courses)]
        for finger_step in perm:
            if len(path) >= total_notes:
                break
            fret = min(instrument.frets, pref + (finger_step - 1))
            path.append((course, fret))
        idx += 1

    notes, measures_count, beats_per_pass = _build_notes_from_path(
        path, instrument, subdiv, meter_count, max_span_mm
    )
    degrees = list(params.get("harmony_degrees", ["im7"]))
    base_oct = 2 if instrument.type == "bass_4" else 3
    chords = _resolve_harmony_list(key, degrees, "aeolian", base_octave=base_oct)
    slug_digits = "".join(str(x) for x in perm[:4])
    return GeneratedExercise(
        notes=notes,
        measures_count=measures_count,
        meter_count=meter_count,
        meter_unit=meter_unit,
        beats_per_pass=beats_per_pass,
        subdiv=subdiv,
        harmony_chords=chords,
        scale_type=None,  # Chromatic drill (no single diatonic scale restriction)
        scale_root=key,
        pc_spelling={},
        prefer_flat=False,
        exercise_slug=f"x{slug_digits}",
    )


def _gen_scale_3nps(
    key: str,
    instrument: InstrumentSpec,
    max_span_mm: float,
    subdiv: int,
    meter_count: int,
    meter_unit: int,
    params: dict[str, Any],
) -> GeneratedExercise:
    scale_type = str(params.get("scale_type", "aeolian"))
    scale_info = spell_scale(key, scale_type)
    # 3NPS can have a 4-fret stretch (W+W); compute safe fret for 4-fret width
    fret_width = 2 if instrument.type == "bass_4" else 4
    pref = _safe_base_fret(instrument.scale_mm, max_span_mm, fret_width, int(params.get("preferred_fret", 5)))
    root_midi = _pick_root_midi(key, instrument, pref)
    pool = scale_midi_pitches(key, scale_type, root_midi, root_midi + 26)
    total_notes = meter_count * subdiv

    # Build ascending then descending melodic contour (e.g. 11 up + 5 down = 16 notes for 4/4 sixteenths)
    peak = min(len(pool), max(6, (total_notes * 2) // 3 + 1))
    asc = pool[:peak]
    desc = list(reversed(asc[:-1]))
    contour = asc + desc
    while len(contour) < total_notes:
        contour = contour + asc + desc
    pitches = contour[:total_notes]

    path = _enforce_playable_path(pitches, instrument, max_span_mm, pref, allow_open=False)
    notes, measures_count, beats_per_pass = _build_notes_from_path(
        path, instrument, subdiv, meter_count, max_span_mm
    )
    degrees = list(params.get("harmony_degrees", SCALE_DEFAULT_HARMONY.get(scale_type, ["im7"])))
    base_oct = 2 if instrument.type == "bass_4" else 3
    chords = _resolve_harmony_list(key, degrees, scale_type, base_octave=base_oct)
    return GeneratedExercise(
        notes=notes,
        measures_count=measures_count,
        meter_count=meter_count,
        meter_unit=meter_unit,
        beats_per_pass=beats_per_pass,
        subdiv=subdiv,
        harmony_chords=chords,
        scale_type=scale_type,
        scale_root=key,
        pc_spelling=scale_info["pc_spelling"],
        prefer_flat=prefer_flats_for_key(key),
        exercise_slug="s3nps",
    )


def _gen_interval_seq(
    key: str,
    instrument: InstrumentSpec,
    max_span_mm: float,
    subdiv: int,
    meter_count: int,
    meter_unit: int,
    params: dict[str, Any],
) -> GeneratedExercise:
    scale_type = str(params.get("scale_type", "mixolydian"))
    interval_k = int(params.get("interval_size", 6))
    scale_info = spell_scale(key, scale_type)
    pref = _safe_base_fret(instrument.scale_mm, max_span_mm, 3, int(params.get("preferred_fret", 5)))
    root_midi = _pick_root_midi(key, instrument, pref)
    pool = scale_midi_pitches(key, scale_type, root_midi, root_midi + 26)
    total_notes = meter_count * subdiv
    pairs_needed = (total_notes + 1) // 2
    step = max(2, interval_k - 1)

    pitches: list[int] = []
    max_start = max(1, len(pool) - step)
    for i in range(pairs_needed):
        idx = i % max_start
        pitches.append(pool[idx])
        pitches.append(pool[min(len(pool) - 1, idx + step)])
    pitches = pitches[:total_notes]

    path = _enforce_playable_path(pitches, instrument, max_span_mm, pref, allow_open=False)
    notes, measures_count, beats_per_pass = _build_notes_from_path(
        path, instrument, subdiv, meter_count, max_span_mm
    )
    degrees = list(params.get("harmony_degrees", SCALE_DEFAULT_HARMONY.get(scale_type, ["I7"])))
    base_oct = 2 if instrument.type == "bass_4" else 3
    chords = _resolve_harmony_list(key, degrees, scale_type, base_octave=base_oct)
    return GeneratedExercise(
        notes=notes,
        measures_count=measures_count,
        meter_count=meter_count,
        meter_unit=meter_unit,
        beats_per_pass=beats_per_pass,
        subdiv=subdiv,
        harmony_chords=chords,
        scale_type=scale_type,
        scale_root=key,
        pc_spelling=scale_info["pc_spelling"],
        prefer_flat=prefer_flats_for_key(key),
        exercise_slug=f"int{interval_k}",
    )


def _gen_string_skip(
    key: str,
    instrument: InstrumentSpec,
    max_span_mm: float,
    subdiv: int,
    meter_count: int,
    meter_unit: int,
    params: dict[str, Any],
) -> GeneratedExercise:
    scale_type = str(params.get("scale_type", "pentatonic_minor"))
    scale_info = spell_scale(key, scale_type)
    pc_set = set(scale_info["pitch_classes"])
    # Ensure a 4-fret pentatonic box [pref..pref+4] fits completely inside max_span_mm (no 9->5 > 100mm)
    pref = _safe_base_fret(instrument.scale_mm, max_span_mm, 4, int(params.get("preferred_fret", 5)))
    tmap = instrument.tuning_map()
    courses_desc = sorted(tmap.keys(), reverse=True)
    # Build skipping pairs: (6, 4), (5, 3), (4, 2), (3, 1) on guitar; (4, 2), (3, 1) on bass
    skip_pairs = [(courses_desc[i], courses_desc[i + 2]) for i in range(len(courses_desc) - 2)]
    if not skip_pairs:
        skip_pairs = [(courses_desc[0], courses_desc[-1])]

    box_hi = min(instrument.frets, pref + 4)
    while box_hi > pref and fret_span_mm(instrument.scale_mm, pref, box_hi) > max_span_mm:
        box_hi -= 1

    def _two_scale_frets_on_course(course: int) -> list[int]:
        open_p = tmap[course]
        in_box = [
            f
            for f in range(pref, box_hi + 1)
            if ((open_p + f) % 12) in pc_set
        ]
        if len(in_box) >= 2:
            return [in_box[0], in_box[1]]
        if in_box:
            return [in_box[0], in_box[0]]
        # Wider fallback staying within max_span_mm of pref
        for f in range(1, instrument.frets + 1):
            if ((open_p + f) % 12) in pc_set and fret_span_mm(instrument.scale_mm, pref, f) <= max_span_mm:
                return [f, f]
        return [pref, pref]

    total_notes = meter_count * subdiv
    path: list[tuple[int, int]] = []
    pair_idx = 0
    while len(path) < total_notes:
        c_low, c_high = skip_pairs[pair_idx % len(skip_pairs)]
        for f in _two_scale_frets_on_course(c_low):
            if len(path) < total_notes:
                path.append((c_low, f))
        for f in _two_scale_frets_on_course(c_high):
            if len(path) < total_notes:
                path.append((c_high, f))
        pair_idx += 1

    notes, measures_count, beats_per_pass = _build_notes_from_path(
        path, instrument, subdiv, meter_count, max_span_mm
    )
    degrees = list(params.get("harmony_degrees", SCALE_DEFAULT_HARMONY.get(scale_type, ["im7"])))
    base_oct = 2 if instrument.type == "bass_4" else 3
    chords = _resolve_harmony_list(key, degrees, scale_type, base_octave=base_oct)
    return GeneratedExercise(
        notes=notes,
        measures_count=measures_count,
        meter_count=meter_count,
        meter_unit=meter_unit,
        beats_per_pass=beats_per_pass,
        subdiv=subdiv,
        harmony_chords=chords,
        scale_type=scale_type,
        scale_root=key,
        pc_spelling=scale_info["pc_spelling"],
        prefer_flat=prefer_flats_for_key(key),
        exercise_slug="skip",
    )


def _gen_sweep_triad(
    key: str,
    instrument: InstrumentSpec,
    max_span_mm: float,
    subdiv: int,
    meter_count: int,
    meter_unit: int,
    params: dict[str, Any],
) -> GeneratedExercise:
    triad_quality = str(params.get("triad_quality", "m"))
    scale_type = "ionian" if triad_quality == "maj" else ("locrian" if triad_quality == "dim7" else "aeolian")
    scale_info = spell_scale(key, scale_type)
    key_pc = note_to_pc(key)
    formula = CHORD_FORMULAS.get(triad_quality, CHORD_FORMULAS["m"])
    triad_pcs = [(key_pc + semi) % 12 for semi, _ in formula[:3]]
    pref = _safe_base_fret(instrument.scale_mm, max_span_mm, 4, int(params.get("preferred_fret", 5)))
    tmap = instrument.tuning_map()
    # Use top 3 strings (courses 3, 2, 1)
    top_courses = [3, 2, 1] if 3 in tmap else sorted(tmap.keys(), reverse=True)[-3:]

    # Build a 3-string sweep cell: (c3 root/5th, c2 5th/root, c1 3rd, c1 upper 5th/root, c1 3rd, c2)
    cell_positions: list[tuple[int, int]] = []
    cell_artics: list[str] = []

    # Enumerate compact, ergonomic 3-string sweep triad voicings (c3 < c2 < c1 in pitch, all triad tones)
    c3, c2, c1 = top_courses[0], top_courses[1], top_courses[2]
    o3, o2, o1 = tmap[c3], tmap[c2], tmap[c1]
    triad_pc_set = set(triad_pcs)

    f3_cands = [f for f in range(1, instrument.frets + 1) if (o3 + f) % 12 in triad_pc_set]
    f2_cands = [f for f in range(1, instrument.frets + 1) if (o2 + f) % 12 in triad_pc_set]
    f1_cands = [f for f in range(1, instrument.frets + 1) if (o1 + f) % 12 in triad_pc_set]

    best_shape: tuple[float, int, int, int, int] | None = None
    for f3 in f3_cands:
        pc3 = (o3 + f3) % 12
        for f2 in f2_cands:
            pc2 = (o2 + f2) % 12
            if pc2 == pc3 or (o2 + f2) <= (o3 + f3):
                continue
            if abs(f2 - f3) > 5:
                continue
            for f1_lo in f1_cands:
                pc1 = (o1 + f1_lo) % 12
                if pc1 in (pc3, pc2) or (o1 + f1_lo) <= (o2 + f2):
                    continue
                base_lo = min(f3, f2, f1_lo)
                base_hi = max(f3, f2, f1_lo)
                if (base_hi - base_lo) > 5:
                    continue
                if fret_span_mm(instrument.scale_mm, base_lo, base_hi) > max_span_mm:
                    continue
                # Look for optional upper triad tone on course 1 within max_span_mm
                hi_cands = [
                    fh
                    for fh in f1_cands
                    if f1_lo < fh <= min(instrument.frets, f1_lo + 5)
                    and fret_span_mm(instrument.scale_mm, min(base_lo, fh), max(base_hi, fh)) <= max_span_mm
                    and (max(base_hi, fh) - min(base_lo, fh)) <= 6
                ]
                f1_hi = hi_cands[0] if hi_cands else f1_lo
                # Score prefers having distinct f1_hi and being close to preferred_fret
                has_top_bonus = 0.0 if f1_hi > f1_lo else 3.0
                score = abs(base_lo - pref) + 0.3 * (base_hi - base_lo) + has_top_bonus
                if best_shape is None or score < best_shape[0]:
                    best_shape = (score, f3, f2, f1_lo, f1_hi)

    if best_shape is not None:
        _, f_c3, f_c2, f_c1_lo, f_c1_hi = best_shape
    else:
        # Guaranteed compact fallback at 12th fret region
        f_c3 = f3_cands[-1]
        f_c2 = min(f2_cands, key=lambda f: abs(f - f_c3))
        f_c1_lo = min(f1_cands, key=lambda f: abs(f - f_c2))
        f_c1_hi = f_c1_lo

    # 6-note sweeping cycle (ascent dnbow x3, top upbow/pull, descent upbow x2)
    six_cycle = [
        ((c3, f_c3), "dnbow"),
        ((c2, f_c2), "dnbow"),
        ((c1, f_c1_lo), "dnbow"),
        ((c1, f_c1_hi), "upbow"),
        ((c1, f_c1_lo), "pull" if f_c1_hi > f_c1_lo else "upbow"),
        ((c2, f_c2), "upbow"),
    ]

    total_notes = meter_count * subdiv
    slur_starts: set[int] = set()
    slur_ends: set[int] = set()
    for i in range(total_notes):
        pos, art = six_cycle[i % len(six_cycle)]
        cell_positions.append(pos)
        cell_artics.append(art)
        if art == "pull" and i > 0:
            slur_starts.add(i - 1)
            slur_ends.add(i)

    notes, measures_count, beats_per_pass = _build_notes_from_path(
        cell_positions,
        instrument,
        subdiv,
        meter_count,
        max_span_mm,
        artics=cell_artics,
        slur_starts=slur_starts,
        slur_ends=slur_ends,
    )
    default_deg = ["I"] if triad_quality == "maj" else ["i"]
    degrees = list(params.get("harmony_degrees", default_deg))
    base_oct = 2 if instrument.type == "bass_4" else 3
    chords = _resolve_harmony_list(key, degrees, scale_type, base_octave=base_oct)
    return GeneratedExercise(
        notes=notes,
        measures_count=measures_count,
        meter_count=meter_count,
        meter_unit=meter_unit,
        beats_per_pass=beats_per_pass,
        subdiv=subdiv,
        harmony_chords=chords,
        scale_type=scale_type,
        scale_root=key,
        pc_spelling=scale_info["pc_spelling"],
        prefer_flat=prefer_flats_for_key(key),
        exercise_slug="sweep",
    )


def _gen_legato_cell(
    key: str,
    instrument: InstrumentSpec,
    max_span_mm: float,
    subdiv: int,
    meter_count: int,
    meter_unit: int,
    params: dict[str, Any],
) -> GeneratedExercise:
    scale_type = str(params.get("scale_type", "aeolian"))
    scale_info = spell_scale(key, scale_type)
    pc_set = set(scale_info["pitch_classes"])
    fret_width = 2 if instrument.type == "bass_4" else 4
    pref = _safe_base_fret(instrument.scale_mm, max_span_mm, fret_width, int(params.get("preferred_fret", 5)))
    tmap = instrument.tuning_map()
    courses_desc = sorted(tmap.keys(), reverse=True)
    # Use middle-upper strings (e.g. courses 4, 3, 2, 1 on guitar; 3, 2, 1 on bass)
    chosen_courses = courses_desc[2:] if len(courses_desc) >= 6 else courses_desc

    def _legato_frets_on_course(course: int) -> list[int]:
        open_p = tmap[course]
        cands = [
            f
            for f in range(pref, min(instrument.frets, pref + 5) + 1)
            if ((open_p + f) % 12) in pc_set
        ]
        playable: list[int] = []
        for f in cands:
            if not playable or fret_span_mm(instrument.scale_mm, playable[0], f) <= max_span_mm:
                playable.append(f)
            if len(playable) == 3:
                break
        if len(playable) < 2:
            # Find any 2 playable frets in scale near pref
            playable = [f for f in range(1, instrument.frets + 1) if ((open_p + f) % 12) in pc_set][:2]
        return playable

    total_notes = meter_count * subdiv
    path: list[tuple[int, int]] = []
    artics: list[str] = []
    slur_starts: set[int] = set()
    slur_ends: set[int] = set()

    group_size = 3 if subdiv in (3, 6) else 4
    c_idx = 0
    while len(path) < total_notes:
        course = chosen_courses[c_idx % len(chosen_courses)]
        frets = _legato_frets_on_course(course)
        if len(frets) >= 3:
            seq = frets[:3] if group_size == 3 else [frets[0], frets[1], frets[2], frets[1]]
        else:
            seq = (frets + list(reversed(frets)))[:group_size]
        start_i = len(path)
        for j, f in enumerate(seq):
            if len(path) >= total_notes:
                break
            path.append((course, f))
            if j == 0:
                artics.append("dnbow")
            elif f > seq[j - 1]:
                artics.append("hammer")
            elif f < seq[j - 1]:
                artics.append("pull")
            else:
                artics.append("dnbow")
        end_i = len(path) - 1
        if end_i > start_i:
            slur_starts.add(start_i)
            slur_ends.add(end_i)
        c_idx += 1

    notes, measures_count, beats_per_pass = _build_notes_from_path(
        path,
        instrument,
        subdiv,
        meter_count,
        max_span_mm,
        artics=artics,
        slur_starts=slur_starts,
        slur_ends=slur_ends,
    )
    degrees = list(params.get("harmony_degrees", SCALE_DEFAULT_HARMONY.get(scale_type, ["im7"])))
    base_oct = 2 if instrument.type == "bass_4" else 3
    chords = _resolve_harmony_list(key, degrees, scale_type, base_octave=base_oct)
    return GeneratedExercise(
        notes=notes,
        measures_count=measures_count,
        meter_count=meter_count,
        meter_unit=meter_unit,
        beats_per_pass=beats_per_pass,
        subdiv=subdiv,
        harmony_chords=chords,
        scale_type=scale_type,
        scale_root=key,
        pc_spelling=scale_info["pc_spelling"],
        prefer_flat=prefer_flats_for_key(key),
        exercise_slug="legato",
    )


def _gen_arp_chords(
    key: str,
    instrument: InstrumentSpec,
    max_span_mm: float,
    subdiv: int,
    meter_count: int,
    meter_unit: int,
    params: dict[str, Any],
) -> GeneratedExercise:
    progression = list(params.get("progression", ["iadd9"]))
    scale_type = str(params.get("scale_type", "aeolian"))
    scale_info = spell_scale(key, scale_type)
    base_oct = 2 if instrument.type == "bass_4" else 3
    chords = _resolve_harmony_list(key, progression, scale_type, base_octave=base_oct)
    allow_open = bool(params.get("allow_open", True))
    pref = int(params.get("preferred_fret", 1 if allow_open else 5))

    notes_per_measure = meter_count * subdiv
    all_pitches: list[int] = []
    artics: list[str] = []
    for chord in chords:
        base_notes = list(chord["midi_notes"])
        # Build gentle ascending + descending broken-chord arpeggio over 1 measure
        top_octave = base_notes[0] + 12
        asc = base_notes + [top_octave]
        desc = list(reversed(asc[1:-1]))
        cycle = asc + desc
        for i in range(notes_per_measure):
            all_pitches.append(cycle[i % len(cycle)])
            artics.append("dnbow" if (i % len(cycle)) < len(asc) else "upbow")

    path = _enforce_playable_path(all_pitches, instrument, max_span_mm, pref, allow_open=allow_open)
    notes, measures_count, beats_per_pass = _build_notes_from_path(
        path, instrument, subdiv, meter_count, max_span_mm, artics=artics
    )
    return GeneratedExercise(
        notes=notes,
        measures_count=measures_count,
        meter_count=meter_count,
        meter_unit=meter_unit,
        beats_per_pass=beats_per_pass,
        subdiv=subdiv,
        harmony_chords=chords,
        scale_type=scale_type,
        scale_root=key,
        pc_spelling=scale_info["pc_spelling"],
        prefer_flat=prefer_flats_for_key(key),
        exercise_slug="arp9",
    )


def _gen_bass_simandl(
    key: str,
    instrument: InstrumentSpec,
    max_span_mm: float,
    subdiv: int,
    meter_count: int,
    meter_unit: int,
    params: dict[str, Any],
) -> GeneratedExercise:
    """Ergonomic 4-string bass generator enforcing Simandl (1-2-4, 3-fret box) in low positions."""
    mode = str(params.get("mode", "simandl_scale"))
    scale_type = str(params.get("scale_type", "aeolian"))
    scale_info = spell_scale(key, scale_type)
    tmap = instrument.tuning_map()
    courses_desc = sorted(tmap.keys(), reverse=True)
    total_notes = meter_count * subdiv

    if mode == "chromatic_124":
        # Simandl 3-fret chromatic pattern (e.g. frets 1-2-3 = 88.97mm <= 100mm on 864mm bass!)
        start_fret = int(params.get("start_fret", 1))
        while fret_span_mm(instrument.scale_mm, start_fret, start_fret + 2) > max_span_mm:
            start_fret += 1
        cell = [start_fret, start_fret + 1, start_fret + 2, start_fret + 1]
        path: list[tuple[int, int]] = []
        idx = 0
        while len(path) < total_notes:
            course = courses_desc[idx % len(courses_desc)]
            for f in cell:
                if len(path) < total_notes:
                    path.append((course, min(instrument.frets, f)))
            idx += 1
        notes, measures_count, beats_per_pass = _build_notes_from_path(
            path, instrument, subdiv, meter_count, max_span_mm
        )
        chords = _resolve_harmony_list(key, ["im7"], "aeolian", base_octave=2)
        return GeneratedExercise(
            notes=notes,
            measures_count=measures_count,
            meter_count=meter_count,
            meter_unit=meter_unit,
            beats_per_pass=beats_per_pass,
            subdiv=subdiv,
            harmony_chords=chords,
            scale_type=None,
            scale_root=key,
            pc_spelling={},
            prefer_flat=False,
            exercise_slug="bs124",
        )

    if mode == "octaves":
        # Safe octave groove across skipping strings (e.g. course 4 fret f -> course 2 fret f+2)
        pref = _safe_base_fret(instrument.scale_mm, max_span_mm, 2, int(params.get("preferred_fret", 3)))
        root_midi = _pick_root_midi(key, instrument, pref, lowest_course=courses_desc[0])
        pool = scale_midi_pitches(key, scale_type, root_midi, root_midi + 7)[:4]
        pitches: list[int] = []
        for p in pool:
            pitches.extend([p, p + 12])
        while len(pitches) < total_notes:
            pitches.extend(pitches)
        pitches = pitches[:total_notes]
        path = _enforce_playable_path(pitches, instrument, max_span_mm, pref, allow_open=True)
        notes, measures_count, beats_per_pass = _build_notes_from_path(
            path, instrument, subdiv, meter_count, max_span_mm
        )
        degrees = list(params.get("harmony_degrees", SCALE_DEFAULT_HARMONY.get(scale_type, ["im7"])))
        chords = _resolve_harmony_list(key, degrees, scale_type, base_octave=2)
        return GeneratedExercise(
            notes=notes,
            measures_count=measures_count,
            meter_count=meter_count,
            meter_unit=meter_unit,
            beats_per_pass=beats_per_pass,
            subdiv=subdiv,
            harmony_chords=chords,
            scale_type=scale_type,
            scale_root=key,
            pc_spelling=scale_info["pc_spelling"],
            prefer_flat=prefer_flats_for_key(key),
            exercise_slug="bsoct",
        )

    # Default: simandl_scale, im_warmup, or walking_cooldown
    # Position 1..3 (Simandl 3-fret span = 88.97mm <= 100mm) or safe fret for upper position
    pref = int(params.get("preferred_fret", 1))
    allow_open = bool(params.get("allow_open", True))
    root_midi = _pick_root_midi(key, instrument, pref)
    pool = scale_midi_pitches(key, scale_type, root_midi, root_midi + 14)
    if mode == "im_warmup":
        # Steady alternating i-m repeated root/fifth/octave warm-up notes
        core = [pool[0], pool[min(4, len(pool) - 1)]]
        pitches = []
        rep = max(2, total_notes // len(core))
        for p in core:
            pitches.extend([p] * rep)
        pitches = pitches[:total_notes]
        slug = "bsim"
    elif mode == "walking_cooldown":
        # Gentle walking bass line (root - 3rd - 5th - 7th - 8ve - 7th - 5th - 3rd)
        degrees_idx = [0, 2, 4, 6, 7, 6, 4, 2]
        pitches = [pool[min(len(pool) - 1, d)] for d in degrees_idx]
        while len(pitches) < total_notes:
            pitches.extend(pitches)
        pitches = pitches[:total_notes]
        slug = "bswalk"
    else:
        asc = pool[: min(len(pool), (total_notes // 2) + 1)]
        desc = list(reversed(asc[:-1]))
        pitches = (asc + desc)
        while len(pitches) < total_notes:
            pitches = pitches + asc + desc
        pitches = pitches[:total_notes]
        slug = "bssim"

    path = _enforce_playable_path(pitches, instrument, max_span_mm, pref, allow_open=allow_open)
    notes, measures_count, beats_per_pass = _build_notes_from_path(
        path, instrument, subdiv, meter_count, max_span_mm
    )
    degrees = list(params.get("harmony_degrees", SCALE_DEFAULT_HARMONY.get(scale_type, ["im7"])))
    chords = _resolve_harmony_list(key, degrees, scale_type, base_octave=2)
    return GeneratedExercise(
        notes=notes,
        measures_count=measures_count,
        meter_count=meter_count,
        meter_unit=meter_unit,
        beats_per_pass=beats_per_pass,
        subdiv=subdiv,
        harmony_chords=chords,
        scale_type=scale_type,
        scale_root=key,
        pc_spelling=scale_info["pc_spelling"],
        prefer_flat=prefer_flats_for_key(key),
        exercise_slug=slug,
    )


GENERATOR_REGISTRY: dict[str, Any] = {
    "repeated-notes@1": _gen_repeated_notes,
    "perm-1234@1": _gen_perm_1234,
    "scale-3nps@1": _gen_scale_3nps,
    "interval-seq@1": _gen_interval_seq,
    "string-skip@1": _gen_string_skip,
    "sweep-triad@1": _gen_sweep_triad,
    "legato-cell@1": _gen_legato_cell,
    "arp-chords@1": _gen_arp_chords,
    "bass-simandl@1": _gen_bass_simandl,
}


def generate_exercise(
    template_ref: str,
    key: str,
    instrument: InstrumentSpec,
    max_span_mm: float = 110.0,
    subdiv: int = 4,
    meter_count: int = 4,
    meter_unit: int = 4,
    params: dict[str, Any] | None = None,
) -> GeneratedExercise:
    """Dispatch deterministic generation for any registered template_ref or variant."""
    p = dict(params or {})
    gen_key = str(p.get("generator", template_ref))
    if gen_key not in GENERATOR_REGISTRY:
        # Match by prefix if a variant template_ref like repeated-notes-triplets@1 was passed
        base_id = template_ref.split("@")[0]
        if base_id.startswith("repeated-notes") or base_id.startswith("subdiv-switch"):
            gen_key = "repeated-notes@1"
        elif base_id.startswith("perm-"):
            gen_key = "perm-1234@1"
        elif base_id.startswith("scale-"):
            gen_key = "scale-3nps@1"
        elif base_id.startswith("interval-"):
            gen_key = "interval-seq@1"
        elif base_id.startswith("string-skip"):
            gen_key = "string-skip@1"
        elif base_id.startswith("sweep-"):
            gen_key = "sweep-triad@1"
        elif base_id.startswith("legato-"):
            gen_key = "legato-cell@1"
        elif base_id.startswith("arp-"):
            gen_key = "arp-chords@1"
        elif base_id.startswith("bass-"):
            gen_key = "bass-simandl@1"
        else:
            raise ValueError(f"Unknown exercise generator: {template_ref!r}")

    norm_key = normalize_key_name(key)
    fn = GENERATOR_REGISTRY[gen_key]
    ex = fn(
        key=norm_key,
        instrument=instrument,
        max_span_mm=max_span_mm,
        subdiv=subdiv,
        meter_count=meter_count,
        meter_unit=meter_unit,
        params=p,
    )
    # Guarantee exercise_slug obeys manifest.v1 ^[a-z0-9]+$
    clean_slug = re.sub(r"[^a-z0-9]", "", ex.exercise_slug.lower()) or "ex1"
    if clean_slug != ex.exercise_slug:
        return GeneratedExercise(
            notes=ex.notes,
            measures_count=ex.measures_count,
            meter_count=ex.meter_count,
            meter_unit=ex.meter_unit,
            beats_per_pass=ex.beats_per_pass,
            subdiv=ex.subdiv,
            harmony_chords=ex.harmony_chords,
            scale_type=ex.scale_type,
            scale_root=ex.scale_root,
            pc_spelling=ex.pc_spelling,
            prefer_flat=ex.prefer_flat,
            exercise_slug=clean_slug,
        )
    return ex
