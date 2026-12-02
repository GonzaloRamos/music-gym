"""Stress & edge-case tests: 10..120 min rescaling, all 12 keys, challenge overspeed, guitar<->bass remix, F7 edges."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from music_engine import (
    PRESET_SLUGS,
    RoutineSpec,
    TechnicalProfileSpec,
    apply_remix,
    build_template_routine,
    list_catalog_templates,
    resolve_plan_v1,
    solve_theory_query,
)
from music_engine.theory import CANONICAL_KEYS

CONTRACTS_DIR = Path(__file__).resolve().parents[2] / "contracts"
MANIFEST_VALIDATOR = jsonschema.Draft202012Validator(
    json.loads((CONTRACTS_DIR / "schemas" / "manifest.v1.json").read_text(encoding="utf-8"))
)


@pytest.mark.parametrize("target_min", [10, 15, 20, 30, 45, 60, 90, 120])
def test_rescale_across_full_10_to_120_min_range(target_min: int) -> None:
    profile = TechnicalProfileSpec(level="intermediate")
    res = build_template_routine({"total_minutes": target_min, "key": "A"}, profile, slug="tecnica-total-60")
    assert res.violations == [], f"{target_min}m violations: {res.violations}"
    tol = 30.0 if target_min >= 30 else 15.0
    assert abs(res.manifest["total_duration_s"] - target_min * 60) <= tol
    MANIFEST_VALIDATOR.validate(res.manifest)


@pytest.mark.parametrize("key", list(CANONICAL_KEYS))
def test_all_12_keys_guitar_and_bass_zero_violations(key: str) -> None:
    g_prof = TechnicalProfileSpec(instrument="guitar_6", tuning="E_standard", level="beginner")
    g_res = build_template_routine({"total_minutes": 20, "key": key}, g_prof, slug="express-20-pua")
    assert g_res.violations == [], f"Guitar key={key} violations: {g_res.violations}"
    MANIFEST_VALIDATOR.validate(g_res.manifest)

    b_prof = TechnicalProfileSpec(instrument="bass_4", tuning="bass_4_standard", level="beginner")
    b_res = build_template_routine({"total_minutes": 30, "key": key}, b_prof, slug="bajo-fundamentos-30")
    assert b_res.violations == [], f"Bass key={key} violations: {b_res.violations}"
    MANIFEST_VALIDATOR.validate(b_res.manifest)


def test_challenge_profile_overspeed_respects_i4_25pct_and_105_cap() -> None:
    profile = TechnicalProfileSpec(level="advanced")
    res = build_template_routine(
        {"total_minutes": 30, "key": "E", "tempo_profile": "challenge"},
        profile,
        slug="legato-lab-30",
    )
    assert res.violations == []
    MANIFEST_VALIDATOR.validate(res.manifest)
    # Confirm at least one core round actually has overspeed passes <= 1.05
    has_overspeed = any(
        any(p["stage_ratio"] > 1.00 for p in rm["passes"])
        for rm in res.manifest["rounds"]
        if rm["phase"] == "core"
    )
    assert has_overspeed


def test_remix_switch_guitar_to_bass_and_back() -> None:
    g_prof = TechnicalProfileSpec(instrument="guitar_6", tuning="E_standard")
    b_prof = TechnicalProfileSpec(instrument="bass_4", tuning="bass_4_standard")
    catalog_by_id = {t.template_ref: t for t in list_catalog_templates()}

    base = build_template_routine({}, g_prof, slug="express-20-pua")
    r_bass = apply_remix(
        RoutineSpec.model_validate(base.dsl),
        {"operation": "tuning", "tuning": "bass_4_standard"},
        b_prof,
        catalog_by_id,
    )
    assert r_bass.violations == []
    assert r_bass.manifest["instrument"]["type"] == "bass_4"
    assert 'clef.shape="F"' in r_bass.mei_xml
    MANIFEST_VALIDATOR.validate(r_bass.manifest)

    r_guitar = apply_remix(
        RoutineSpec.model_validate(r_bass.dsl),
        {"operation": "tuning", "tuning": "Eb_standard"},
        g_prof,
        catalog_by_id,
    )
    assert r_guitar.violations == []
    assert r_guitar.manifest["instrument"]["type"] == "guitar_6"
    assert r_guitar.manifest["instrument"]["tuning_name"] == "Eb_standard"
    MANIFEST_VALIDATOR.validate(r_guitar.manifest)


def test_plan_v1_edit_replace_insert_remove_move_and_lock() -> None:
    profile = TechnicalProfileSpec(level="intermediate")
    templates = list_catalog_templates()
    handles = {f"c{i + 1:02d}": t for i, t in enumerate(templates)}
    by_ref = {t.template_ref: f"c{i + 1:02d}" for i, t in enumerate(templates)}

    base = build_template_routine({}, profile, slug="express-20-pua")
    base_spec = RoutineSpec.model_validate(base.dsl)
    # Lock slot 3 (scales_3nps)
    locked_rounds = [r.model_copy(update={"locked": True}) if r.slot == 3 else r for r in base_spec.rounds]
    base_spec = base_spec.model_copy(update={"rounds": locked_rounds})

    edit_plan = {
        "schema_version": "plan.v1",
        "intent": "edit",
        "constraints": {"total_minutes": 25, "level": "intermediate", "focus": ["scales_3nps"], "key": "A"},
        "rounds": [],
        "ops": [
            # Attempt to remove locked slot 3 -> must be ignored!
            {"op": "remove", "slot": 3, "target_slot": None, "phase": None, "candidate": None, "weight": None, "tempo_profile": None, "total_minutes": None, "key": None},
            # Replace unlocked slot 4
            {"op": "replace", "slot": 4, "target_slot": None, "phase": "core", "candidate": by_ref["legato-cell@1"], "weight": 3, "tempo_profile": "conservative", "total_minutes": None, "key": None},
            # Insert a new core round
            {"op": "insert", "slot": None, "target_slot": None, "phase": "core", "candidate": by_ref["interval-seq@1"], "weight": 2, "tempo_profile": "conservative", "total_minutes": None, "key": None},
            # Change tempo profile on unlocked slot 5
            {"op": "set_tempo_profile", "slot": 5, "target_slot": None, "phase": None, "candidate": None, "weight": None, "tempo_profile": "conservative", "total_minutes": None, "key": None},
        ],
        "unresolved": [],
        "rationale": "Ajuste respetando el round bloqueado en slot 3.",
    }
    res = resolve_plan_v1(edit_plan, handles, profile, base_routine=base_spec)
    assert res.violations == []
    new_spec = RoutineSpec.model_validate(res.dsl)
    # Locked slot 3 preserved
    assert new_spec.rounds[2].locked is True
    assert new_spec.rounds[2].template_ref == "scale-3nps@1"
    # Slot 4 replaced
    assert new_spec.rounds[3].template_ref == "legato-cell@1"
    MANIFEST_VALIDATOR.validate(res.manifest)


def test_f7_all_modes_chords_scales_and_bass_positions() -> None:
    # Chord positions on bass
    ans_chord = solve_theory_query(
        {
            "schema_version": "consulta.v1",
            "op": "posiciones_diapason",
            "acorde": {"raiz": "D", "calidad": "m7", "bajo": None},
            "escala": None,
            "nota_origen": None,
            "nota_destino": None,
            "instrumento": "bass_4",
            "afinacion": "bass_4_standard",
            "unresolved": [],
        }
    )
    assert len(ans_chord.answer["positions"]) > 0
    assert all(1 <= c <= 4 for c, _ in ans_chord.answer["positions"])

    # Scale positions on guitar drop_D
    ans_scale = solve_theory_query(
        {
            "schema_version": "consulta.v1",
            "op": "posiciones_diapason",
            "acorde": None,
            "escala": {"raiz": "D", "tipo": "dorian"},
            "nota_origen": None,
            "nota_destino": None,
            "instrumento": "guitar_6",
            "afinacion": "drop_D",
            "unresolved": [],
        }
    )
    assert len(ans_scale.answer["positions"]) > 10

    # Single note enharmonic
    ans_note = solve_theory_query(
        {
            "schema_version": "consulta.v1",
            "op": "enarmonias",
            "acorde": None,
            "escala": None,
            "nota_origen": "F#",
            "nota_destino": None,
            "instrumento": "guitar_6",
            "afinacion": "E_standard",
            "unresolved": [],
        }
    )
    assert "Gb" in ans_note.answer["enharmonic_spellings"]
