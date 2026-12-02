"""Pydantic v2 domain models and canonical constants for music_engine (ADR-15)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ENGINE_VERSION: str = "1.0.0"

InstrumentType = Literal["guitar_6", "bass_4"]
TuningName = Literal[
    "E_standard",
    "Eb_standard",
    "D_standard",
    "drop_D",
    "bass_4_standard",
]
LevelType = Literal["beginner", "intermediate", "advanced"]
PhaseType = Literal["warmup", "core", "cooldown"]
PrimaryHandType = Literal["left", "right", "both"]
TempoProfileName = Literal["steady", "conservative", "standard", "challenge"]
TechniqueType = Literal[
    "alt_picking",
    "subdiv_switch",
    "scales_3nps",
    "intervals",
    "chromatic",
    "string_skipping",
    "sweep",
    "legato",
    "chord_arpeggio",
    "bass_fundamentals",
]
LicenseType = Literal["original", "public_domain", "licensed"]
SemaphoreType = Literal["green", "amber", "red"]
SelfRatingType = Literal["clean", "almost", "dirty"]
ArticType = Literal["dnbow", "upbow", "hammer", "pull", "none"]

VALID_TECHNIQUES: tuple[str, ...] = (
    "alt_picking",
    "subdiv_switch",
    "scales_3nps",
    "intervals",
    "chromatic",
    "string_skipping",
    "sweep",
    "legato",
    "chord_arpeggio",
    "bass_fundamentals",
)

CORE_TECHNIQUE_FAMILIES: tuple[str, ...] = (
    "scales_3nps",
    "legato",
    "string_skipping",
    "chromatic",
    "sweep",
    "intervals",
)

VALID_LICENSES: frozenset[str] = frozenset({"original", "public_domain", "licensed"})

LEVEL_MAX_SPAN_MM: dict[str, int] = {
    "beginner": 100,
    "intermediate": 110,
    "advanced": 125,
}

DEFAULT_CLEAN_NPS_BY_TECHNIQUE: dict[str, float] = {
    "alt_picking": 5.5,
    "subdiv_switch": 5.0,
    "scales_3nps": 5.2,
    "intervals": 4.8,
    "chromatic": 5.5,
    "string_skipping": 4.5,
    "sweep": 4.5,
    "legato": 5.0,
    "chord_arpeggio": 3.5,
    "bass_fundamentals": 4.0,
}

TUNING_PRESETS: dict[str, dict[str, Any]] = {
    "E_standard": {
        "type": "guitar_6",
        "tuning_name": "E_standard",
        "open_midi": [40, 45, 50, 55, 59, 64],
        "scale_mm": 648,
        "frets": 22,
    },
    "Eb_standard": {
        "type": "guitar_6",
        "tuning_name": "Eb_standard",
        "open_midi": [39, 44, 49, 54, 58, 63],
        "scale_mm": 648,
        "frets": 22,
    },
    "D_standard": {
        "type": "guitar_6",
        "tuning_name": "D_standard",
        "open_midi": [38, 43, 48, 53, 57, 62],
        "scale_mm": 648,
        "frets": 22,
    },
    "drop_D": {
        "type": "guitar_6",
        "tuning_name": "drop_D",
        "open_midi": [38, 45, 50, 55, 59, 64],
        "scale_mm": 648,
        "frets": 22,
    },
    "bass_4_standard": {
        "type": "bass_4",
        "tuning_name": "bass_4_standard",
        "open_midi": [28, 33, 38, 43],
        "scale_mm": 864,
        "frets": 22,
    },
}

TEMPO_PROFILES: dict[str, dict[str, Any]] = {
    "steady": {
        "ratios": [0.60],
        "cooldown_ratios": [0.55],
        "split": [1.00],
        "labels": ["Continuo"],
    },
    "conservative": {
        "ratios": [0.60, 0.70, 0.80],
        "split": [0.40, 0.35, 0.25],
        "labels": ["Lento", "A tempo", "Rápido"],
    },
    "standard": {
        "ratios": [0.70, 0.84, 1.00],
        "split": [0.40, 0.35, 0.25],
        "labels": ["Lento", "A tempo", "Rápido"],
    },
    "challenge": {
        "ratios": [0.75, 0.90, 1.05],
        "split": [0.40, 0.35, 0.25],
        "labels": ["Lento", "A tempo", "Rápido"],
    },
}

RATING_SCORE_MAP: dict[str, float] = {
    "clean": 0.95,
    "almost": 0.85,
    "dirty": 0.60,
}

PHASE_LABELS_ES: dict[str, str] = {
    "warmup": "Entrada en calor",
    "core": "Núcleo técnico",
    "cooldown": "Vuelta a la calma",
}

PHASE_XML_IDS: dict[str, str] = {
    "warmup": "wu",
    "core": "core",
    "cooldown": "cd",
}


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InstrumentSpec(_StrictModel):
    """Physical instrument and tuning descriptor."""

    type: InstrumentType = "guitar_6"
    tuning_name: TuningName = "E_standard"
    open_midi: list[int] = Field(default_factory=lambda: [40, 45, 50, 55, 59, 64])
    scale_mm: int = 648
    frets: int = 22

    @model_validator(mode="before")
    @classmethod
    def _fill_tuning_defaults(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        inst_type = out.get("type")
        tuning_name = out.get("tuning_name")
        if tuning_name is None:
            tuning_name = "bass_4_standard" if inst_type == "bass_4" else "E_standard"
            out["tuning_name"] = tuning_name
        preset = TUNING_PRESETS.get(tuning_name)
        if preset:
            out.setdefault("type", preset["type"])
            out.setdefault("open_midi", list(preset["open_midi"]))
            out.setdefault("scale_mm", preset["scale_mm"])
            out.setdefault("frets", preset["frets"])
        return out

    def tuning_map(self) -> dict[int, int]:
        """Return MEI course (1 = highest string .. N = lowest string) -> open MIDI."""
        n = len(self.open_midi)
        return {n - idx: midi for idx, midi in enumerate(self.open_midi)}

    @classmethod
    def from_tuning(
        cls,
        instrument_type: str = "guitar_6",
        tuning_name: str | None = None,
    ) -> "InstrumentSpec":
        resolved_tuning = tuning_name or (
            "bass_4_standard" if instrument_type == "bass_4" else "E_standard"
        )
        preset = TUNING_PRESETS.get(resolved_tuning)
        if preset is None:
            raise ValueError(f"Unsupported tuning_name: {resolved_tuning}")
        return cls(
            type=instrument_type if instrument_type in ("guitar_6", "bass_4") else preset["type"],
            tuning_name=resolved_tuning,
            open_midi=list(preset["open_midi"]),
            scale_mm=preset["scale_mm"],
            frets=preset["frets"],
        )


class TechnicalProfileSpec(_StrictModel):
    """Musician technical profile governing NPS-derived BPM, span limits, and pain guardrails."""

    instrument: InstrumentType = "guitar_6"
    tuning: TuningName = "E_standard"
    scale_mm: int = 648
    frets: int = 22
    level: LevelType = "intermediate"
    max_span_mm: int = 110
    laterality: Literal["right", "left"] = "right"
    minutes_per_day: int = 30
    weekly_goal_sessions: int = 3
    clean_nps_by_technique: dict[str, float] = Field(
        default_factory=lambda: dict(DEFAULT_CLEAN_NPS_BY_TECHNIQUE)
    )
    pain_restricted: bool = False
    progression_frozen: bool = False
    pain_events_7d: int = 0
    pain_share_consent: bool = False

    @model_validator(mode="before")
    @classmethod
    def _fill_profile_defaults(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        inst = out.get("instrument", "guitar_6")
        if inst == "bass_4":
            out.setdefault("tuning", "bass_4_standard")
            out.setdefault("scale_mm", 864)
        else:
            out.setdefault("tuning", "E_standard")
            out.setdefault("scale_mm", 648)
        level = out.get("level", "intermediate")
        if "max_span_mm" not in out:
            out["max_span_mm"] = LEVEL_MAX_SPAN_MM.get(level, 110)
        if "clean_nps_by_technique" in out and isinstance(out["clean_nps_by_technique"], dict):
            merged = dict(DEFAULT_CLEAN_NPS_BY_TECHNIQUE)
            merged.update(out["clean_nps_by_technique"])
            out["clean_nps_by_technique"] = merged
        return out

    def instrument_spec(self) -> InstrumentSpec:
        preset = TUNING_PRESETS.get(self.tuning, TUNING_PRESETS["E_standard"])
        return InstrumentSpec(
            type=self.instrument,
            tuning_name=self.tuning,
            open_midi=list(preset["open_midi"]),
            scale_mm=self.scale_mm,
            frets=self.frets,
        )

    def clean_nps_for(self, technique: str) -> float:
        base = self.clean_nps_by_technique.get(
            technique,
            DEFAULT_CLEAN_NPS_BY_TECHNIQUE.get(technique, 4.5),
        )
        return float(base)


class ExerciseTemplateSpec(_StrictModel):
    """Canonical versioned exercise template in the catalog."""

    id: str | None = None
    template_id: str
    version: int = 1
    template_ref: str = ""
    label: str
    phase_default: PhaseType
    technique: TechniqueType
    level: LevelType = "intermediate"
    instrument: InstrumentType = "guitar_6"
    primary_hand: PrimaryHandType = "both"
    high_load: bool = False
    license: LicenseType = "original"
    theory_spec: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _populate_ref(self) -> "ExerciseTemplateSpec":
        if not self.template_ref:
            object.__setattr__(self, "template_ref", f"{self.template_id}@{self.version}")
        return self


class RoundSpec(_StrictModel):
    """One round within a routine DSL."""

    round_id: str
    slot: int
    phase: str  # Kept as str so validate_invariants can catch invalid phase ordering cleanly
    label: str
    technique: str
    template_ref: str
    exercise_id: str | None = None
    duration_s: int
    min_s: int = 60
    priority: int = 1
    tempo_profile: TempoProfileName = "standard"
    key: str = "A"
    subdiv: Literal[2, 3, 4, 6] = 4
    meter_count: Literal[2, 3, 4, 6] = 4
    meter_unit: Literal[2, 4, 8] = 4
    locked: bool = False
    high_intensity: bool = False
    primary_hand: PrimaryHandType = "both"
    license: str = "original"
    weight: int = 3
    clean_nps_override: float | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class RoutineSpec(_StrictModel):
    """Deterministic routine aggregate DSL."""

    slug: str | None = None
    title: str
    version: int = 1
    fork_of: str | None = None
    routine_kind: Literal["total", "focus", "deload"] = "focus"
    focus_techniques: list[str] = Field(default_factory=list)
    instrument: InstrumentSpec = Field(default_factory=InstrumentSpec)
    target_s: int = 1800
    key: str = "A"
    level: LevelType = "intermediate"
    tempo_profile: TempoProfileName = "standard"
    rounds: list[RoundSpec] = Field(default_factory=list)


class InvariantViolation(_StrictModel):
    """Structured violation for invariants I1..I15."""

    code: str
    path: str
    message: str


class ResolvedRoutine(_StrictModel):
    """Complete deterministic output of the engine: DSL + manifest.v1 + MEI 5.1 XML + hash."""

    dsl: dict[str, Any]
    manifest: dict[str, Any]
    mei_xml: str
    content_hash: str
    violations: list[InvariantViolation] = Field(default_factory=list)
    coverage_debt: list[str] = Field(default_factory=list)


class ProgressionInput(_StrictModel):
    """Input state for deterministic BPM progression and Ley 25.326 pain guardrails."""

    current_bpm: int
    week_start_bpm: int
    subdiv: int = 4
    recent_scores: list[float] = Field(default_factory=list)
    recent_ratings: list[SelfRatingType] | None = None
    slow_stage_score: float = 0.95
    pain_score: int = 0
    pain_events_7d: int = 0
    mesocycle_week: int = 1
    weeks_plateau: int = 0


class ProgressionOutput(_StrictModel):
    """Deterministic progression recommendation."""

    next_bpm_target: int
    next_clean_nps: float
    rule: str
    explanation: str
    pain_restricted: bool
    progression_frozen: bool
    semaphore: SemaphoreType
    medical_advisory: bool


class TheoryAnswer(_StrictModel):
    """Deterministic F7 music-theory query response."""

    consulta: dict[str, Any]
    answer: dict[str, Any]
    answer_text_cde: str
    answer_text_doremi: str
