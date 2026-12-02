"""Tests for all 9 deterministic generators, catalog integrity, and all 8 preset routines."""

from __future__ import annotations

import json
import re
from pathlib import Path

import jsonschema
import pytest

from music_engine import (
    GENERATOR_REGISTRY,
    InstrumentSpec,
    PRESET_SLUGS,
    TechnicalProfileSpec,
    build_template_routine,
    generate_exercise,
    list_catalog_templates,
    list_preset_routines,
    validate_invariants,
)
from music_engine.models import RoutineSpec

CONTRACTS_DIR = Path(__file__).resolve().parents[2] / "contracts"
MANIFEST_SCHEMA = json.loads((CONTRACTS_DIR / "schemas" / "manifest.v1.json").read_text(encoding="utf-8"))
MANIFEST_VALIDATOR = jsonschema.Draft202012Validator(MANIFEST_SCHEMA)
SQL_LABEL_RE = re.compile(r"^[A-Za-z0-9ÁÉÍÓÚáéíóúÑñÜü .,:/()\-+#]+$")


def test_catalog_templates_ip_clean_and_sql_safe() -> None:
    templates = list_catalog_templates()
    assert len(templates) >= 9

    # All 9 canonical generator template refs must exist verbatim
    refs = {t.template_ref for t in templates}
    for required_ref in (
        "repeated-notes@1",
        "perm-1234@1",
        "scale-3nps@1",
        "interval-seq@1",
        "string-skip@1",
        "sweep-triad@1",
        "legato-cell@1",
        "arp-chords@1",
        "bass-simandl@1",
    ):
        assert required_ref in refs, f"Missing canonical template {required_ref}"

    # Unique (template_id, version) matching PostgreSQL UNIQUE constraint
    keys = [(t.template_id, t.version) for t in templates]
    assert len(keys) == len(set(keys))

    for tpl in templates:
        assert 1 <= len(tpl.label) <= 60
        assert SQL_LABEL_RE.match(tpl.label), f"Label fails SQL CHECK regex: {tpl.label!r}"
        assert tpl.license in ("original", "public_domain", "licensed")
        combined = f"{tpl.template_id} {tpl.label} {tpl.theory_spec}".lower()
        assert "chop builder" not in combined
        assert "gambale" not in combined


@pytest.mark.parametrize("gen_ref", list(GENERATOR_REGISTRY.keys()))
@pytest.mark.parametrize("key", ["C", "Eb", "A", "Gb"])
@pytest.mark.parametrize("level,max_span", [("beginner", 100.0), ("intermediate", 110.0), ("advanced", 125.0)])
def test_all_generators_deterministic_and_playable(
    gen_ref: str,
    key: str,
    level: str,
    max_span: float,
) -> None:
    if gen_ref == "bass-simandl@1":
        inst = InstrumentSpec.from_tuning("bass_4", "bass_4_standard")
    else:
        inst = InstrumentSpec.from_tuning("guitar_6", "E_standard")

    tmap = inst.tuning_map()
    ex1 = generate_exercise(gen_ref, key=key, instrument=inst, max_span_mm=max_span, subdiv=4)
    ex2 = generate_exercise(gen_ref, key=key, instrument=inst, max_span_mm=max_span, subdiv=4)

    # Strict determinism
    assert ex1 == ex2
    assert len(ex1.notes) > 0
    assert ex1.beats_per_pass >= 1.0
    assert len(ex1.harmony_chords) >= 1

    for note in ex1.notes:
        assert note.course in tmap
        assert 0 <= note.fret <= inst.frets
        assert note.midi == tmap[note.course] + note.fret
        assert 0 <= note.finger <= 4
        assert note.artic in ("dnbow", "upbow", "hammer", "pull", "none")


@pytest.mark.parametrize("tuning_name", ["E_standard", "Eb_standard", "D_standard", "drop_D"])
def test_guitar_tunings_supported(tuning_name: str) -> None:
    profile = TechnicalProfileSpec(instrument="guitar_6", tuning=tuning_name, level="intermediate")
    resolved = build_template_routine({"total_minutes": 20, "key": "D", "tuning": tuning_name}, profile)
    assert resolved.violations == []
    assert resolved.manifest["instrument"]["tuning_name"] == tuning_name
    MANIFEST_VALIDATOR.validate(resolved.manifest)


def test_list_preset_routines_returns_all_8() -> None:
    profile = TechnicalProfileSpec()
    presets = list_preset_routines(profile)
    assert len(presets) == 8
    assert [p["slug"] for p in presets] == list(PRESET_SLUGS)
    assert "bajo-fundamentos-30" in [p["slug"] for p in presets]


@pytest.mark.parametrize("slug", list(PRESET_SLUGS))
@pytest.mark.parametrize("level", ["beginner", "intermediate", "advanced"])
def test_all_8_preset_routines_pass_i1_i15_and_manifest_schema(slug: str, level: str) -> None:
    if slug == "bajo-fundamentos-30":
        profile = TechnicalProfileSpec(instrument="bass_4", tuning="bass_4_standard", level=level)
    else:
        profile = TechnicalProfileSpec(instrument="guitar_6", tuning="E_standard", level=level)

    resolved = build_template_routine({}, profile, slug=slug)
    assert resolved.violations == [], f"Preset {slug} ({level}) violations: {resolved.violations}"
    assert resolved.content_hash.startswith("sha256:")
    assert len(resolved.content_hash) == 71

    # Full Draft 2020-12 JSON Schema validation against contracts/schemas/manifest.v1.json
    MANIFEST_VALIDATOR.validate(resolved.manifest)

    # Re-validate explicitly via validate_invariants
    dsl_model = RoutineSpec.model_validate(resolved.dsl)
    assert validate_invariants(dsl_model, resolved.manifest, resolved.mei_xml, profile) == []

    # Determinism check: calling twice produces identical XML & hash
    resolved2 = build_template_routine({}, profile, slug=slug)
    assert resolved.mei_xml == resolved2.mei_xml
    assert resolved.content_hash == resolved2.content_hash
