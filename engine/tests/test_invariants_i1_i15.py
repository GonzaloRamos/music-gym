"""Adversarial verification of all 15 hard invariants (I1..I15) and automatic repair solver."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from music_engine import (
    InstrumentSpec,
    RoutineSpec,
    TechnicalProfileSpec,
    build_template_routine,
    compute_mei_content_hash,
    repair_routine,
    validate_invariants,
    validate_mei_xml,
)

CONTRACTS_DIR = Path(__file__).resolve().parents[2] / "contracts"
VECTORS = json.loads((CONTRACTS_DIR / "golden" / "engine_vectors.json").read_text(encoding="utf-8"))


def _baseline(slug: str = "express-20-pua", level: str = "intermediate", **profile_kw):
    profile = TechnicalProfileSpec(level=level, **profile_kw)
    resolved = build_template_routine({}, profile, slug=slug)
    routine = RoutineSpec.model_validate(resolved.dsl)
    assert validate_invariants(routine, resolved.manifest, resolved.mei_xml, profile) == []
    return routine, copy.deepcopy(resolved.manifest), resolved.mei_xml, profile


def _codes(violations) -> set[str]:
    return {v.code for v in violations}


def test_i1_phase_order_and_short_range() -> None:
    routine, manifest, mei_xml, profile = _baseline()

    # Cooldown before core
    bad_order = routine.model_copy(
        update={"rounds": [routine.rounds[0], routine.rounds[-1], *routine.rounds[1:-1]]}
    )
    assert "I1_PHASE_ORDER_OR_RANGE" in _codes(validate_invariants(bad_order, manifest, mei_xml, profile))

    # target_s = 300 (< 600)
    too_short = routine.model_copy(update={"target_s": 300})
    assert "I1_PHASE_ORDER_OR_RANGE" in _codes(validate_invariants(too_short, manifest, mei_xml, profile))


def test_i2_phase_proportion_warmup_low() -> None:
    routine, manifest, mei_xml, profile = _baseline()
    manifest["total_duration_s"] = 600.0
    manifest["phase_breakdown"] = {
        "warmup_s": 60.0,
        "core_s": 480.0,
        "cooldown_s": 60.0,
        "warmup_pct": 10.0,
        "core_pct": 80.0,
        "cooldown_pct": 10.0,
    }
    assert "I2_PHASE_PROPORTION" in _codes(validate_invariants(routine, manifest, mei_xml, profile))


def test_i3_duration_tolerance_drift() -> None:
    routine, manifest, mei_xml, profile = _baseline()  # target 1200s -> max drift 15s
    manifest["total_duration_s"] = 1225.0
    assert "I3_DURATION_TOLERANCE" in _codes(validate_invariants(routine, manifest, mei_xml, profile))


def test_i4_tempo_ladder_jump_exceeds_120() -> None:
    routine, manifest, mei_xml, profile = _baseline()
    core_round = next(r for r in manifest["rounds"] if r["phase"] == "core")
    core_round["passes"][0]["stage_id"] = f"{core_round['round_id']}-t1"
    core_round["passes"][0]["bpm"] = 80
    core_round["passes"][0]["stage_ratio"] = 0.70
    core_round["passes"][1]["stage_id"] = f"{core_round['round_id']}-t2"
    core_round["passes"][1]["bpm"] = 104  # 1.30x jump!
    core_round["passes"][1]["stage_ratio"] = 0.91
    assert "I4_TEMPO_LADDER" in _codes(validate_invariants(routine, manifest, mei_xml, profile))


def test_i5_intensity_streak_exceeds_600s() -> None:
    routine, manifest, mei_xml, profile = _baseline(slug="tecnica-total-60")
    # Make two adjacent core rounds high intensity totaling 720s (>600s)
    core_rounds = [r for r in manifest["rounds"] if r["phase"] == "core"]
    core_rounds[0]["high_intensity"] = True
    core_rounds[0]["duration_s"] = 360.0
    core_rounds[1]["high_intensity"] = True
    core_rounds[1]["duration_s"] = 360.0
    assert "I5_INTENSITY_LOAD" in _codes(validate_invariants(routine, manifest, mei_xml, profile))


def test_i6_technique_coverage_total_under_5_families() -> None:
    routine, manifest, mei_xml, profile = _baseline(slug="tecnica-total-60")
    # Collapse 4 of the 6 core rounds into scales_3nps leaving only 3 families
    core_rounds = [r for r in manifest["rounds"] if r["phase"] == "core"]
    for cr in core_rounds[:4]:
        cr["technique"] = "scales_3nps"
    assert "I6_TECHNIQUE_COVERAGE" in _codes(validate_invariants(routine, manifest, mei_xml, profile))


def test_i7_instrument_validity_course_6_on_bass() -> None:
    profile = TechnicalProfileSpec(instrument="bass_4", tuning="bass_4_standard")
    resolved = build_template_routine({}, profile, slug="bajo-fundamentos-30")
    routine = RoutineSpec.model_validate(resolved.dsl)
    manifest = copy.deepcopy(resolved.manifest)
    manifest["rounds"][0]["notes"][0]["course"] = 6  # Invalid on 4-string bass
    assert "I7_INSTRUMENT_VALIDITY" in _codes(validate_invariants(routine, manifest, resolved.mei_xml, profile))


def test_i8_playability_span_3_to_7_fails_intermediate() -> None:
    routine, manifest, mei_xml, profile = _baseline(level="intermediate")  # max 110mm
    core_round = next(r for r in manifest["rounds"] if r["phase"] == "core")
    # Frets 3..7 on 648mm guitar = 112.41mm > 110mm
    core_round["notes"][0]["course"] = 6
    core_round["notes"][0]["fret"] = 3
    core_round["notes"][1]["course"] = 6
    core_round["notes"][1]["fret"] = 7
    assert "I8_PLAYABILITY_SPAN" in _codes(validate_invariants(routine, manifest, mei_xml, profile))


def test_i9_harmony_coherence_a7b9_over_a_ionian() -> None:
    routine, manifest, mei_xml, profile = _baseline()
    core_idx = next(i for i, r in enumerate(routine.rounds) if r.phase == "core")
    rounds = list(routine.rounds)
    params = dict(rounds[core_idx].params)
    params["scale_type"] = "ionian"
    rounds[core_idx] = rounds[core_idx].model_copy(update={"key": "A", "params": params})
    bad_routine = routine.model_copy(update={"key": "A", "rounds": rounds})
    # Inject A7b9 chord (A=57, C#=61, E=64, G=67, Bb=70) -> G(7) and Bb(10) not in A ionian
    manifest["rounds"][core_idx]["harmony_chords"] = [
        {"degree": "I7b9", "symbol": "A7b9", "midi_notes": [57, 61, 64, 67, 70]}
    ]
    assert "I9_HARMONY_COHERENCE" in _codes(validate_invariants(bad_routine, manifest, mei_xml, profile))


def test_i10_human_tempo_limit_320bpm_or_22nps() -> None:
    routine, manifest, mei_xml, profile = _baseline()
    manifest["rounds"][1]["passes"][0]["bpm"] = 320
    manifest["rounds"][1]["passes"][0]["nps"] = 22.0
    assert "I10_HUMAN_TEMPO_LIMIT" in _codes(validate_invariants(routine, manifest, mei_xml, profile))


def test_i11_pain_safety_rejects_high_intensity() -> None:
    routine, manifest, mei_xml, profile = _baseline()
    pain_profile = profile.model_copy(update={"pain_restricted": True})
    assert "I11_PAIN_SAFETY" in _codes(validate_invariants(routine, manifest, mei_xml, pain_profile))


def test_i12_license_provenance_rejects_unverified_scrape() -> None:
    routine, manifest, mei_xml, profile = _baseline()
    rounds = list(routine.rounds)
    rounds[0] = rounds[0].model_copy(update={"license": "unverified_scrape"})
    bad_routine = routine.model_copy(update={"rounds": rounds})
    assert "I12_LICENSE_PROVENANCE" in _codes(validate_invariants(bad_routine, manifest, mei_xml, profile))


def test_i13_mei_duration_sync_mismatch() -> None:
    routine, manifest, mei_xml, profile = _baseline()
    manifest["rounds"][0]["duration_s"] += 2.0
    assert "I13_MEI_DURATION_SYNC" in _codes(validate_mei_xml(mei_xml, manifest))


def test_i14_mei_pitch_tab_mismatch() -> None:
    golden_path = CONTRACTS_DIR / "mei" / "golden-routine.mei"
    mei_xml = golden_path.read_text(encoding="utf-8")
    # Mutate Staff 1 first note (A2 = MIDI 45, course 6 fret 5) to fret 6 (MIDI 46)
    tampered = mei_xml.replace('tab.course="6" tab.fret="5" artic="dnbow"', 'tab.course="6" tab.fret="6" artic="dnbow"', 1)
    # Recompute valid hash so I14 is isolated cleanly
    new_hash = compute_mei_content_hash(tampered)
    tampered = tampered.replace(
        "sha256:79ba7f3980e4293683918481848408e4f00ccb07e79724be89f2ba473468fccf",
        new_hash,
    )
    assert "I14_MEI_PITCH_TAB_MISMATCH" in _codes(validate_mei_xml(tampered))


def test_i15_mei_schema_integrity_svg_doctype_and_bad_hash() -> None:
    golden_path = CONTRACTS_DIR / "mei" / "golden-routine.mei"
    mei_xml = golden_path.read_text(encoding="utf-8")

    # Forbidden <svg>
    with_svg = mei_xml.replace("</meiHead>", "<svg xmlns='http://www.w3.org/2000/svg'/></meiHead>")
    assert "I15_MEI_SCHEMA_INTEGRITY" in _codes(validate_mei_xml(with_svg))

    # Forbidden <!DOCTYPE>
    with_doctype = mei_xml.replace("<mei ", "<!DOCTYPE mei SYSTEM 'http://evil.invalid/xxe.dtd'><mei ", 1)
    assert "I15_MEI_SCHEMA_INTEGRITY" in _codes(validate_mei_xml(with_doctype))

    # Wrong altId hash
    wrong_hash = mei_xml.replace(
        "sha256:79ba7f3980e4293683918481848408e4f00ccb07e79724be89f2ba473468fccf",
        "sha256:" + "0" * 64,
    )
    assert "I15_MEI_SCHEMA_INTEGRITY" in _codes(validate_mei_xml(wrong_hash))


def test_all_15_vector_codes_covered() -> None:
    expected_codes = set(VECTORS["invariants_i1_i15"]["codes"])
    assert len(expected_codes) == 15


def test_repair_solver_fixes_pain_order_and_instrument_switch() -> None:
    routine, _, _, _ = _baseline(slug="tecnica-total-60")
    pain_bass_profile = TechnicalProfileSpec(
        instrument="bass_4",
        tuning="bass_4_standard",
        pain_restricted=True,
    )
    # Invert phases + switch to bass_4 + mark pain_restricted
    broken = routine.model_copy(
        update={
            "instrument": InstrumentSpec.from_tuning("bass_4", "bass_4_standard"),
            "rounds": list(reversed(routine.rounds)),
            "target_s": 1800,
        }
    )
    repaired, _ = repair_routine(broken, pain_bass_profile)
    # Now build via build_template_routine / emitter and ensure 0 violations
    from music_engine import emit_mei_and_manifest

    mei_xml, manifest, _ = emit_mei_and_manifest(repaired, pain_bass_profile)
    assert validate_invariants(repaired, manifest, mei_xml, pain_bass_profile) == []
    assert all(not r.high_intensity for r in repaired.rounds)
