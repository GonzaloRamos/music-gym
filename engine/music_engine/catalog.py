"""IP-clean catalog of canonical exercise templates and 8 preset routines (including bajo-fundamentos-30)."""

from __future__ import annotations

from typing import Any

from .models import (
    ExerciseTemplateSpec,
    InstrumentSpec,
    RoundSpec,
    RoutineSpec,
    TechnicalProfileSpec,
)

# All labels strictly satisfy SQL regex: ^[A-Za-z0-9ÁÉÍÓÚáéíóúÑñÜü .,:/()\-+#]+$
_CATALOG_TEMPLATES: tuple[ExerciseTemplateSpec, ...] = (
    # --- 9 Core Canonical Generators (exact template_id@1 from ENGINE_ABI.md) ---
    ExerciseTemplateSpec(
        template_id="repeated-notes",
        version=1,
        label="Púa alternada en tresillos",
        phase_default="warmup",
        technique="alt_picking",
        level="beginner",
        instrument="guitar_6",
        primary_hand="right",
        high_load=False,
        license="original",
        theory_spec={
            "generator": "repeated-notes@1",
            "subdiv": 3,
            "notes_per_pitch": 3,
            "scale_type": "aeolian",
            "harmony_degrees": ["im7"],
            "preferred_fret": 5,
            "min_s": 120,
        },
    ),
    ExerciseTemplateSpec(
        template_id="perm-1234",
        version=1,
        label="Cromático 1-2-3-4",
        phase_default="warmup",
        technique="chromatic",
        level="beginner",
        instrument="guitar_6",
        primary_hand="left",
        high_load=False,
        license="public_domain",
        theory_spec={
            "generator": "perm-1234@1",
            "subdiv": 4,
            "perm": [1, 2, 3, 4],
            "start_fret": 5,
            "harmony_degrees": ["im7"],
            "min_s": 120,
        },
    ),
    ExerciseTemplateSpec(
        template_id="scale-3nps",
        version=1,
        label="Escala 3 notas por cuerda",
        phase_default="core",
        technique="scales_3nps",
        level="intermediate",
        instrument="guitar_6",
        primary_hand="both",
        high_load=True,
        license="public_domain",
        theory_spec={
            "generator": "scale-3nps@1",
            "subdiv": 4,
            "scale_type": "aeolian",
            "harmony_degrees": ["im7"],
            "preferred_fret": 5,
            "min_s": 150,
        },
    ),
    ExerciseTemplateSpec(
        template_id="interval-seq",
        version=1,
        label="Secuencias interválicas en sextas",
        phase_default="core",
        technique="intervals",
        level="intermediate",
        instrument="guitar_6",
        primary_hand="both",
        high_load=False,
        license="original",
        theory_spec={
            "generator": "interval-seq@1",
            "subdiv": 4,
            "scale_type": "mixolydian",
            "interval_size": 6,
            "harmony_degrees": ["I7"],
            "preferred_fret": 5,
            "min_s": 150,
        },
    ),
    ExerciseTemplateSpec(
        template_id="string-skip",
        version=1,
        label="Salto de cuerdas pentatónico",
        phase_default="core",
        technique="string_skipping",
        level="intermediate",
        instrument="guitar_6",
        primary_hand="right",
        high_load=True,
        license="original",
        theory_spec={
            "generator": "string-skip@1",
            "subdiv": 4,
            "scale_type": "pentatonic_minor",
            "harmony_degrees": ["im7"],
            "preferred_fret": 5,
            "min_s": 150,
        },
    ),
    ExerciseTemplateSpec(
        template_id="sweep-triad",
        version=1,
        label="Sweep de tríadas 3 cuerdas",
        phase_default="core",
        technique="sweep",
        level="advanced",
        instrument="guitar_6",
        primary_hand="right",
        high_load=True,
        license="original",
        theory_spec={
            "generator": "sweep-triad@1",
            "subdiv": 3,
            "triad_quality": "m",
            "harmony_degrees": ["i"],
            "preferred_fret": 5,
            "min_s": 150,
        },
    ),
    ExerciseTemplateSpec(
        template_id="legato-cell",
        version=1,
        label="Ligados en celdas de tresillos",
        phase_default="core",
        technique="legato",
        level="intermediate",
        instrument="guitar_6",
        primary_hand="left",
        high_load=True,
        license="original",
        theory_spec={
            "generator": "legato-cell@1",
            "subdiv": 3,
            "scale_type": "aeolian",
            "harmony_degrees": ["im7"],
            "preferred_fret": 5,
            "min_s": 150,
        },
    ),
    ExerciseTemplateSpec(
        template_id="arp-chords",
        version=1,
        label="Arpegio de acordes add9",
        phase_default="cooldown",
        technique="chord_arpeggio",
        level="beginner",
        instrument="guitar_6",
        primary_hand="both",
        high_load=False,
        license="original",
        theory_spec={
            "generator": "arp-chords@1",
            "subdiv": 2,
            "progression": ["iadd9"],
            "scale_type": "aeolian",
            "allow_open": True,
            "preferred_fret": 1,
            "min_s": 60,
        },
    ),
    ExerciseTemplateSpec(
        template_id="bass-simandl",
        version=1,
        label="Bajo escala Simandl 1-2-4",
        phase_default="core",
        technique="bass_fundamentals",
        level="beginner",
        instrument="bass_4",
        primary_hand="both",
        high_load=False,
        license="public_domain",
        theory_spec={
            "generator": "bass-simandl@1",
            "mode": "simandl_scale",
            "subdiv": 2,
            "scale_type": "aeolian",
            "harmony_degrees": ["im7"],
            "preferred_fret": 1,
            "allow_open": True,
            "min_s": 120,
        },
    ),
    # --- Additional Rich Curated Variants (unique template_id, version=1) ---
    ExerciseTemplateSpec(
        template_id="repeated-notes-sixteenths",
        version=1,
        label="Púa alternada en semicorcheas",
        phase_default="warmup",
        technique="alt_picking",
        level="beginner",
        instrument="guitar_6",
        primary_hand="right",
        high_load=False,
        license="original",
        theory_spec={
            "generator": "repeated-notes@1",
            "subdiv": 4,
            "notes_per_pitch": 4,
            "scale_type": "aeolian",
            "harmony_degrees": ["im7"],
            "preferred_fret": 5,
            "min_s": 120,
        },
    ),
    ExerciseTemplateSpec(
        template_id="subdiv-switch-ladder",
        version=1,
        label="Cambio de subdivisión controlada",
        phase_default="warmup",
        technique="subdiv_switch",
        level="intermediate",
        instrument="guitar_6",
        primary_hand="right",
        high_load=False,
        license="original",
        theory_spec={
            "generator": "repeated-notes@1",
            "subdiv": 4,
            "notes_per_pitch": 2,
            "scale_type": "dorian",
            "harmony_degrees": ["im7"],
            "preferred_fret": 5,
            "min_s": 120,
        },
    ),
    ExerciseTemplateSpec(
        template_id="perm-1324-core",
        version=1,
        label="Permutaciones cromáticas 1-3-2-4",
        phase_default="core",
        technique="chromatic",
        level="intermediate",
        instrument="guitar_6",
        primary_hand="left",
        high_load=False,
        license="public_domain",
        theory_spec={
            "generator": "perm-1234@1",
            "subdiv": 4,
            "perm": [1, 3, 2, 4],
            "start_fret": 5,
            "harmony_degrees": ["im7"],
            "min_s": 150,
        },
    ),
    ExerciseTemplateSpec(
        template_id="scale-3nps-dorian",
        version=1,
        label="Escala Dórica 3NPS",
        phase_default="core",
        technique="scales_3nps",
        level="intermediate",
        instrument="guitar_6",
        primary_hand="both",
        high_load=True,
        license="public_domain",
        theory_spec={
            "generator": "scale-3nps@1",
            "subdiv": 4,
            "scale_type": "dorian",
            "harmony_degrees": ["im7"],
            "preferred_fret": 5,
            "min_s": 150,
        },
    ),
    ExerciseTemplateSpec(
        template_id="scale-3nps-harmonic-minor",
        version=1,
        label="Escala menor armónica 3NPS",
        phase_default="core",
        technique="scales_3nps",
        level="advanced",
        instrument="guitar_6",
        primary_hand="both",
        high_load=True,
        license="public_domain",
        theory_spec={
            "generator": "scale-3nps@1",
            "subdiv": 4,
            "scale_type": "harmonic_minor",
            "harmony_degrees": ["i"],
            "preferred_fret": 5,
            "min_s": 150,
        },
    ),
    ExerciseTemplateSpec(
        template_id="interval-seq-fourths",
        version=1,
        label="Secuencias en cuartas diatónicas",
        phase_default="core",
        technique="intervals",
        level="beginner",
        instrument="guitar_6",
        primary_hand="both",
        high_load=False,
        license="original",
        theory_spec={
            "generator": "interval-seq@1",
            "subdiv": 4,
            "scale_type": "aeolian",
            "interval_size": 4,
            "harmony_degrees": ["im7"],
            "preferred_fret": 5,
            "min_s": 150,
        },
    ),
    ExerciseTemplateSpec(
        template_id="string-skip-harmonic",
        version=1,
        label="Salto de cuerdas menor armónica",
        phase_default="core",
        technique="string_skipping",
        level="advanced",
        instrument="guitar_6",
        primary_hand="right",
        high_load=True,
        license="original",
        theory_spec={
            "generator": "string-skip@1",
            "subdiv": 4,
            "scale_type": "harmonic_minor",
            "harmony_degrees": ["i"],
            "preferred_fret": 5,
            "min_s": 150,
        },
    ),
    ExerciseTemplateSpec(
        template_id="sweep-triad-major",
        version=1,
        label="Sweep de tríadas mayores",
        phase_default="core",
        technique="sweep",
        level="advanced",
        instrument="guitar_6",
        primary_hand="right",
        high_load=True,
        license="original",
        theory_spec={
            "generator": "sweep-triad@1",
            "subdiv": 3,
            "triad_quality": "maj",
            "harmony_degrees": ["I"],
            "preferred_fret": 5,
            "min_s": 150,
        },
    ),
    ExerciseTemplateSpec(
        template_id="legato-cell-sixteenths",
        version=1,
        label="Ligados en semicorcheas 1-2-4-2",
        phase_default="core",
        technique="legato",
        level="intermediate",
        instrument="guitar_6",
        primary_hand="left",
        high_load=True,
        license="original",
        theory_spec={
            "generator": "legato-cell@1",
            "subdiv": 4,
            "scale_type": "dorian",
            "harmony_degrees": ["im7"],
            "preferred_fret": 5,
            "min_s": 150,
        },
    ),
    ExerciseTemplateSpec(
        template_id="arp-chords-cadence",
        version=1,
        label="Arpegios cadencia menor relajada",
        phase_default="cooldown",
        technique="chord_arpeggio",
        level="beginner",
        instrument="guitar_6",
        primary_hand="both",
        high_load=False,
        license="original",
        theory_spec={
            "generator": "arp-chords@1",
            "subdiv": 2,
            "progression": ["im7", "bVII"],
            "scale_type": "aeolian",
            "allow_open": True,
            "preferred_fret": 1,
            "min_s": 60,
        },
    ),
    # --- Bass 4-string Templates (864mm scale, Simandl-compliant) ---
    ExerciseTemplateSpec(
        template_id="bass-warmup-im",
        version=1,
        label="Bajo alternancia dedos i-m",
        phase_default="warmup",
        technique="bass_fundamentals",
        level="beginner",
        instrument="bass_4",
        primary_hand="right",
        high_load=False,
        license="original",
        theory_spec={
            "generator": "bass-simandl@1",
            "mode": "im_warmup",
            "subdiv": 2,
            "scale_type": "aeolian",
            "harmony_degrees": ["im7"],
            "preferred_fret": 1,
            "allow_open": True,
            "min_s": 120,
        },
    ),
    ExerciseTemplateSpec(
        template_id="bass-chromatic-124",
        version=1,
        label="Bajo cromático Simandl 1-2-4",
        phase_default="core",
        technique="chromatic",
        level="beginner",
        instrument="bass_4",
        primary_hand="left",
        high_load=False,
        license="public_domain",
        theory_spec={
            "generator": "bass-simandl@1",
            "mode": "chromatic_124",
            "subdiv": 4,
            "start_fret": 1,
            "harmony_degrees": ["im7"],
            "min_s": 120,
        },
    ),
    ExerciseTemplateSpec(
        template_id="bass-octaves",
        version=1,
        label="Bajo octavas y control de pulso",
        phase_default="core",
        technique="bass_fundamentals",
        level="intermediate",
        instrument="bass_4",
        primary_hand="both",
        high_load=True,
        license="original",
        theory_spec={
            "generator": "bass-simandl@1",
            "mode": "octaves",
            "subdiv": 2,
            "scale_type": "aeolian",
            "harmony_degrees": ["im7"],
            "preferred_fret": 3,
            "allow_open": True,
            "min_s": 120,
        },
    ),
    ExerciseTemplateSpec(
        template_id="bass-intervals",
        version=1,
        label="Bajo intervalos y arpegios base",
        phase_default="core",
        technique="intervals",
        level="beginner",
        instrument="bass_4",
        primary_hand="both",
        high_load=False,
        license="original",
        theory_spec={
            "generator": "bass-simandl@1",
            "mode": "simandl_scale",
            "subdiv": 2,
            "scale_type": "dorian",
            "harmony_degrees": ["im7"],
            "preferred_fret": 1,
            "allow_open": True,
            "min_s": 120,
        },
    ),
    ExerciseTemplateSpec(
        template_id="bass-walking-cooldown",
        version=1,
        label="Bajo walking lento de descarga",
        phase_default="cooldown",
        technique="bass_fundamentals",
        level="beginner",
        instrument="bass_4",
        primary_hand="both",
        high_load=False,
        license="original",
        theory_spec={
            "generator": "bass-simandl@1",
            "mode": "walking_cooldown",
            "subdiv": 2,
            "scale_type": "aeolian",
            "harmony_degrees": ["im7"],
            "preferred_fret": 1,
            "allow_open": True,
            "min_s": 60,
        },
    ),
)

