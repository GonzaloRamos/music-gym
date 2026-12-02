"""Strict Pydantic v2 Request/Response Schemas (`extra="forbid"`, OWASP API3/LLM01)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

TechniqueLiteral = Literal[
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

InstrumentLiteral = Literal["guitar_6", "bass_4"]
TuningLiteral = Literal["E_standard", "Eb_standard", "D_standard", "drop_D", "bass_4_standard"]
LevelLiteral = Literal["beginner", "intermediate", "advanced"]
TempoProfileLiteral = Literal["steady", "conservative", "standard", "challenge"]
LocaleLiteral = Literal["es-AR", "pt-BR", "en"]
NoteNamingLiteral = Literal["cde", "doremi"]
KeyLiteral = Literal["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginRequest(StrictModel):
    identifier: str | None = Field(default=None, min_length=1, max_length=120)
    email: EmailStr | None = None
    password: str = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def _require_identifier_or_email(self) -> "LoginRequest":
        ident = (self.identifier or "").strip()
        if not ident and not self.email:
            raise ValueError("Ingresá tu usuario o correo electrónico.")
        return self


class RegisterRequest(StrictModel):
    display_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    instrument: InstrumentLiteral = "guitar_6"
    level: LevelLiteral = "intermediate"


class TechnicalProfileUpdateRequest(StrictModel):
    instrument: InstrumentLiteral | None = None
    tuning: TuningLiteral | None = None
    level: LevelLiteral | None = None
    minutes_per_day: int | None = Field(default=None, ge=10, le=120)
    weekly_goal_sessions: int | None = Field(default=None, ge=1, le=7)
    note_naming: NoteNamingLiteral | None = None
    pain_share_consent: bool | None = None


class CalibrationRequest(StrictModel):
    technique: TechniqueLiteral
    cutoff_bpm: int = Field(ge=34, le=300)
    subdiv: Literal[2, 3, 4, 6]


class CatalogSearchRequest(StrictModel):
    query: str = Field(min_length=1, max_length=200)
    instrument: InstrumentLiteral | None = None
    level: LevelLiteral | None = None
    limit: int = Field(default=20, ge=1, le=60)


class RoutineCreateRequest(StrictModel):
    title: str = Field(min_length=1, max_length=120)
    fork_from_routine_id: UUID | None = None
    target_minutes: int = Field(ge=10, le=120)
    key: KeyLiteral
    instrument: InstrumentLiteral
    tuning: TuningLiteral
    tempo_profile: TempoProfileLiteral = "standard"


class RemixRequest(StrictModel):
    operation: Literal[
        "rescale",
        "transpose",
        "swap_round",
        "tempo_profile",
        "tuning",
        "toggle_lock",
        "reorder",
        "fork",
        "add_round",
        "edit_round",
        "remove_round",
    ]
    commit: bool = True
    target_minutes: int | None = Field(default=None, ge=10, le=120)
    key: KeyLiteral | None = None
    slot: int | None = Field(default=None, ge=1, le=14)
    target_slot: int | None = Field(default=None, ge=1, le=14)
    exercise_id: UUID | None = None
    tempo_profile: TempoProfileLiteral | None = None
    tuning: TuningLiteral | None = None
    title: str | None = Field(default=None, max_length=120)
    phase: Literal["warmup", "core", "cooldown"] | None = None
    duration_s: int | None = Field(default=None, ge=60, le=900)
    label: str | None = Field(default=None, min_length=1, max_length=60)
    insert_after_slot: int | None = Field(default=None, ge=0, le=14)


class RoutineGenerateRequest(StrictModel):
    prompt: str = Field(min_length=3, max_length=600)
    instrument: InstrumentLiteral = "guitar_6"
    tuning: TuningLiteral = "E_standard"
    strategy: Literal["auto", "template"] = "auto"
    locale: LocaleLiteral = "es-AR"


class ProposeEditRequest(StrictModel):
    prompt: str = Field(min_length=3, max_length=600)
    locale: LocaleLiteral = "es-AR"


class CommitVersionRequest(StrictModel):
    job_id: UUID | None = None
    source: Literal["ai", "manual", "template", "import"]
    rationale: str | None = Field(default=None, max_length=280)
    accepted_ops: list[dict[str, Any]] = Field(min_length=1, max_length=20)


class SessionUpsertRequest(StrictModel):
    routine_version_id: UUID
    started_at: datetime


class RoundResultRequest(StrictModel):
    client_result_id: UUID
    routine_version_id: UUID
    technique: TechniqueLiteral
    self_rating: Literal["clean", "almost", "dirty"] | None = None
    accuracy_score: float | None = Field(default=None, ge=0.0, le=1.0)
    slow_stage_score: float | None = Field(default=None, ge=0.0, le=1.0)
    timing_dev_ms_p95: float | None = Field(default=None, ge=0.0)
    bpm_target: int = Field(ge=30, le=300)
    bpm_reached: int = Field(ge=30, le=300)


class SessionCompleteRequest(StrictModel):
    completed_at: datetime
    pain_semaphore: Literal["green", "amber", "red"] = "green"
    pain_score_consented: int | None = Field(default=None, ge=0, le=10)
    pain_body_area: str | None = Field(default=None, max_length=40)
    sync_pain_consent: bool = False


class TheoryQueryRequest(StrictModel):
    question: str = Field(min_length=3, max_length=300)
    note_naming: NoteNamingLiteral = "cde"
    structured_fallback: dict[str, Any] | None = None


class AssignmentCreateRequest(StrictModel):
    routine_version_id: UUID
    student_id: UUID
    due_date: date | None = None
    notes: str = Field(default="", max_length=280)


class AiConfigUpdateRequest(StrictModel):
    execution_mode: Literal["full_local", "hybrid_gemini"] | None = None
    active_ollama_model: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9._-]+(:[a-z0-9._-]+)?$",
        max_length=64,
    )
    gemini_primary_model: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9._-]+$",
        max_length=64,
    )
    gemini_fallback_model: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9._-]+$",
        max_length=64,
    )
    kill_switch_active: bool | None = None
    kill_switch_reason: str | None = Field(default=None, max_length=240)
    degradation_override: Literal["auto", "L0", "L1", "L2"] | None = None
    monthly_budget_usd: float | None = Field(default=None, ge=0.0, le=10000.0)
    daily_budget_usd: float | None = Field(default=None, ge=0.0, le=1000.0)


class OllamaPullRequest(StrictModel):
    model: str = Field(min_length=1, max_length=64)


class GeminiKeySetRequest(StrictModel):
    api_key: str = Field(min_length=10, max_length=256)

    @model_validator(mode="after")
    def _clean_and_validate_key(self) -> "GeminiKeySetRequest":
        cleaned = self.api_key.strip()
        if len(cleaned) < 10 or len(cleaned) > 256 or any(ch.isspace() for ch in cleaned):
            raise ValueError("La clave de API debe tener entre 10 y 256 caracteres sin espacios.")
        self.api_key = cleaned
        return self


class GeminiKeyTestRequest(StrictModel):
    api_key: str | None = Field(default=None, max_length=256)

    @model_validator(mode="after")
    def _clean_optional_key(self) -> "GeminiKeyTestRequest":
        if self.api_key is not None:
            cleaned = self.api_key.strip()
            if not cleaned:
                self.api_key = None
            elif len(cleaned) < 10 or any(ch.isspace() for ch in cleaned):
                raise ValueError("La clave de API debe tener al menos 10 caracteres sin espacios.")
            else:
                self.api_key = cleaned
        return self


class ModelEndpointCreateRequest(StrictModel):
    model_key: str = Field(pattern=r"^[a-z0-9._:/-]+$", max_length=80)
    provider: Literal["gemini", "ollama", "anthropic", "vllm", "deterministic"]
    base_model: str = Field(min_length=1, max_length=80)
    lora_adapter: str | None = Field(default=None, max_length=120)
    weights_uri: str | None = Field(default=None, max_length=240)
    weights_sha256: str | None = Field(default=None, max_length=128)
    license: str = Field(min_length=1, max_length=64)
    capabilities: dict[str, Any] | None = None
    pricing: dict[str, Any] | None = None


class ModelPromoteRequest(StrictModel):
    target_status: Literal["shadow", "canary", "active", "retired"]
    canary_pct: int = Field(default=100, ge=0, le=100)
    reason: str = Field(min_length=3, max_length=240)
