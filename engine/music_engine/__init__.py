"""Music Gym Deterministic Music Theory, Fretboard, Invariant & MEI 5.1 Engine (ADR-15)."""

from .catalog import (
    PRESET_SLUGS,
    build_preset_routine_spec,
    get_template_by_ref,
    list_catalog_templates,
    list_preset_routines,
)
from .fretboard import (
    bpm_from_nps,
    fret_position_mm,
    fret_span_mm,
    fretboard_candidates,
    note_duration_ms,
    nps_from_bpm,
    viterbi_finger,
)
from .generators import GENERATOR_REGISTRY, generate_exercise
from .invariants import repair_routine, validate_invariants
from .mei_emitter import compute_mei_content_hash, emit_mei_and_manifest, validate_mei_xml
from .models import (
    ENGINE_VERSION,
    ExerciseTemplateSpec,
    InstrumentSpec,
    InvariantViolation,
    ProgressionInput,
    ProgressionOutput,
    RATING_SCORE_MAP,
    ResolvedRoutine,
    RoundSpec,
    RoutineSpec,
    TEMPO_PROFILES,
    TUNING_PRESETS,
    TechnicalProfileSpec,
    TheoryAnswer,
)
from .progression import (
    calibrate_ramp_clean_nps,
    compute_progression,
    get_mesocycle_plan,
    rating_to_score,
)
from .rescaler import (
    apply_remix,
    build_template_routine,
    cursor_lookup,
    quantize_block_cycles,
    rescale_phase_durations,
    resolve_plan_v1,
)
from .security import sanitize_user_prompt, verify_numeric_grounding
from .theory_solver import (
    generate_f7_synthetic_dataset,
    parse_theory_question_deterministic,
    solve_theory_query,
)

__all__ = [
    "ENGINE_VERSION",
    # Models (Pydantic v2, extra="forbid")
    "InstrumentSpec",
    "TechnicalProfileSpec",
    "ExerciseTemplateSpec",
    "RoutineSpec",
    "RoundSpec",
    "ResolvedRoutine",
    "InvariantViolation",
    "ProgressionInput",
    "ProgressionOutput",
    "TheoryAnswer",
    # Core Functions
    "list_catalog_templates",
    "list_preset_routines",
    "build_template_routine",
    "resolve_plan_v1",
    "apply_remix",
    "validate_invariants",
    "validate_mei_xml",
    "compute_mei_content_hash",
    # Math & Fretboard Primitives
    "bpm_from_nps",
    "nps_from_bpm",
    "note_duration_ms",
    "fret_position_mm",
    "fret_span_mm",
    "viterbi_finger",
    "rescale_phase_durations",
    "quantize_block_cycles",
    # Progression & Health Guardrail
    "compute_progression",
    # F7 Theory Engine + Deterministic Fallback Parser
    "solve_theory_query",
    "parse_theory_question_deterministic",
    "generate_f7_synthetic_dataset",
    # Security / Pre-LLM Input Sanitizer (OWASP LLM01 / LLM02)
    "sanitize_user_prompt",
    "verify_numeric_grounding",
    # Additional helpers
    "cursor_lookup",
    "generate_exercise",
    "repair_routine",
    "emit_mei_and_manifest",
    "fretboard_candidates",
    "build_preset_routine_spec",
    "get_template_by_ref",
    "calibrate_ramp_clean_nps",
    "get_mesocycle_plan",
    "rating_to_score",
    "GENERATOR_REGISTRY",
    "PRESET_SLUGS",
    "RATING_SCORE_MAP",
    "TEMPO_PROFILES",
    "TUNING_PRESETS",
]