_TEMPLATES_BY_REF: dict[str, ExerciseTemplateSpec] = {
    t.template_ref: t for t in _CATALOG_TEMPLATES
}


def list_catalog_templates() -> list[ExerciseTemplateSpec]:
    """Return all canonical IP-clean exercise templates."""
    return [t.model_copy(deep=True) for t in _CATALOG_TEMPLATES]


def get_template_by_ref(template_ref: str) -> ExerciseTemplateSpec | None:
    tpl = _TEMPLATES_BY_REF.get(template_ref)
    return tpl.model_copy(deep=True) if tpl else None


def _round_from_tpl(
    slot: int,
    phase: str,
    template_ref: str,
    duration_s: int,
    tempo_profile: str,
    key: str,
    priority: int = 1,
    high_intensity: bool | None = None,
    label_override: str | None = None,
    params_override: dict[str, Any] | None = None,
    min_s_override: int | None = None,
) -> RoundSpec:
    tpl = _TEMPLATES_BY_REF[template_ref]
    params = dict(tpl.theory_spec)
    if params_override:
        params.update(params_override)
    subdiv = int(params.get("subdiv", 4))
    if subdiv not in (2, 3, 4, 6):
        subdiv = 4
    hi = tpl.high_load if high_intensity is None else high_intensity
    if phase in ("warmup", "cooldown") or tempo_profile in ("steady", "conservative"):
        hi = False
    return RoundSpec(
        round_id=f"r{slot:02d}",
        slot=slot,
        phase=phase,
        label=label_override or tpl.label,
        technique=tpl.technique,
        template_ref=tpl.template_ref,
        duration_s=duration_s,
        min_s=min_s_override if min_s_override is not None else int(params.get("min_s", 60)),
        priority=priority,
        tempo_profile=tempo_profile,  # type: ignore[arg-type]
        key=key,
        subdiv=subdiv,  # type: ignore[arg-type]
        meter_count=int(params.get("meter_count", 4)),  # type: ignore[arg-type]
        meter_unit=int(params.get("meter_unit", 4)),  # type: ignore[arg-type]
        locked=False,
        high_intensity=hi,
        primary_hand=tpl.primary_hand,
        license=tpl.license,
        params=params,
    )


