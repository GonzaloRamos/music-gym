"""100% golden parity tests against contracts/golden/engine_vectors.json & contracts/mei/golden-routine.mei."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from music_engine import (
    ENGINE_VERSION,
    ProgressionInput,
    RATING_SCORE_MAP,
    bpm_from_nps,
    compute_mei_content_hash,
    compute_progression,
    cursor_lookup,
    fret_position_mm,
    fret_span_mm,
    fretboard_candidates,
    note_duration_ms,
    nps_from_bpm,
    quantize_block_cycles,
    rescale_phase_durations,
    solve_theory_query,
    validate_mei_xml,
    viterbi_finger,
)
from music_engine.models import TUNING_PRESETS

CONTRACTS_DIR = Path(__file__).resolve().parents[2] / "contracts"
VECTORS = json.loads((CONTRACTS_DIR / "golden" / "engine_vectors.json").read_text(encoding="utf-8"))


def test_engine_version_matches_vectors() -> None:
    assert ENGINE_VERSION == VECTORS["engine_version"]


@pytest.mark.parametrize("vec", VECTORS["tempo_math"], ids=lambda v: v["id"])
def test_tempo_math_vectors(vec: dict) -> None:
    if "expected_bpm" in vec:
        bpm = bpm_from_nps(vec["clean_nps"], vec["stage_ratio"], vec["subdiv"])
        assert bpm == vec["expected_bpm"]
        assert nps_from_bpm(bpm, vec["subdiv"]) == pytest.approx(vec["expected_effective_nps"], abs=1e-4)
        assert note_duration_ms(bpm, vec["subdiv"]) == pytest.approx(vec["expected_note_ms"], abs=1e-3)
    else:
        bpms = [bpm_from_nps(vec["clean_nps"], r, vec["subdiv"]) for r in vec["stage_ratios"]]
        npss = [nps_from_bpm(b, vec["subdiv"]) for b in bpms]
        assert bpms == vec["expected_bpms"]
        assert npss == pytest.approx(vec["expected_nps"], abs=1e-4)


@pytest.mark.parametrize("vec", VECTORS["fret_geometry"], ids=lambda v: v["id"])
def test_fret_geometry_vectors(vec: dict) -> None:
    span = fret_span_mm(vec["scale_mm"], vec["fret_a"], vec["fret_b"])
    assert span == pytest.approx(vec["expected_span_mm"], abs=1e-2)
    assert (span <= 100.0) == vec["playable_beginner_100mm"]
    assert (span <= 110.0) == vec["playable_intermediate_110mm"]
    assert (span <= 125.0) == vec["playable_advanced_125mm"]
    # Sanity check nut-to-fret position monotonicity
    assert fret_position_mm(vec["scale_mm"], 12) == pytest.approx(vec["scale_mm"] / 2.0, abs=1e-6)


@pytest.mark.parametrize("vec", VECTORS["viterbi_fingering"], ids=lambda v: v["id"])
def test_viterbi_fingering_vectors(vec: dict) -> None:
    path, cost = viterbi_finger(
        pitches_midi=vec["pitches_midi"],
        tuning=vec["tuning"],
        scale_mm=vec["scale_mm"],
        frets=vec["frets"],
        max_span_mm=vec["max_span_mm"],
        preferred_fret=vec["preferred_fret"],
        allow_open=vec["allow_open"],
    )
    assert [list(pos) for pos in path] == vec["expected_path"]
    assert cost == pytest.approx(vec["expected_cost"], abs=1e-4)


@pytest.mark.parametrize("vec", VECTORS["duration_rescaling"], ids=lambda v: v["id"])
def test_duration_rescaling_vectors(vec: dict) -> None:
    if "rounds" in vec:
        durs, lam, dropped = rescale_phase_durations(vec["rounds"], vec["phase_budget_s"])
        assert durs == vec["expected_durations_s"]
        assert sum(durs) == vec["phase_budget_s"]
        assert lam == pytest.approx(vec["expected_lambda"], abs=1e-6)
        assert dropped == vec["expected_dropped_ids"]
    else:
        q = quantize_block_cycles(
            vec["block_duration_s"],
            vec["countin_s"],
            vec["notes_per_cycle"],
            vec["bpm"],
            vec["subdiv"],
        )
        assert q["cycle_s"] == pytest.approx(vec["expected_cycle_s"], abs=1e-6)
        assert q["passes"] == vec["expected_passes"]
        assert q["actual_s"] == pytest.approx(vec["expected_actual_s"], abs=1e-6)
        assert q["remainder_s"] == pytest.approx(vec["expected_remainder_s"], abs=1e-6)


@pytest.mark.parametrize("vec", VECTORS["progression_rules"], ids=lambda v: v["id"])
def test_progression_vectors(vec: dict) -> None:
    if "ratings" in vec:
        assert RATING_SCORE_MAP == vec["ratings"]
        return

    inp = ProgressionInput(
        current_bpm=vec["current_bpm"],
        week_start_bpm=vec["week_start_bpm"],
        recent_scores=vec["recent_scores"],
        slow_stage_score=vec["slow_stage_score"],
        pain_score=vec["pain_score"],
        pain_events_7d=vec["pain_events_7d"],
    )
    out = compute_progression(inp)
    assert out.next_bpm_target == vec["expected_next_bpm"]
    assert out.rule == vec["expected_rule"]
    assert out.pain_restricted == vec["expected_pain_restricted"]
    assert out.progression_frozen == vec["expected_progression_frozen"]
    if "expected_semaphore" in vec:
        assert out.semaphore == vec["expected_semaphore"]
    if "expected_medical_advisory" in vec:
        assert out.medical_advisory == vec["expected_medical_advisory"]


@pytest.mark.parametrize("vec", VECTORS["theory_f7"], ids=lambda v: v["id"])
def test_theory_f7_vectors(vec: dict) -> None:
    if "query" in vec:
        res = solve_theory_query(vec["query"])
        ans = res.answer
        for k, expected_val in vec["expected"].items():
            assert ans[k] == expected_val, f"Mismatch for {vec['id']} key {k}: {ans[k]} != {expected_val}"
    else:
        preset = TUNING_PRESETS[vec["tuning"]]
        n = len(preset["open_midi"])
        tmap = {n - i: m for i, m in enumerate(preset["open_midi"])}
        pos = [list(p) for p in fretboard_candidates(vec["midi"], tmap)]
        assert pos == vec["expected_positions"]


def test_cursor_sync_mirror_probes() -> None:
    cm = VECTORS["cursor_sync_mirror"]
    for probe in cm["probes"]:
        res = cursor_lookup(
            cm["round_passes"],
            cm["notes"],
            probe["t_audible_s"],
            probe["manual_factor"],
        )
        assert res["pass_index"] == probe["expected_pass_index"]
        assert res["stage_label"] == probe["expected_stage_label"]
        assert res["qstamp"] == pytest.approx(probe["expected_qstamp"], abs=1e-4)
        assert res["active_note_id"] == probe["expected_note_id"]
        assert res["active_tab_note_id"] == probe["expected_tab_note_id"]


def test_golden_mei_reference_hash_and_validation() -> None:
    ref = VECTORS["golden_mei_reference"]
    mei_path = CONTRACTS_DIR.parent / ref["path"]
    mei_xml = mei_path.read_text(encoding="utf-8")

    computed = compute_mei_content_hash(mei_xml)
    assert computed == ref["content_hash"]

    # Validate MEI standalone + against expected duration manifest
    synthetic_manifest = {
        "content_hash": ref["content_hash"],
        "total_duration_s": ref["total_duration_s"],
        "rounds": [
            {"round_id": "r01", "duration_s": ref["round_durations_s"][0]},
            {"round_id": "r02", "duration_s": ref["round_durations_s"][1]},
            {"round_id": "r03", "duration_s": ref["round_durations_s"][2]},
        ],
    }
    violations = validate_mei_xml(mei_xml, manifest=synthetic_manifest)
    assert violations == [], f"Unexpected MEI violations on golden reference: {violations}"
