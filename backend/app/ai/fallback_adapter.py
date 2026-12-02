"""Deterministic L2 Fallback Adapter (always available, $0, zero egress, music_engine backed)."""

from __future__ import annotations

from typing import Any

from app.engine_bridge import (
    EngineResolvedRoutine,
    build_template_routine,
    parse_theory_question_deterministic,
)


class DeterministicFallbackAdapter:
    """Guaranteed L2 template fallback when AI is disabled, offline, rate-limited, or invalid."""

    MODEL_KEY = "deterministic:l2-template"

    def build_f1_routine(
        self,
        *,
        sanitized_hints: dict[str, Any],
        profile: dict[str, Any],
        catalog_exercises: list[dict[str, Any]],
        instrument: str,
        tuning: str,
        slug: str | None = None,
    ) -> tuple[EngineResolvedRoutine, str]:
        minutes = sanitized_hints.get("extracted_minutes") or profile.get("minutes_per_day") or 30
        pain_restricted = bool(profile.get("pain_restricted") or sanitized_hints.get("pain_detected"))
        constraints = {
            "total_minutes": max(10, min(120, int(minutes))),
            "instrument": instrument,
            "tuning": sanitized_hints.get("extracted_tuning") or tuning,
            "key": sanitized_hints.get("extracted_key") or "A",
            "pain_restricted": pain_restricted,
            "tempo_profile": "conservative" if pain_restricted else "standard",
        }
        resolved = build_template_routine(
            constraints=constraints,
            profile=profile,
            catalog_exercises=catalog_exercises,
            slug=slug,
        )
        rationale = (
            "Rutina armada con plantilla determinística L2 calibrada a tu perfil técnico"
            + (" (modo cuidado por molestia)." if pain_restricted else ".")
        )
        return resolved, rationale

    def build_f2_edit_ops(
        self,
        *,
        sanitized_hints: dict[str, Any],
        base_dsl: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], str]:
        ops: list[dict[str, Any]] = []
        if sanitized_hints.get("extracted_minutes"):
            mins = max(10, min(120, int(sanitized_hints["extracted_minutes"])))
            # Round to nearest 5 minutes for plan.v1 compatibility
            mins = max(10, min(120, round(mins / 5) * 5))
            ops.append(
                {
                    "op": "set_total",
                    "slot": None,
                    "target_slot": None,
                    "phase": None,
                    "candidate": None,
                    "weight": None,
                    "tempo_profile": None,
                    "total_minutes": mins,
                    "key": None,
                }
            )
        if sanitized_hints.get("extracted_key"):
            ops.append(
                {
                    "op": "set_key",
                    "slot": None,
                    "target_slot": None,
                    "phase": None,
                    "candidate": None,
                    "weight": None,
                    "tempo_profile": None,
                    "total_minutes": None,
                    "key": sanitized_hints["extracted_key"],
                }
            )
        if sanitized_hints.get("pain_detected") or not ops:
            ops.append(
                {
                    "op": "set_tempo_profile",
                    "slot": None,
                    "target_slot": None,
                    "phase": "core",
                    "candidate": None,
                    "weight": None,
                    "tempo_profile": "conservative",
                    "total_minutes": None,
                    "key": None,
                }
            )
        rationale = "Propuesta generada en modo determinístico L2 lista para tu revisión."
        return ops, rationale

    def build_f3_coaching(
        self,
        *,
        rounds_completed: int,
        avg_accuracy_pct: int,
        next_bpm: int,
        pain_semaphore: str,
        medical_advisory: bool,
    ) -> str:
        if medical_advisory or pain_semaphore == "red":
            return (
                f"Completaste {rounds_completed} rondas. Congelamos la progresión en {next_bpm} BPM "
                "por tu alerta de molestia; priorizá descanso y considerá consultar con un profesional de salud."
            )
        if pain_semaphore == "amber":
            return (
                f"Completaste {rounds_completed} rondas ({avg_accuracy_pct}% precisión). "
                f"Mantenemos {next_bpm} BPM y quitamos bloques de alta carga para cuidar tu técnica sin fatiga."
            )
        return (
            f"Buen trabajo: {rounds_completed} rondas completadas con {avg_accuracy_pct}% de precisión media. "
            f"Próximo objetivo calibrado en {next_bpm} BPM manteniendo relajación y ataque parejo."
        )

    def build_f7_consulta(self, question: str) -> dict[str, Any]:
        return parse_theory_question_deterministic(question)