def build_preset_routine_spec(
    slug: str,
    profile: TechnicalProfileSpec,
    key: str = "A",
) -> RoutineSpec:
    """Build one of the 8 canonical preset RoutineSpecs adapted to the user's profile & tuning."""
    guitar_inst = (
        profile.instrument_spec()
        if profile.instrument == "guitar_6"
        else InstrumentSpec.from_tuning("guitar_6", "E_standard")
    )
    bass_inst = InstrumentSpec.from_tuning("bass_4", "bass_4_standard")

    if slug == "tecnica-total-60":
        return RoutineSpec(
            slug="tecnica-total-60",
            title="Técnica Total 60",
            routine_kind="total",
            focus_techniques=["scales_3nps", "legato", "string_skipping", "chromatic", "sweep", "intervals"],
            instrument=guitar_inst,
            target_s=3600,
            key=key,
            level="intermediate",
            tempo_profile="standard",
            rounds=[
                _round_from_tpl(1, "warmup", "repeated-notes@1", 264, "steady", key, priority=1),
                _round_from_tpl(2, "warmup", "repeated-notes-sixteenths@1", 264, "steady", key, priority=2),
                _round_from_tpl(3, "warmup", "subdiv-switch-ladder@1", 264, "steady", key, priority=3),
                _round_from_tpl(4, "core", "scale-3nps@1", 480, "standard", key, priority=1, high_intensity=True),
                _round_from_tpl(5, "core", "perm-1324-core@1", 360, "conservative", key, priority=4, high_intensity=False),
                _round_from_tpl(6, "core", "string-skip@1", 396, "standard", key, priority=3, high_intensity=True),
                _round_from_tpl(7, "core", "interval-seq@1", 612, "conservative", key, priority=6, high_intensity=False),
                _round_from_tpl(8, "core", "legato-cell@1", 300, "standard", key, priority=2, high_intensity=True),
                _round_from_tpl(9, "core", "sweep-triad@1", 300, "standard", key, priority=5, high_intensity=True),
                _round_from_tpl(10, "cooldown", "arp-chords@1", 360, "steady", key, priority=1),
            ],
        )

    if slug == "express-15":
        return RoutineSpec(
            slug="express-15",
            title="Express 15",
            routine_kind="focus",
            focus_techniques=["scales_3nps"],
            instrument=guitar_inst,
            target_s=900,
            key=key,
            level="beginner",
            tempo_profile="standard",
            rounds=[
                _round_from_tpl(1, "warmup", "perm-1234@1", 198, "steady", key, priority=1),
                _round_from_tpl(2, "core", "scale-3nps@1", 312, "standard", key, priority=1, high_intensity=True, min_s_override=120),
                _round_from_tpl(3, "core", "interval-seq-fourths@1", 150, "conservative", key, priority=2, high_intensity=False, min_s_override=90),
                _round_from_tpl(4, "core", "legato-cell@1", 150, "conservative", key, priority=3, high_intensity=False, min_s_override=90),
                _round_from_tpl(5, "cooldown", "arp-chords@1", 90, "steady", key, priority=1),
            ],
        )

    if slug == "express-20-pua":
        return RoutineSpec(
            slug="express-20-pua",
            title="Express 20 Púa",
            routine_kind="focus",
            focus_techniques=["scales_3nps", "string_skipping"],
            instrument=guitar_inst,
            target_s=1200,
            key=key,
            level="beginner",
            tempo_profile="standard",
            rounds=[
                _round_from_tpl(1, "warmup", "repeated-notes@1", 132, "steady", key, priority=1),
                _round_from_tpl(2, "warmup", "repeated-notes-sixteenths@1", 132, "steady", key, priority=2),
                _round_from_tpl(3, "core", "scale-3nps@1", 264, "standard", key, priority=1, high_intensity=True, min_s_override=120),
                _round_from_tpl(4, "core", "perm-1324-core@1", 168, "conservative", key, priority=3, high_intensity=False, min_s_override=120),
                _round_from_tpl(5, "core", "string-skip@1", 216, "standard", key, priority=2, high_intensity=True, min_s_override=120),
                _round_from_tpl(6, "core", "interval-seq-fourths@1", 168, "conservative", key, priority=4, high_intensity=False, min_s_override=120),
                _round_from_tpl(7, "cooldown", "arp-chords@1", 120, "steady", key, priority=1),
            ],
        )

    if slug == "legato-lab-30":
        return RoutineSpec(
            slug="legato-lab-30",
            title="Legato Lab 30",
            routine_kind="focus",
            focus_techniques=["legato"],
            instrument=guitar_inst,
            target_s=1800,
            key=key,
            level="intermediate",
            tempo_profile="standard",
            rounds=[
                _round_from_tpl(1, "warmup", "perm-1234@1", 198, "steady", key, priority=1),
                _round_from_tpl(2, "warmup", "repeated-notes@1", 198, "steady", key, priority=2),
                _round_from_tpl(3, "core", "legato-cell@1", 396, "standard", key, priority=1, high_intensity=True),
                _round_from_tpl(4, "core", "perm-1324-core@1", 240, "conservative", key, priority=3, high_intensity=False),
                _round_from_tpl(5, "core", "legato-cell-sixteenths@1", 384, "standard", key, priority=2, high_intensity=True),
                _round_from_tpl(6, "core", "scale-3nps-dorian@1", 204, "conservative", key, priority=4, high_intensity=False),
                _round_from_tpl(7, "cooldown", "arp-chords@1", 180, "steady", key, priority=1),
            ],
        )

    if slug == "sweep-ladder-30":
        return RoutineSpec(
            slug="sweep-ladder-30",
            title="Sweep Ladder 30",
            routine_kind="focus",
            focus_techniques=["sweep"],
            instrument=guitar_inst,
            target_s=1800,
            key=key,
            level="advanced",
            tempo_profile="standard",
            rounds=[
                _round_from_tpl(1, "warmup", "repeated-notes@1", 198, "steady", key, priority=1),
                _round_from_tpl(2, "warmup", "perm-1234@1", 198, "steady", key, priority=2),
                _round_from_tpl(3, "core", "sweep-triad@1", 396, "standard", key, priority=1, high_intensity=True),
                _round_from_tpl(4, "core", "interval-seq@1", 240, "conservative", key, priority=3, high_intensity=False),
                _round_from_tpl(5, "core", "sweep-triad-major@1", 384, "standard", key, priority=2, high_intensity=True),
                _round_from_tpl(6, "core", "perm-1324-core@1", 204, "conservative", key, priority=4, high_intensity=False),
                _round_from_tpl(7, "cooldown", "arp-chords@1", 180, "steady", key, priority=1),
            ],
        )

    if slug == "saltos-30":
        return RoutineSpec(
            slug="saltos-30",
            title="Saltos 30",
            routine_kind="focus",
            focus_techniques=["string_skipping"],
            instrument=guitar_inst,
            target_s=1800,
            key=key,
            level="intermediate",
            tempo_profile="standard",
            rounds=[
                _round_from_tpl(1, "warmup", "repeated-notes@1", 198, "steady", key, priority=1),
                _round_from_tpl(2, "warmup", "perm-1234@1", 198, "steady", key, priority=2),
                _round_from_tpl(3, "core", "string-skip@1", 396, "standard", key, priority=1, high_intensity=True),
                _round_from_tpl(4, "core", "interval-seq@1", 240, "conservative", key, priority=3, high_intensity=False),
                _round_from_tpl(5, "core", "string-skip-harmonic@1", 384, "standard", key, priority=2, high_intensity=True),
                _round_from_tpl(6, "core", "perm-1324-core@1", 204, "conservative", key, priority=4, high_intensity=False),
                _round_from_tpl(7, "cooldown", "arp-chords@1", 180, "steady", key, priority=1),
            ],
        )

    if slug == "bajo-fundamentos-30":
        return RoutineSpec(
            slug="bajo-fundamentos-30",
            title="Bajo Fundamentos 30",
            routine_kind="focus",
            focus_techniques=["bass_fundamentals"],
            instrument=bass_inst,
            target_s=1800,
            key=key,
            level="beginner",
            tempo_profile="standard",
            rounds=[
                _round_from_tpl(1, "warmup", "bass-warmup-im@1", 396, "steady", key, priority=1),
                _round_from_tpl(2, "core", "bass-simandl@1", 360, "conservative", key, priority=1, high_intensity=False),
                _round_from_tpl(3, "core", "bass-chromatic-124@1", 264, "conservative", key, priority=3, high_intensity=False),
                _round_from_tpl(4, "core", "bass-octaves@1", 360, "standard", key, priority=2, high_intensity=True),
                _round_from_tpl(5, "core", "bass-intervals@1", 240, "conservative", key, priority=4, high_intensity=False),
                _round_from_tpl(6, "cooldown", "bass-walking-cooldown@1", 180, "steady", key, priority=1),
            ],
        )

    if slug == "descarga-30":
        return RoutineSpec(
            slug="descarga-30",
            title="Descarga 30",
            routine_kind="deload",
            focus_techniques=["scales_3nps", "intervals", "chromatic"],
            instrument=guitar_inst,
            target_s=1800,
            key=key,
            level="beginner",
            tempo_profile="conservative",
            rounds=[
                _round_from_tpl(1, "warmup", "repeated-notes@1", 198, "steady", key, priority=1),
                _round_from_tpl(2, "warmup", "perm-1234@1", 198, "steady", key, priority=2),
                _round_from_tpl(3, "core", "scale-3nps@1", 408, "conservative", key, priority=1, high_intensity=False),
                _round_from_tpl(4, "core", "interval-seq-fourths@1", 408, "conservative", key, priority=2, high_intensity=False),
                _round_from_tpl(5, "core", "perm-1324-core@1", 408, "conservative", key, priority=3, high_intensity=False),
                _round_from_tpl(6, "cooldown", "arp-chords-cadence@1", 180, "steady", key, priority=1),
            ],
        )

    raise ValueError(f"Unknown preset routine slug: {slug!r}")


