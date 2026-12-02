"""Tempo/NPS math, fretboard geometry, and Sayegh (1989) Viterbi ergonomic fingering."""

from __future__ import annotations

from typing import Mapping


def bpm_from_nps(clean_nps: float, stage_ratio: float, subdiv: int) -> int:
    """Derive integer BPM from clean notes-per-second, stage ratio, and subdivision."""
    if subdiv <= 0:
        raise ValueError(f"subdiv must be positive, got {subdiv}")
    return int(round(clean_nps * stage_ratio * 60.0 / subdiv))


def nps_from_bpm(bpm: int, subdiv: int) -> float:
    """Compute effective notes-per-second from BPM and subdivision."""
    if subdiv <= 0:
        raise ValueError(f"subdiv must be positive, got {subdiv}")
    return round(bpm * subdiv / 60.0, 4)


def note_duration_ms(bpm: int, subdiv: int) -> float:
    """Compute note duration in milliseconds."""
    if bpm <= 0 or subdiv <= 0:
        raise ValueError(f"bpm and subdiv must be positive, got bpm={bpm}, subdiv={subdiv}")
    return round(60000.0 / (bpm * subdiv), 3)


def fret_position_mm(scale_mm: float, fret: int) -> float:
    """Distance from nut to fret n in millimeters: L * (1 - 2^(-n/12))."""
    if fret < 0:
        raise ValueError(f"fret must be >= 0, got {fret}")
    return float(scale_mm) * (1.0 - 2.0 ** (-fret / 12.0))


def fret_span_mm(scale_mm: float, fret_a: int, fret_b: int) -> float:
    """Physical hand span in mm between two frets (0.0 if either note is an open string)."""
    lo = min(fret_a, fret_b)
    hi = max(fret_a, fret_b)
    if lo <= 0:
        return 0.0
    return round(float(scale_mm) * (2.0 ** (-lo / 12.0) - 2.0 ** (-hi / 12.0)), 2)


def is_span_playable(
    scale_mm: float,
    fret_a: int,
    fret_b: int,
    max_span_mm: float,
) -> bool:
    """Check I8 ergonomic playability between two fretted notes."""
    if fret_a == 0 or fret_b == 0:
        return True
    if abs(fret_b - fret_a) > 6:
        return False
    return fret_span_mm(scale_mm, fret_a, fret_b) <= max_span_mm


def normalize_tuning_map(tuning: Mapping[int | str, int]) -> dict[int, int]:
    """Normalize tuning dict keys to integers (MEI courses 1..N)."""
    return {int(k): int(v) for k, v in tuning.items()}


def fretboard_candidates(
    midi: int,
    tuning: Mapping[int | str, int],
    frets: int = 22,
) -> list[tuple[int, int]]:
    """Return all playable (course, fret) positions for a MIDI pitch, course descending (lowest string first)."""
    tmap = normalize_tuning_map(tuning)
    out: list[tuple[int, int]] = []
    for course in sorted(tmap.keys(), reverse=True):
        fret = midi - tmap[course]
        if 0 <= fret <= frets:
            out.append((course, fret))
    return out


