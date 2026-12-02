"""Deterministic BPM progression, 3+1 mesocycle logic, and Ley 25.326 pain guardrails."""

from __future__ import annotations

from typing import Any

from .fretboard import nps_from_bpm
from .models import ProgressionInput, ProgressionOutput, RATING_SCORE_MAP


def rating_to_score(rating: str) -> float:
    """Map 3-level self-assessment ('clean'/'almost'/'dirty') to deterministic accuracy score."""
    key = rating.strip().lower()
    if key not in RATING_SCORE_MAP:
        raise ValueError(f"Unsupported self_rating: {rating!r}")
    return RATING_SCORE_MAP[key]


def calibrate_ramp_clean_nps(cutoff_bpm: int, subdiv: int) -> dict[str, Any]:
    """Derive clean BPM and clean NPS from ramp test cutoff (+4 BPM / 8 bars)."""
    if subdiv not in (2, 3, 4, 6):
        raise ValueError(f"Unsupported subdiv: {subdiv}")
    clean_bpm = max(30, min(300, cutoff_bpm - 4))
    clean_nps = nps_from_bpm(clean_bpm, subdiv)
    return {
        "clean_bpm": clean_bpm,
        "clean_nps": clean_nps,
        "message": (
            f"Calibración registrada: {clean_bpm} BPM limpios "
            f"({clean_nps:.2f} notas/s en subdivisión {subdiv})."
        ),
    }


def get_mesocycle_plan(week: int) -> dict[str, Any]:
    """Return 3+1 mesocycle volume & tempo profile guidance (weeks 1-3 progressive, week 4 deload)."""
    w = ((max(1, week) - 1) % 4) + 1
    if w == 4:
        return {
            "week": 4,
            "phase": "deload",
            "volume_multiplier": 0.60,
            "tempo_profile": "conservative",
            "allow_overspeed": False,
            "description": "Semana 4 de descarga: volumen -40%, perfil conservador 60/70/80 y test al cierre.",
        }
    mult = round(1.0 + 0.10 * (w - 1), 2)
    return {
        "week": w,
        "phase": "build",
        "volume_multiplier": mult,
        "tempo_profile": "standard",
        "allow_overspeed": w == 3,
        "description": f"Semana {w} de carga progresiva (volumen ×{mult:.2f}).",
    }