PRESET_SLUGS: tuple[str, ...] = (
    "tecnica-total-60",
    "express-15",
    "express-20-pua",
    "legato-lab-30",
    "sweep-ladder-30",
    "saltos-30",
    "bajo-fundamentos-30",
    "descarga-30",
)

PRESET_METADATA: dict[str, dict[str, Any]] = {
    "tecnica-total-60": {
        "description": "Rutina integral de 60 minutos cubriendo las 6 familias técnicas con curva fisiológica 22/68/10.",
    },
    "express-15": {
        "description": "Sesión compacta de 15 minutos con entrada en calor, núcleo técnico y vuelta a la calma.",
    },
    "express-20-pua": {
        "description": "Foco en precisión de mano derecha, escalas 3NPS y salto de cuerdas en 20 minutos.",
    },
    "legato-lab-30": {
        "description": "Laboratorio de ligados (hammer-ons y pull-offs) en tresillos y semicorcheas con recuperación activa.",
    },
    "sweep-ladder-30": {
        "description": "Escalera progresiva de sweep picking sobre tríadas de 3 cuerdas con control interválico.",
    },
    "saltos-30": {
        "description": "Entrenamiento de saltos de cuerda pentatónicos y menor armónica en 30 minutos.",
    },
    "bajo-fundamentos-30": {
        "description": "Fundamentos para bajo de 4 cuerdas (864 mm) con digitación ergonómica Simandl 1-2-4, octavas y walking.",
    },
    "descarga-30": {
        "description": "Semana de descarga (deload) con perfil conservador 60/70/80, cero overspeed y baja fatiga.",
    },
}


def list_preset_routines(profile: TechnicalProfileSpec) -> list[dict[str, Any]]:
    """Return metadata and DSL summaries for all 8 canonical IP-clean preset routines."""
    presets: list[dict[str, Any]] = []
    for slug in PRESET_SLUGS:
        spec = build_preset_routine_spec(slug, profile)
        presets.append(
            {
                "slug": slug,
                "title": spec.title,
                "description": PRESET_METADATA[slug]["description"],
                "target_s": spec.target_s,
                "target_minutes": spec.target_s // 60,
                "level": spec.level,
                "instrument": spec.instrument.type,
                "tuning": spec.instrument.tuning_name,
                "key": spec.key,
                "tempo_profile": spec.tempo_profile,
                "routine_kind": spec.routine_kind,
                "round_count": len(spec.rounds),
                "dsl": spec.model_dump(),
            }
        )
    return presets