def viterbi_finger(
    pitches_midi: list[int],
    tuning: Mapping[int | str, int],
    scale_mm: int = 648,
    frets: int = 22,
    max_span_mm: float = 110.0,
    preferred_fret: int = 5,
    allow_open: bool = False,
) -> tuple[list[tuple[int, int]], float]:
    """Canonical Sayegh (1989)-inspired O(n * k^2) Viterbi ergonomic fingering solver.

    Exact cost function from contracts/ENGINE_ABI.md §2.3:
    - anchor = preferred_fret + 1.5
    - emission(f == 0) = 0.2 if allow_open else 4.0
    - emission(f > 0) = 1.5 * abs(f - anchor) + 0.1 * max(0, f - 15)
    - transition((c1, f1) -> (c2, f2)):
        string_cost = 1.0 * abs(c2 - c1)
        fret_diff = 0 if (f1 == 0 or f2 == 0) else abs(f2 - f1)
        stretch_pen = 1000.0 if (f1 > 0 and f2 > 0 and (fret_diff > 6 or fret_span_mm > max_span_mm)) else 0.0
        transition = string_cost + 0.5 * fret_diff + stretch_pen
    - Deterministic tie-breaking: lexicographically smallest (course, fret) tuple.
    """
    if not pitches_midi:
        return [], 0.0

    tmap = normalize_tuning_map(tuning)
    anchor = float(preferred_fret) + 1.5

    def emission(fret: int) -> float:
        if fret == 0:
            return 0.2 if allow_open else 4.0
        return 1.5 * abs(fret - anchor) + 0.1 * max(0, fret - 15)

    def transition(a: tuple[int, int], b: tuple[int, int]) -> float:
        c1, f1 = a
        c2, f2 = b
        string_cost = 1.0 * abs(c2 - c1)
        fret_diff = 0 if (f1 == 0 or f2 == 0) else abs(f2 - f1)
        stretch_pen = 0.0
        if f1 > 0 and f2 > 0:
            if fret_diff > 6 or fret_span_mm(scale_mm, f1, f2) > max_span_mm:
                stretch_pen = 1000.0
        return string_cost + 0.5 * fret_diff + stretch_pen

    layers: list[list[tuple[int, int]]] = []
    for p in pitches_midi:
        cands = fretboard_candidates(p, tmap, frets=frets)
        if not cands:
            raise ValueError(
                f"MIDI pitch {p} is outside playable range for tuning {tmap} and {frets} frets"
            )
        layers.append(cands)

    # DP state: list of (cost, path_tuple) per candidate in current layer
    dp: list[tuple[float, tuple[tuple[int, int], ...]]] = [
        (emission(cand[1]), (cand,)) for cand in layers[0]
    ]

    for layer in layers[1:]:
        next_dp: list[tuple[float, tuple[tuple[int, int], ...]]] = []
        for cand in layer:
            em = emission(cand[1])
            best_cost: float | None = None
            best_path: tuple[tuple[int, int], ...] | None = None
            for prev_cost, prev_path in dp:
                prev_cand = prev_path[-1]
                total = prev_cost + transition(prev_cand, cand) + em
                cand_path = prev_path + (cand,)
                if (
                    best_cost is None
                    or total < best_cost - 1e-12
                    or (abs(total - best_cost) <= 1e-12 and cand_path < best_path)
                ):
                    best_cost = total
                    best_path = cand_path
            assert best_cost is not None and best_path is not None
            next_dp.append((best_cost, best_path))
        dp = next_dp

    best_cost, best_path = min(dp, key=lambda item: (round(item[0], 12), item[1]))
    return list(best_path), round(best_cost, 6)


def assign_fingers(
    path: list[tuple[int, int]],
    scale_mm: int = 648,
    max_span_mm: float = 110.0,
) -> list[int]:
    """Assign left-hand finger numbers 0 (open) or 1..4 for a sequence of (course, fret) positions."""
    fretted = [f for _, f in path if f > 0]
    if not fretted:
        return [0] * len(path)

    min_f = min(fretted)
    # Bass low-position Simandl (1-2-4) when 4-fret span exceeds comfort
    use_simandl = scale_mm >= 800 and fret_span_mm(scale_mm, min_f, min_f + 3) > max_span_mm

    fingers: list[int] = []
    anchor = min_f
    for _, fret in path:
        if fret == 0:
            fingers.append(0)
            continue
        if fret < anchor or fret > anchor + (2 if use_simandl else 4):
            anchor = fret
        offset = fret - anchor
        if use_simandl:
            finger = 1 if offset <= 0 else (2 if offset == 1 else 4)
        else:
            finger = max(1, min(4, offset + 1))
        fingers.append(finger)
    return fingers