def compute_progression(inp: ProgressionInput) -> ProgressionOutput:
    """Compute next BPM target and health guardrail flags per ENGINE_ABI.md §2.5.

    Strict precedence order:
    1. pain_score >= 7 -> PAIN_SEVERE_MEDICAL_ADVISORY (red, frozen, medical_advisory)
    2. pain_score >= 3 and pain_events_7d >= 2 -> PAIN_FREEZE_2_EVENTS_7D (red, frozen, medical_advisory)
    3. pain_score >= 3 -> PAIN_GUARDRAIL_STRIP_HIGH_INTENSITY (amber, pain_restricted)
    4. recent_scores[-1] < 0.60 -> DECREASE_5PCT_SINGLE_BELOW_60
    5. len(recent_scores) >= 2 and both < 0.80 -> DECREASE_5PCT_CONSECUTIVE_BELOW_80
    6. len(recent_scores) >= 2 and both >= 0.90 and slow_stage_score >= 0.95 -> +3% (min +2 BPM, <= +10%/wk)
    7. Otherwise -> HOLD_ACCURACY_BAND
    """
    scores = list(inp.recent_scores)
    if not scores and inp.recent_ratings:
        scores = [RATING_SCORE_MAP[r] for r in inp.recent_ratings]

    cur = inp.current_bpm
    subdiv = inp.subdiv

    # 1. Severe pain >= 7/10
    if inp.pain_score >= 7:
        return ProgressionOutput(
            next_bpm_target=cur,
            next_clean_nps=nps_from_bpm(cur, subdiv),
            rule="PAIN_SEVERE_MEDICAL_ADVISORY",
            explanation=(
                f"Dolor severo reportado ({inp.pain_score}/10). Progresión congelada en {cur} BPM "
                "y alta intensidad suspendida; consultá con un profesional de salud."
            ),
            pain_restricted=True,
            progression_frozen=True,
            semaphore="red",
            medical_advisory=True,
        )

    # 2. Recurrent pain (>=3/10 with >=2 events in 7 days)
    if inp.pain_score >= 3 and inp.pain_events_7d >= 2:
        return ProgressionOutput(
            next_bpm_target=cur,
            next_clean_nps=nps_from_bpm(cur, subdiv),
            rule="PAIN_FREEZE_2_EVENTS_7D",
            explanation=(
                f"Se registraron {inp.pain_events_7d} episodios de molestia en 7 días. "
                f"Progresión congelada en {cur} BPM; se recomienda consulta profesional."
            ),
            pain_restricted=True,
            progression_frozen=True,
            semaphore="red",
            medical_advisory=True,
        )

    # 3. Single moderate pain >= 3/10
    if inp.pain_score >= 3:
        return ProgressionOutput(
            next_bpm_target=cur,
            next_clean_nps=nps_from_bpm(cur, subdiv),
            rule="PAIN_GUARDRAIL_STRIP_HIGH_INTENSITY",
            explanation=(
                f"Molestia detectada ({inp.pain_score}/10). Se mantiene {cur} BPM y se "
                "eliminan bloques de alta intensidad hasta recuperar confort."
            ),
            pain_restricted=True,
            progression_frozen=False,
            semaphore="amber",
            medical_advisory=False,
        )

    # 4. Single session below 60%
    if scores and scores[-1] < 0.60:
        next_bpm = max(30, round(cur * 0.95))
        return ProgressionOutput(
            next_bpm_target=next_bpm,
            next_clean_nps=nps_from_bpm(next_bpm, subdiv),
            rule="DECREASE_5PCT_SINGLE_BELOW_60",
            explanation=(
                f"Precisión por debajo del 60% ({scores[-1]*100:.0f}%). "
                f"Ajuste de -5%: {cur} → {next_bpm} BPM para consolidar control."
            ),
            pain_restricted=False,
            progression_frozen=False,
            semaphore="green",
            medical_advisory=False,
        )

    # 5. Two consecutive sessions below 80%
    if len(scores) >= 2 and scores[-1] < 0.80 and scores[-2] < 0.80:
        next_bpm = max(30, round(cur * 0.95))
        return ProgressionOutput(
            next_bpm_target=next_bpm,
            next_clean_nps=nps_from_bpm(next_bpm, subdiv),
            rule="DECREASE_5PCT_CONSECUTIVE_BELOW_80",
            explanation=(
                f"Dos sesiones seguidas debajo del 80% ({scores[-2]*100:.0f}%, {scores[-1]*100:.0f}%). "
                f"Ajuste de -5%: {cur} → {next_bpm} BPM."
            ),
            pain_restricted=False,
            progression_frozen=False,
            semaphore="green",
            medical_advisory=False,
        )

    # 6. Two consecutive sessions >= 90% AND slow stage >= 95%
    if (
        len(scores) >= 2
        and scores[-1] >= 0.90
        and scores[-2] >= 0.90
        and inp.slow_stage_score >= 0.95
    ):
        pct_up = round(cur * 1.03)
        raw_up = max(pct_up, cur + 2)
        weekly_cap = round(inp.week_start_bpm * 1.10)
        if raw_up > weekly_cap:
            next_bpm = min(300, max(cur, weekly_cap))
            rule = "INCREASE_CAPPED_10PCT_WEEKLY"
            explanation = (
                f"Dos sesiones limpias (≥90%) con etapa lenta sólida. "
                f"Suba acotada al tope semanal de +10%: {cur} → {next_bpm} BPM."
            )
        elif (cur * 1.03) < (cur + 2):
            next_bpm = min(300, cur + 2)
            rule = "INCREASE_MIN_2BPM"
            explanation = (
                f"Dos sesiones limpias (≥90%) a tempo moderado. "
                f"Incremento mínimo de +2 BPM: {cur} → {next_bpm} BPM."
            )
        else:
            next_bpm = min(300, raw_up)
            rule = "INCREASE_3PCT"
            explanation = (
                f"Dos sesiones limpias (≥90%) y etapa lenta ≥95%. "
                f"Progresión +3%: {cur} → {next_bpm} BPM."
            )
        return ProgressionOutput(
            next_bpm_target=next_bpm,
            next_clean_nps=nps_from_bpm(next_bpm, subdiv),
            rule=rule,
            explanation=explanation,
            pain_restricted=False,
            progression_frozen=False,
            semaphore="green",
            medical_advisory=False,
        )

    # 7. Hold accuracy band (80%-90% or single session or deload)
    plateau_note = (
        " Meseta de 3+ semanas: considerá alternar variante o bloque breve de overspeed 105%."
        if inp.weeks_plateau >= 3
        else ""
    )
    return ProgressionOutput(
        next_bpm_target=cur,
        next_clean_nps=nps_from_bpm(cur, subdiv),
        rule="HOLD_ACCURACY_BAND",
        explanation=f"Se mantiene el objetivo en {cur} BPM hasta acumular dos sesiones ≥90%.{plateau_note}",
        pain_restricted=False,
        progression_frozen=False,
        semaphore="green",
        medical_advisory=False,
    )
