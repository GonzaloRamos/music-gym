"""Unit tests for HITL H10 Full Round CRUD (add_round, edit_round, remove_round) in apply_remix."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from music_engine import (
    RoutineSpec,
    TechnicalProfileSpec,
    apply_remix,
    build_template_routine,
    list_catalog_templates,
    validate_mei_xml,
)

CONTRACTS_DIR = Path(__file__).resolve().parents[2] / "contracts"
MANIFEST_VALIDATOR = jsonschema.Draft202012Validator(
    json.loads((CONTRACTS_DIR / "schemas" / "manifest.v1.json").read_text(encoding="utf-8"))
)


def _setup(slug: str = "express-20-pua"):
    profile = TechnicalProfileSpec(level="intermediate")
    base = build_template_routine({}, profile, slug=slug)
    routine = RoutineSpec.model_validate(base.dsl)
    catalog_by_id = {t.template_ref: t for t in list_catalog_templates()}
    return routine, profile, catalog_by_id, base


def test_add_round_core_warmup_cooldown_and_insert_after_slot() -> None:
    routine, profile, catalog, base = _setup("express-20-pua")
    orig_count = len(routine.rounds)

    # 1. Add core round with custom label, key, tempo_profile, and insert_after_slot=3
    res_core = apply_remix(
        routine,
        {
            "operation": "add_round",
            "phase": "core",
            "exercise_id": "legato-cell@1",
            "duration_s": 180,
            "key": "D",
            "tempo_profile": "conservative",
            "label": "Ligados de precisión <script>",
            "insert_after_slot": 3,
        },
        profile,
        catalog,
    )
    assert res_core.violations == []
    assert res_core.content_hash != base.content_hash
    MANIFEST_VALIDATOR.validate(res_core.manifest)
    assert validate_mei_xml(res_core.mei_xml, res_core.manifest) == []

    dsl_core = RoutineSpec.model_validate(res_core.dsl)
    assert len(dsl_core.rounds) == orig_count + 1
    # Inserted right after slot 3 -> now at slot 4 (index 3)
    added = dsl_core.rounds[3]
    assert added.slot == 4
    assert added.round_id == "r04"
    assert added.phase == "core"
    assert added.template_ref == "legato-cell@1"
    assert added.key == "D"
    assert "<" not in added.label and ">" not in added.label
    assert len(added.label) <= 60
    assert "Ligados de precisión" in added.label
    assert added.label in res_core.mei_xml

    # 2. Add warmup round (preserves WU+ -> CORE+ -> CD+ order and survives repair_routine)
    res_wu = apply_remix(
        dsl_core,
        {
            "operation": "add_round",
            "phase": "warmup",
            "exercise_id": "perm-1234@1",
            "duration_s": 120,
            "label": "Calentamiento cromático extra",
        },
        profile,
        catalog,
    )
    assert res_wu.violations == []
    MANIFEST_VALIDATOR.validate(res_wu.manifest)
    dsl_wu = RoutineSpec.model_validate(res_wu.dsl)
    assert len(dsl_wu.rounds) == orig_count + 2
    assert any(r.label == "Calentamiento cromático extra" and r.phase == "warmup" for r in dsl_wu.rounds)
    phases = [r.phase for r in dsl_wu.rounds]
    assert phases == sorted(phases, key=lambda p: {"warmup": 0, "core": 1, "cooldown": 2}[p])

    # 3. Add cooldown round (even when pushing CD > 15%, repair_routine clamps gently without dropping it)
    res_cd = apply_remix(
        dsl_wu,
        {
            "operation": "add_round",
            "phase": "cooldown",
            "exercise_id": "arp-chords-cadence@1",
            "duration_s": 180,
            "label": "Cadencia final suave",
        },
        profile,
        catalog,
    )
    assert res_cd.violations == []
    MANIFEST_VALIDATOR.validate(res_cd.manifest)
    dsl_cd = RoutineSpec.model_validate(res_cd.dsl)
    assert len(dsl_cd.rounds) == orig_count + 3
    assert any(r.label == "Cadencia final suave" and r.phase == "cooldown" for r in dsl_cd.rounds)


def test_add_round_uuid_lookup_default_duration_and_validation_guards() -> None:
    routine, profile, _, _ = _setup("express-15")
    # Simulate backend DB UUID-keyed catalog_by_id
    tpls = list_catalog_templates()
    uuid_catalog = {f"00000000-0000-4000-8000-{i + 1:012d}": t for i, t in enumerate(tpls)}
    legato_uuid = next(k for k, v in uuid_catalog.items() if v.template_ref == "legato-cell@1")

    res = apply_remix(
        routine,
        {"operation": "add_round", "phase": "core", "exercise_id": legato_uuid},
        profile,
        uuid_catalog,
    )
    assert res.violations == []
    assert len(res.manifest["rounds"]) == len(routine.rounds) + 1
    assert any(r["template_ref"] == "legato-cell@1" for r in res.manifest["rounds"])

    # Invalid duration_s (<60 or >900)
    with pytest.raises(ValueError, match="60 y 900"):
        apply_remix(
            routine,
            {"operation": "add_round", "phase": "core", "exercise_id": legato_uuid, "duration_s": 45},
            profile,
            uuid_catalog,
        )
    with pytest.raises(ValueError, match="60 y 900"):
        apply_remix(
            routine,
            {"operation": "add_round", "phase": "core", "exercise_id": legato_uuid, "duration_s": 960},
            profile,
            uuid_catalog,
        )

    # Max 14 rounds guard
    cur = routine
    while len(cur.rounds) < 14:
        r_step = apply_remix(
            cur,
            {"operation": "add_round", "phase": "core", "exercise_id": legato_uuid, "duration_s": 120},
            profile,
            uuid_catalog,
        )
        assert r_step.violations == []
        cur = RoutineSpec.model_validate(r_step.dsl)
    assert len(cur.rounds) == 14
    with pytest.raises(ValueError, match="14 rounds"):
        apply_remix(
            cur,
            {"operation": "add_round", "phase": "core", "exercise_id": legato_uuid, "duration_s": 120},
            profile,
            uuid_catalog,
        )


def test_edit_round_partial_fields_phase_move_and_guards() -> None:
    routine, profile, catalog, base = _setup("express-20-pua")

    # 1. Partial edit on unlocked core slot 4: label, duration_s, key, exercise_id, tempo_profile
    res = apply_remix(
        routine,
        {
            "operation": "edit_round",
            "slot": 4,
            "label": "Ligados en Mi",
            "exercise_id": "legato-cell@1",
            "duration_s": 240,
            "key": "E",
            "tempo_profile": "conservative",
        },
        profile,
        catalog,
    )
    assert res.violations == []
    assert res.content_hash != base.content_hash
    MANIFEST_VALIDATOR.validate(res.manifest)
    assert validate_mei_xml(res.mei_xml, res.manifest) == []

    edited_dsl = RoutineSpec.model_validate(res.dsl)
    slot4 = edited_dsl.rounds[3]
    assert slot4.label == "Ligados en Mi"
    assert slot4.template_ref == "legato-cell@1"
    assert slot4.key == "E"
    assert slot4.tempo_profile == "conservative"
    assert abs(slot4.duration_s - 240) <= 20

    # 2. Move round across phases (core slot 4 -> warmup) when core still has >=1 round
    res_moved = apply_remix(
        edited_dsl,
        {"operation": "edit_round", "slot": 4, "phase": "warmup"},
        profile,
        catalog,
    )
    assert res_moved.violations == []
    MANIFEST_VALIDATOR.validate(res_moved.manifest)
    moved_dsl = RoutineSpec.model_validate(res_moved.dsl)
    assert len(moved_dsl.rounds) == len(edited_dsl.rounds)
    phases = [r.phase for r in moved_dsl.rounds]
    assert phases == sorted(phases, key=lambda p: {"warmup": 0, "core": 1, "cooldown": 2}[p])
    assert any(r.label == "Ligados en Mi" and r.phase == "warmup" for r in moved_dsl.rounds)

    # 3. Guard: cannot move last cooldown round out of cooldown
    cd_slot = next(r.slot for r in routine.rounds if r.phase == "cooldown")
    with pytest.raises(
        ValueError,
        match="Cada rutina necesita al menos un round de entrada en calor, núcleo y calma.",
    ):
        apply_remix(
            routine,
            {"operation": "edit_round", "slot": cd_slot, "phase": "core"},
            profile,
            catalog,
        )

    # 4. Guard: cannot edit locked round
    locked_res = apply_remix(routine, {"operation": "toggle_lock", "slot": 3}, profile, catalog)
    locked_routine = RoutineSpec.model_validate(locked_res.dsl)
    with pytest.raises(
        ValueError,
        match="El round está bloqueado; desbloquealo antes de editarlo.",
    ):
        apply_remix(
            locked_routine,
            {"operation": "edit_round", "slot": 3, "label": "Intento inválido"},
            profile,
            catalog,
        )

    # 5. Guard: nonexistent slot
    with pytest.raises(ValueError, match="No se encontró"):
        apply_remix(routine, {"operation": "edit_round", "slot": 12, "label": "X"}, profile, catalog)


def test_remove_round_reindexes_and_enforces_lock_and_last_in_phase_guards() -> None:
    routine, profile, catalog, base = _setup("express-20-pua")
    orig_count = len(routine.rounds)

    # 1. Remove unlocked core slot 4 (core has 4 rounds -> 3 remaining)
    res = apply_remix(routine, {"operation": "remove_round", "slot": 4}, profile, catalog)
    assert res.violations == []
    assert res.content_hash != base.content_hash
    MANIFEST_VALIDATOR.validate(res.manifest)
    assert validate_mei_xml(res.mei_xml, res.manifest) == []

    after_dsl = RoutineSpec.model_validate(res.dsl)
    assert len(after_dsl.rounds) == orig_count - 1
    assert [r.slot for r in after_dsl.rounds] == list(range(1, orig_count))
    assert [r.round_id for r in after_dsl.rounds] == [f"r{i:02d}" for i in range(1, orig_count)]
    assert after_dsl.target_s >= 600

    # 2. Guard: cannot remove last round in cooldown
    cd_slot = next(r.slot for r in after_dsl.rounds if r.phase == "cooldown")
    with pytest.raises(
        ValueError,
        match="Cada rutina necesita al menos un round de entrada en calor, núcleo y calma.",
    ):
        apply_remix(after_dsl, {"operation": "remove_round", "slot": cd_slot}, profile, catalog)

    # 3. Guard: cannot remove locked round
    locked_res = apply_remix(after_dsl, {"operation": "toggle_lock", "slot": 1}, profile, catalog)
    locked_routine = RoutineSpec.model_validate(locked_res.dsl)
    with pytest.raises(ValueError, match="bloqueado"):
        apply_remix(locked_routine, {"operation": "remove_round", "slot": 1}, profile, catalog)


def test_round_crud_on_bass_routine_preserves_bass_ergonomics_and_mei() -> None:
    profile = TechnicalProfileSpec(instrument="bass_4", tuning="bass_4_standard", level="beginner")
    base = build_template_routine({}, profile, slug="bajo-fundamentos-30")
    routine = RoutineSpec.model_validate(base.dsl)
    catalog = {t.template_ref: t for t in list_catalog_templates()}

    added = apply_remix(
        routine,
        {
            "operation": "add_round",
            "phase": "core",
            "exercise_id": "bass-octaves@1",
            "duration_s": 180,
            "label": "Octavas en Sol",
            "key": "G",
        },
        profile,
        catalog,
    )
    assert added.violations == []
    assert 'clef.shape="F"' in added.mei_xml
    MANIFEST_VALIDATOR.validate(added.manifest)
    assert any(r["label"] == "Octavas en Sol" for r in added.manifest["rounds"])


def test_round_crud_edge_min_600s_clamp_and_pain_safety() -> None:
    # 1. Removing rounds below 600s clamps target_s cleanly to 600s with 0 violations
    profile = TechnicalProfileSpec(level="intermediate")
    base = build_template_routine({"total_minutes": 10}, profile, slug="express-15")
    routine = RoutineSpec.model_validate(base.dsl)
    catalog = {t.template_ref: t for t in list_catalog_templates()}
    core_slots = [r.slot for r in routine.rounds if r.phase == "core"]
    assert len(core_slots) >= 2
    res_small = apply_remix(routine, {"operation": "remove_round", "slot": core_slots[-1]}, profile, catalog)
    assert res_small.violations == []
    assert res_small.dsl["target_s"] >= 600
    MANIFEST_VALIDATOR.validate(res_small.manifest)

    # 2. Adding a challenge core round under pain_restricted=True strips high intensity (I11 clean)
    pain_profile = TechnicalProfileSpec(level="intermediate", pain_restricted=True)
    res_pain = apply_remix(
        routine,
        {
            "operation": "add_round",
            "phase": "core",
            "exercise_id": "sweep-triad@1",
            "duration_s": 180,
            "tempo_profile": "challenge",
            "label": "Barrido suave",
        },
        pain_profile,
        catalog,
    )
    assert res_pain.violations == []
    assert all(not r["high_intensity"] for r in res_pain.manifest["rounds"])
    assert any(r["label"] == "Barrido suave" for r in res_pain.manifest["rounds"])

