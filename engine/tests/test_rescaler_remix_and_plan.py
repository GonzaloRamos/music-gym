"""Tests for duration rescaling, all 8 remix operations, plan.v1 resolution, and MEI determinism."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path

import jsonschema
import pytest

from music_engine import (
    RoutineSpec,
    TechnicalProfileSpec,
    apply_remix,
    build_template_routine,
    compute_mei_content_hash,
    list_catalog_templates,
    resolve_plan_v1,
)

CONTRACTS_DIR = Path(__file__).resolve().parents[2] / "contracts"
MANIFEST_VALIDATOR = jsonschema.Draft202012Validator(
    json.loads((CONTRACTS_DIR / "schemas" / "manifest.v1.json").read_text(encoding="utf-8"))
)
PLAN_VALIDATOR = jsonschema.Draft202012Validator(
    json.loads((CONTRACTS_DIR / "schemas" / "plan.v1.json").read_text(encoding="utf-8"))
)


def test_remix_all_8_operations_and_lock_protection() -> None:
    profile = TechnicalProfileSpec(level="intermediate")
    base_res = build_template_routine({}, profile, slug="tecnica-total-60")
    routine = RoutineSpec.model_validate(base_res.dsl)
    catalog_by_id = {t.template_ref: t for t in list_catalog_templates()}

    # 1. Rescale 60 -> 20 min (generates coverage_debt and stays valid I1..I15)
    r_20 = apply_remix(routine, {"operation": "rescale", "target_minutes": 20}, profile, catalog_by_id)
    assert r_20.violations == []
    assert len(r_20.coverage_debt) >= 1
    assert abs(r_20.manifest["total_duration_s"] - 1200.0) <= 15.0
    MANIFEST_VALIDATOR.validate(r_20.manifest)

    # 2. Transpose A -> Eb
    r_tr = apply_remix(routine, {"operation": "transpose", "key": "Eb"}, profile, catalog_by_id)
    assert r_tr.violations == []
    assert r_tr.manifest["key"] == "Eb"
    assert r_tr.content_hash != base_res.content_hash

    # 3. Toggle lock on slot 4, then verify swap_round & transpose skip locked slot 4
    r_locked = apply_remix(routine, {"operation": "toggle_lock", "slot": 4}, profile, catalog_by_id)
    locked_routine = RoutineSpec.model_validate(r_locked.dsl)
    assert locked_routine.rounds[3].locked is True
    orig_ref_slot4 = locked_routine.rounds[3].template_ref

    r_swap_locked = apply_remix(
        locked_routine,
        {"operation": "swap_round", "slot": 4, "exercise_id": "interval-seq@1"},
        profile,
        catalog_by_id,
    )
    assert RoutineSpec.model_validate(r_swap_locked.dsl).rounds[3].template_ref == orig_ref_slot4

    # 4. Swap unlocked slot 5
    r_swapped = apply_remix(
        locked_routine,
        {"operation": "swap_round", "slot": 5, "exercise_id": "interval-seq-fourths@1"},
        profile,
        catalog_by_id,
    )
    assert r_swapped.violations == []
    assert RoutineSpec.model_validate(r_swapped.dsl).rounds[4].template_ref == "interval-seq-fourths@1"

    # 5. Tempo profile -> conservative (60/70/80)
    r_cons = apply_remix(
        routine,
        {"operation": "tempo_profile", "tempo_profile": "conservative"},
        profile,
        catalog_by_id,
    )
    assert r_cons.violations == []
    assert all(
        all(p["stage_ratio"] <= 0.80 + 1e-6 for p in rm["passes"])
        for rm in r_cons.manifest["rounds"]
    )

    # 6. Tuning -> drop_D
    r_dropd = apply_remix(routine, {"operation": "tuning", "tuning": "drop_D"}, profile, catalog_by_id)
    assert r_dropd.violations == []
    assert r_dropd.manifest["instrument"]["tuning_name"] == "drop_D"
    assert 'tuning.standard="guitar.drop.D"' in r_dropd.mei_xml

    # 7. Reorder within core phase (slot 5 -> slot 6)
    r_reord = apply_remix(
        routine,
        {"operation": "reorder", "slot": 5, "target_slot": 6},
        profile,
        catalog_by_id,
    )
    assert r_reord.violations == []
    assert RoutineSpec.model_validate(r_reord.dsl).rounds[5].template_ref == routine.rounds[4].template_ref

    # 8. Fork
    r_fork = apply_remix(
        routine,
        {"operation": "fork", "title": "Mi Rutina Custom"},
        profile,
        catalog_by_id,
    )
    assert r_fork.violations == []
    fork_dsl = RoutineSpec.model_validate(r_fork.dsl)
    assert fork_dsl.version == routine.version + 1
    assert fork_dsl.fork_of == "tecnica-total-60@1"
    assert fork_dsl.title == "Mi Rutina Custom"


def test_resolve_plan_v1_generate_edit_and_import() -> None:
    profile = TechnicalProfileSpec(level="intermediate")
    templates = list_catalog_templates()
    handles = {f"c{i + 1:02d}": t for i, t in enumerate(templates)}
    by_ref_handle = {t.template_ref: f"c{i + 1:02d}" for i, t in enumerate(templates)}

    # F1: generate
    plan_gen = {
        "schema_version": "plan.v1",
        "intent": "generate",
        "constraints": {
            "total_minutes": 30,
            "level": "intermediate",
            "focus": ["legato"],
            "key": "D",
        },
        "rounds": [
            {"slot": 1, "phase": "warmup", "candidate": by_ref_handle["perm-1234@1"], "weight": 2, "tempo_profile": "steady", "key": "D", "label": None},
            {"slot": 2, "phase": "core", "candidate": by_ref_handle["legato-cell@1"], "weight": 4, "tempo_profile": "standard", "key": "D", "label": None},
            {"slot": 3, "phase": "core", "candidate": by_ref_handle["interval-seq@1"], "weight": 2, "tempo_profile": "conservative", "key": "D", "label": None},
            {"slot": 4, "phase": "core", "candidate": by_ref_handle["legato-cell-sixteenths@1"], "weight": 3, "tempo_profile": "standard", "key": "D", "label": None},
            {"slot": 5, "phase": "cooldown", "candidate": by_ref_handle["arp-chords@1"], "weight": 2, "tempo_profile": "steady", "key": "D", "label": None},
        ],
        "ops": [],
        "unresolved": [],
        "rationale": "Sesión de 30 minutos enfocada en ligados en Re con recuperación interválica.",
    }
    PLAN_VALIDATOR.validate(plan_gen)
    gen_res = resolve_plan_v1(plan_gen, handles, profile)
    assert gen_res.violations == []
    assert gen_res.manifest["key"] == "D"
    MANIFEST_VALIDATOR.validate(gen_res.manifest)

    # F2: edit
    base_routine = RoutineSpec.model_validate(gen_res.dsl)
    plan_edit = {
        "schema_version": "plan.v1",
        "intent": "edit",
        "constraints": {
            "total_minutes": 25,
            "level": "intermediate",
            "focus": ["legato"],
            "key": "E",
        },
        "rounds": [],
        "ops": [
            {
                "op": "set_total",
                "slot": None,
                "target_slot": None,
                "phase": None,
                "candidate": None,
                "weight": None,
                "tempo_profile": None,
                "total_minutes": 25,
                "key": None,
            },
            {
                "op": "set_key",
                "slot": None,
                "target_slot": None,
                "phase": None,
                "candidate": None,
                "weight": None,
                "tempo_profile": None,
                "total_minutes": None,
                "key": "E",
            },
        ],
        "unresolved": [],
        "rationale": "Ajuste a 25 minutos y transposición a Mi.",
    }
    PLAN_VALIDATOR.validate(plan_edit)
    edit_res = resolve_plan_v1(plan_edit, handles, profile, base_routine=base_routine)
    assert edit_res.violations == []
    assert edit_res.manifest["key"] == "E"
    assert abs(edit_res.manifest["total_duration_s"] - 1500.0) <= 15.0
    MANIFEST_VALIDATOR.validate(edit_res.manifest)

    # F6: import with unmatched teacher slot (candidate=None)
    plan_import = {
        "schema_version": "plan.v1",
        "intent": "import",
        "constraints": {
            "total_minutes": 20,
            "level": "beginner",
            "focus": ["scales_3nps"],
            "key": "G",
        },
        "rounds": [
            {"slot": 1, "phase": "warmup", "candidate": by_ref_handle["repeated-notes@1"], "weight": 2, "tempo_profile": "steady", "key": "G", "label": None},
            {"slot": 2, "phase": "core", "candidate": None, "weight": 4, "tempo_profile": "standard", "key": "G", "label": "Estudio docente de escala Sol"},
            {"slot": 3, "phase": "cooldown", "candidate": by_ref_handle["arp-chords@1"], "weight": 2, "tempo_profile": "steady", "key": "G", "label": None},
        ],
        "ops": [],
        "unresolved": [],
        "rationale": "Importación normalizada desde guía del docente.",
    }
    PLAN_VALIDATOR.validate(plan_import)
    imp_res = resolve_plan_v1(plan_import, handles, profile)
    assert imp_res.violations == []
    assert imp_res.manifest["rounds"][1]["label"] == "Estudio docente de escala Sol"
    MANIFEST_VALIDATOR.validate(imp_res.manifest)


def test_mei_content_hash_nfc_invariance() -> None:
    profile = TechnicalProfileSpec()
    res = build_template_routine({}, profile, slug="express-15")
    nfd_xml = unicodedata.normalize("NFD", res.mei_xml)
    assert compute_mei_content_hash(nfd_xml) == res.content_hash
