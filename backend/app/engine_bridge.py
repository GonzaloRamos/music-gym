"""Bridge between FastAPI backend and the canonical `music_engine` package (ADR-15).

When `music_engine` (built under `engine/`) is installed, every call delegates directly to it.
When running isolated backend tests before `engine/` is installed, an ABI-compliant pure-Python
implementation matching `contracts/ENGINE_ABI.md` and `contracts/schemas/manifest.v1.json`
is used seamlessly.
"""

from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass, field
from typing import Any

from app.security.mei_guard import compute_canonical_mei_hash, validate_mei_safety
from app.security.prompt_guard import verify_coaching_numbers

try:
    import music_engine as _me  # type: ignore[import-not-found]

    HAS_REAL_ENGINE = True
    ENGINE_VERSION: str = getattr(_me, "ENGINE_VERSION", "1.0.0")
except ImportError:
    _me = None
    HAS_REAL_ENGINE = False
    ENGINE_VERSION = "1.0.0"

# Canonical tunings per contracts/ENGINE_ABI.md Sec 2.2
TUNING_SPECS: dict[str, dict[str, Any]] = {
    "E_standard": {
        "instrument": "guitar_6",
        "open_midi": [40, 45, 50, 55, 59, 64],
        "courses": {1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 40},
        "scale_mm": 648,
        "frets": 22,
    },
    "Eb_standard": {
        "instrument": "guitar_6",
        "open_midi": [39, 44, 49, 54, 58, 63],
        "courses": {1: 63, 2: 58, 3: 54, 4: 49, 5: 44, 6: 39},
        "scale_mm": 648,
        "frets": 22,
    },
    "D_standard": {
        "instrument": "guitar_6",
        "open_midi": [38, 43, 48, 53, 57, 62],
        "courses": {1: 62, 2: 57, 3: 53, 4: 48, 5: 43, 6: 38},
        "scale_mm": 648,
        "frets": 22,
    },
    "drop_D": {
        "instrument": "guitar_6",
        "open_midi": [38, 45, 50, 55, 59, 64],
        "courses": {1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 38},
        "scale_mm": 648,
        "frets": 22,
    },
    "bass_4_standard": {
        "instrument": "bass_4",
        "open_midi": [28, 33, 38, 43],
        "courses": {1: 43, 2: 38, 3: 33, 4: 28},
        "scale_mm": 864,
        "frets": 22,
    },
}

TEMPO_PROFILES: dict[str, tuple[list[float], list[float], list[str]]] = {
    "steady": ([0.60], [1.00], ["Continuo"]),
    "conservative": ([0.60, 0.70, 0.80], [0.40, 0.35, 0.25], ["Lento", "A tempo", "Rápido"]),
    "standard": ([0.70, 0.84, 1.00], [0.40, 0.35, 0.25], ["Lento", "A tempo", "Rápido"]),
    "challenge": ([0.75, 0.90, 1.05], [0.40, 0.35, 0.25], ["Lento", "A tempo", "Rápido"]),
}

SELF_RATING_MAP: dict[str, float] = {"clean": 0.95, "almost": 0.85, "dirty": 0.60}

CANONICAL_CATALOG_EXERCISES: list[dict[str, Any]] = [
    {
        "template_id": "repeated-notes",
        "version": 1,
        "label": "Notas Repetidas - Púa Alternada",
        "phase_default": "warmup",
        "technique": "alt_picking",
        "level": "beginner",
        "instrument": "guitar_6",
        "primary_hand": "right",
        "high_load": False,
        "license": "original",
        "theory_spec": {"subdiv": 4, "meter_count": 4, "meter_unit": 4, "preferred_fret": 5},
    },
    {
        "template_id": "repeated-notes-subdiv",
        "version": 1,
        "label": "Cambio de Subdivisión 8/12/16",
        "phase_default": "warmup",
        "technique": "subdiv_switch",
        "level": "intermediate",
        "instrument": "guitar_6",
        "primary_hand": "right",
        "high_load": False,
        "license": "original",
        "theory_spec": {"subdiv": 4, "meter_count": 4, "meter_unit": 4, "preferred_fret": 5},
    },
    {
        "template_id": "perm-1234",
        "version": 1,
        "label": "Permutación Cromática 1-2-3-4",
        "phase_default": "warmup",
        "technique": "chromatic",
        "level": "beginner",
        "instrument": "guitar_6",
        "primary_hand": "left",
        "high_load": False,
        "license": "original",
        "theory_spec": {"subdiv": 4, "meter_count": 4, "meter_unit": 4, "preferred_fret": 5},
    },
    {
        "template_id": "perm-1234-spider",
        "version": 1,
        "label": "Araña Cromática 1-3-2-4",
        "phase_default": "core",
        "technique": "chromatic",
        "level": "intermediate",
        "instrument": "guitar_6",
        "primary_hand": "left",
        "high_load": False,
        "license": "original",
        "theory_spec": {"subdiv": 4, "meter_count": 4, "meter_unit": 4, "preferred_fret": 5},
    },
    {
        "template_id": "scale-3nps",
        "version": 1,
        "label": "Escala 3 Notas Por Cuerda (3NPS)",
        "phase_default": "core",
        "technique": "scales_3nps",
        "level": "intermediate",
        "instrument": "guitar_6",
        "primary_hand": "both",
        "high_load": True,
        "license": "original",
        "theory_spec": {"subdiv": 4, "meter_count": 4, "meter_unit": 4, "preferred_fret": 5},
    },
    {
        "template_id": "scale-3nps-sextuplets",
        "version": 1,
        "label": "Secuencia 3NPS en Seisillos",
        "phase_default": "core",
        "technique": "scales_3nps",
        "level": "advanced",
        "instrument": "guitar_6",
        "primary_hand": "both",
        "high_load": True,
        "license": "original",
        "theory_spec": {"subdiv": 6, "meter_count": 4, "meter_unit": 4, "preferred_fret": 7},
    },
    {
        "template_id": "interval-seq",
        "version": 1,
        "label": "Secuencias de Terceras Diatónicas",
        "phase_default": "core",
        "technique": "intervals",
        "level": "intermediate",
        "instrument": "guitar_6",
        "primary_hand": "both",
        "high_load": False,
        "license": "original",
        "theory_spec": {"subdiv": 4, "meter_count": 4, "meter_unit": 4, "preferred_fret": 5},
    },
    {
        "template_id": "string-skip",
        "version": 1,
        "label": "Saltos de Cuerda - Tríadas Abiertas",
        "phase_default": "core",
        "technique": "string_skipping",
        "level": "intermediate",
        "instrument": "guitar_6",
        "primary_hand": "right",
        "high_load": True,
        "license": "original",
        "theory_spec": {"subdiv": 4, "meter_count": 4, "meter_unit": 4, "preferred_fret": 5},
    },
    {
        "template_id": "sweep-triad",
        "version": 1,
        "label": "Barrido (Sweep) Tríadas 3 Cuerdas",
        "phase_default": "core",
        "technique": "sweep",
        "level": "advanced",
        "instrument": "guitar_6",
        "primary_hand": "right",
        "high_load": True,
        "license": "original",
        "theory_spec": {"subdiv": 3, "meter_count": 4, "meter_unit": 4, "preferred_fret": 7},
    },
    {
        "template_id": "legato-cell",
        "version": 1,
        "label": "Células de Ligado (Hammer-On / Pull-Off)",
        "phase_default": "core",
        "technique": "legato",
        "level": "intermediate",
        "instrument": "guitar_6",
        "primary_hand": "left",
        "high_load": True,
        "license": "original",
        "theory_spec": {"subdiv": 4, "meter_count": 4, "meter_unit": 4, "preferred_fret": 5},
    },
    {
        "template_id": "arp-chords",
        "version": 1,
        "label": "Arpegios de Acordes - Vuelta a la Calma",
        "phase_default": "cooldown",
        "technique": "chord_arpeggio",
        "level": "beginner",
        "instrument": "guitar_6",
        "primary_hand": "both",
        "high_load": False,
        "license": "original",
        "theory_spec": {"subdiv": 2, "meter_count": 4, "meter_unit": 4, "preferred_fret": 5},
    },
    {
        "template_id": "bass-simandl-wu",
        "version": 1,
        "label": "Bajo Simandl 1-2-4 - Calentamiento",
        "phase_default": "warmup",
        "technique": "bass_fundamentals",
        "level": "beginner",
        "instrument": "bass_4",
        "primary_hand": "both",
        "high_load": False,
        "license": "original",
        "theory_spec": {"subdiv": 2, "meter_count": 4, "meter_unit": 4, "preferred_fret": 5},
    },
    {
        "template_id": "bass-simandl",
        "version": 1,
        "label": "Bajo - Groove y Arpegios Simandl",
        "phase_default": "core",
        "technique": "bass_fundamentals",
        "level": "intermediate",
        "instrument": "bass_4",
        "primary_hand": "both",
        "high_load": False,
        "license": "original",
        "theory_spec": {"subdiv": 4, "meter_count": 4, "meter_unit": 4, "preferred_fret": 5},
    },
    {
        "template_id": "bass-simandl-cd",
        "version": 1,
        "label": "Bajo - Relajación y Octavas",
        "phase_default": "cooldown",
        "technique": "bass_fundamentals",
        "level": "beginner",
        "instrument": "bass_4",
        "primary_hand": "both",
        "high_load": False,
        "license": "original",
        "theory_spec": {"subdiv": 2, "meter_count": 4, "meter_unit": 4, "preferred_fret": 5},
    },
]


def get_seed_catalog_exercises() -> list[dict[str, Any]]:
    """Return canonical catalog exercises from `music_engine` if installed, else ABI fallback."""
    if HAS_REAL_ENGINE and hasattr(_me, "list_catalog_templates"):
        try:
            templates = _me.list_catalog_templates()
            out: list[dict[str, Any]] = []
            for t in templates:
                d = t.model_dump() if hasattr(t, "model_dump") else dict(t)
                out.append(
                    {
                        "template_id": d["template_id"],
                        "version": int(d.get("version", 1)),
                        "label": str(d["label"])[:60],
                        "phase_default": d["phase_default"],
                        "technique": d["technique"],
                        "level": d["level"],
                        "instrument": d["instrument"],
                        "primary_hand": d.get("primary_hand", "both"),
                        "high_load": bool(d.get("high_load", False)),
                        "license": d.get("license", "original"),
                        "theory_spec": dict(d.get("theory_spec") or {}),
                    }
                )
            if out:
                return out
        except Exception:
            pass
    return list(CANONICAL_CATALOG_EXERCISES)


def _to_engine_profile(profile: dict[str, Any]) -> Any:
    allowed = {
        "instrument", "tuning", "scale_mm", "frets", "level", "max_span_mm",
        "laterality", "minutes_per_day", "weekly_goal_sessions", "clean_nps_by_technique",
        "pain_restricted", "progression_frozen", "pain_events_7d", "pain_share_consent",
    }
    clean = {k: v for k, v in profile.items() if k in allowed and v is not None}
    return _me.TechnicalProfileSpec(**clean)


def _to_engine_template(ex: dict[str, Any]) -> Any:
    return _me.ExerciseTemplateSpec(
        id=str(ex["id"]) if ex.get("id") else None,
        template_id=ex["template_id"],
        version=int(ex.get("version", 1)),
        label=str(ex["label"])[:60],
        phase_default=ex["phase_default"],
        technique=ex["technique"],
        level=ex.get("level", "intermediate"),
        instrument=ex.get("instrument", "guitar_6"),
        primary_hand=ex.get("primary_hand", "both"),
        high_load=bool(ex.get("high_load", False)),
        license=ex.get("license", "original"),
        theory_spec=dict(ex.get("theory_spec") or {}),
    )


def _wrap_real_resolved(res: Any) -> EngineResolvedRoutine:
    violations = [
        v.model_dump() if hasattr(v, "model_dump") else dict(v)
        for v in (res.violations or [])
    ]
    safety = validate_mei_safety(res.mei_xml, verify_hash=True)
    if not safety.valid:
        violations.extend(safety.violations)
    return EngineResolvedRoutine(
        dsl=dict(res.dsl),
        manifest=dict(res.manifest),
        mei_xml=str(res.mei_xml),
        content_hash=str(res.content_hash),
        violations=violations,
        coverage_debt=list(res.coverage_debt or []),
    )

PRESET_ROUTINE_SPECS: list[dict[str, Any]] = [
    {
        "slug": "tecnica-total-60",
        "title": "Técnica Total 60 min",
        "description": "Sesión integral de 60 minutos cubriendo púa alternada, escalas 3NPS, ligado, saltos, cromática y arpegios.",
        "minutes": 60,
        "level": "intermediate",
        "instrument": "guitar_6",
        "tuning": "E_standard",
        "key": "A",
        "tempo_profile": "standard",
        "templates": [
            ("warmup", "repeated-notes"),
            ("warmup", "perm-1234"),
            ("core", "scale-3nps"),
            ("core", "legato-cell"),
            ("core", "string-skip"),
            ("core", "interval-seq"),
            ("core", "sweep-triad"),
            ("cooldown", "arp-chords"),
        ],
    },
    {
        "slug": "express-15",
        "title": "Express 15 min",
        "description": "Rutina compacta de mantenimiento diario en 15 minutos con calentamiento y vuelta a la calma.",
        "minutes": 15,
        "level": "beginner",
        "instrument": "guitar_6",
        "tuning": "E_standard",
        "key": "A",
        "tempo_profile": "standard",
        "templates": [
            ("warmup", "repeated-notes"),
            ("core", "perm-1234"),
            ("core", "scale-3nps"),
            ("cooldown", "arp-chords"),
        ],
    },
    {
        "slug": "express-20-pua",
        "title": "Express 20 min — Púa Alternada",
        "description": "Foco en precisión de mano derecha, cambios de subdivisión y saltos de cuerda.",
        "minutes": 20,
        "level": "intermediate",
        "instrument": "guitar_6",
        "tuning": "E_standard",
        "key": "E",
        "tempo_profile": "standard",
        "templates": [
            ("warmup", "repeated-notes"),
            ("core", "repeated-notes-subdiv"),
            ("core", "string-skip"),
            ("cooldown", "arp-chords"),
        ],
    },
    {
        "slug": "legato-lab-30",
        "title": "Legato Lab 30 min",
        "description": "Desarrollo de resistencia y limpieza en hammer-ons, pull-offs y secuencias interválicas.",
        "minutes": 30,
        "level": "intermediate",
        "instrument": "guitar_6",
        "tuning": "E_standard",
        "key": "G",
        "tempo_profile": "standard",
        "templates": [
            ("warmup", "perm-1234"),
            ("core", "legato-cell"),
            ("core", "interval-seq"),
            ("core", "scale-3nps"),
            ("cooldown", "arp-chords"),
        ],
    },
    {
        "slug": "sweep-ladder-30",
        "title": "Sweep Ladder 30 min",
        "description": "Escalera progresiva de barrido en tríadas con control de silencio y sincronización.",
        "minutes": 30,
        "level": "advanced",
        "instrument": "guitar_6",
        "tuning": "E_standard",
        "key": "D",
        "tempo_profile": "challenge",
        "templates": [
            ("warmup", "repeated-notes"),
            ("core", "sweep-triad"),
            ("core", "string-skip"),
            ("core", "scale-3nps-sextuplets"),
            ("cooldown", "arp-chords"),
        ],
    },
    {
        "slug": "saltos-30",
        "title": "Saltos de Cuerda 30 min",
        "description": "Precisión espacial en saltos de cuerda y secuencias diatónicas abiertas.",
        "minutes": 30,
        "level": "intermediate",
        "instrument": "guitar_6",
        "tuning": "E_standard",
        "key": "C",
        "tempo_profile": "standard",
        "templates": [
            ("warmup", "repeated-notes"),
            ("core", "string-skip"),
            ("core", "interval-seq"),
            ("core", "perm-1234-spider"),
            ("cooldown", "arp-chords"),
        ],
    },
    {
        "slug": "bajo-fundamentos-30",
        "title": "Bajo Fundamentos 30 min",
        "description": "Rutina completa de bajo eléctrico 4 cuerdas (864mm) con digitación Simandl ergonómica.",
        "minutes": 30,
        "level": "beginner",
        "instrument": "bass_4",
        "tuning": "bass_4_standard",
        "key": "E",
        "tempo_profile": "standard",
        "templates": [
            ("warmup", "bass-simandl-wu"),
            ("core", "bass-simandl"),
            ("cooldown", "bass-simandl-cd"),
        ],
    },
    {
        "slug": "descarga-30",
        "title": "Descarga Activa 30 min (Deload)",
        "description": "Semana 4 de descarga (60/70/80%) sin alta intensidad para consolidar limpieza sin fatiga.",
        "minutes": 30,
        "level": "intermediate",
        "instrument": "guitar_6",
        "tuning": "E_standard",
        "key": "A",
        "tempo_profile": "conservative",
        "templates": [
            ("warmup", "repeated-notes"),
            ("core", "perm-1234"),
            ("core", "interval-seq"),
            ("cooldown", "arp-chords"),
        ],
    },
]


@dataclass(slots=True)
class EngineResolvedRoutine:
    dsl: dict[str, Any]
    manifest: dict[str, Any]
    mei_xml: str
    content_hash: str
    violations: list[dict[str, str]] = field(default_factory=list)
    coverage_debt: list[str] = field(default_factory=list)


def bpm_from_nps(clean_nps: float, stage_ratio: float, subdiv: int) -> int:
    if HAS_REAL_ENGINE and hasattr(_me, "bpm_from_nps"):
        return int(_me.bpm_from_nps(clean_nps, stage_ratio, subdiv))
    return max(30, min(300, round(clean_nps * stage_ratio * 60.0 / subdiv)))


def nps_from_bpm(bpm: int, subdiv: int) -> float:
    if HAS_REAL_ENGINE and hasattr(_me, "nps_from_bpm"):
        return float(_me.nps_from_bpm(bpm, subdiv))
    return round(bpm * subdiv / 60.0, 4)


def compute_progression_step(
    *,
    current_bpm: int,
    week_start_bpm: int,
    recent_scores: list[float],
    slow_stage_score: float = 0.95,
    pain_score: int = 0,
    pain_events_7d: int = 0,
    subdiv: int = 4,
) -> dict[str, Any]:
    """Compute next BPM target and Ley 25.326 health guardrail state per ENGINE_ABI.md Sec 2.5."""
    if HAS_REAL_ENGINE and hasattr(_me, "compute_progression") and hasattr(_me, "ProgressionInput"):
        try:
            inp = _me.ProgressionInput(
                current_bpm=current_bpm,
                week_start_bpm=week_start_bpm,
                recent_scores=recent_scores,
                slow_stage_score=slow_stage_score,
                pain_score=pain_score,
                pain_events_7d=pain_events_7d,
                subdiv=subdiv,
            )
            out = _me.compute_progression(inp)
            return out.model_dump() if hasattr(out, "model_dump") else dict(out)
        except Exception:
            pass

    if pain_score >= 7:
        return {
            "next_bpm_target": current_bpm,
            "next_clean_nps": nps_from_bpm(current_bpm, subdiv),
            "rule": "PAIN_SEVERE_MEDICAL_ADVISORY",
            "explanation": "Molestia severa detectada (>=7/10): se congela la progresión y se sugiere consulta médica.",
            "pain_restricted": True,
            "progression_frozen": True,
            "semaphore": "red",
            "medical_advisory": True,
        }
    if pain_score >= 3 and pain_events_7d >= 2:
        return {
            "next_bpm_target": current_bpm,
            "next_clean_nps": nps_from_bpm(current_bpm, subdiv),
            "rule": "PAIN_FREEZE_2_EVENTS_7D",
            "explanation": "Dos o más avisos de molestia en 7 días: se congela la progresión y se recomienda descanso/consulta.",
            "pain_restricted": True,
            "progression_frozen": True,
            "semaphore": "red",
            "medical_advisory": True,
        }
    if pain_score >= 3:
        return {
            "next_bpm_target": current_bpm,
            "next_clean_nps": nps_from_bpm(current_bpm, subdiv),
            "rule": "PAIN_GUARDRAIL_STRIP_HIGH_INTENSITY",
            "explanation": "Molestia moderada (>=3/10): mantenemos el BPM actual y removemos bloques de alta carga.",
            "pain_restricted": True,
            "progression_frozen": False,
            "semaphore": "amber",
            "medical_advisory": False,
        }

    if recent_scores and recent_scores[-1] < 0.60:
        nxt = max(30, round(current_bpm * 0.95))
        return {
            "next_bpm_target": nxt,
            "next_clean_nps": nps_from_bpm(nxt, subdiv),
            "rule": "DECREASE_5PCT_SINGLE_BELOW_60",
            "explanation": f"Precisión por debajo de 60%: bajamos un 5% a {nxt} BPM para recuperar limpieza.",
            "pain_restricted": False,
            "progression_frozen": False,
            "semaphore": "green",
            "medical_advisory": False,
        }

    if len(recent_scores) >= 2 and recent_scores[-1] < 0.80 and recent_scores[-2] < 0.80:
        nxt = max(30, round(current_bpm * 0.95))
        return {
            "next_bpm_target": nxt,
            "next_clean_nps": nps_from_bpm(nxt, subdiv),
            "rule": "DECREASE_5PCT_CONSECUTIVE_BELOW_80",
            "explanation": f"Dos rondas seguidas por debajo de 80%: bajamos 5% a {nxt} BPM.",
            "pain_restricted": False,
            "progression_frozen": False,
            "semaphore": "green",
            "medical_advisory": False,
        }

    if (
        len(recent_scores) >= 2
        and recent_scores[-1] >= 0.90
        and recent_scores[-2] >= 0.90
        and slow_stage_score >= 0.95
    ):
        pct_up = round(current_bpm * 1.03)
        raw_up = max(pct_up, current_bpm + 2)
        weekly_cap = round(week_start_bpm * 1.10)
        if raw_up > weekly_cap:
            nxt = min(300, max(current_bpm, weekly_cap))
            rule = "INCREASE_CAPPED_10PCT_WEEKLY"
            expl = f"Dos sesiones limpias: subimos a {nxt} BPM respetando el tope semanal de +10%."
        elif pct_up < current_bpm + 2:
            nxt = min(300, current_bpm + 2)
            rule = "INCREASE_MIN_2BPM"
            expl = f"Dos sesiones limpias: incremento mínimo efectivo de +2 BPM hasta {nxt} BPM."
        else:
            nxt = min(300, raw_up)
            rule = "INCREASE_3PCT"
            expl = f"Dos sesiones limpias (>=90%): subimos +3% hasta {nxt} BPM."
        return {
            "next_bpm_target": nxt,
            "next_clean_nps": nps_from_bpm(nxt, subdiv),
            "rule": rule,
            "explanation": expl,
            "pain_restricted": False,
            "progression_frozen": False,
            "semaphore": "green",
            "medical_advisory": False,
        }

    return {
        "next_bpm_target": current_bpm,
        "next_clean_nps": nps_from_bpm(current_bpm, subdiv),
        "rule": "HOLD_ACCURACY_BAND",
        "explanation": f"Consolidando en {current_bpm} BPM hasta acumular dos sesiones limpias seguidas.",
        "pain_restricted": False,
        "progression_frozen": False,
        "semaphore": "green",
        "medical_advisory": False,
    }


def _phase_budgets(total_seconds: int) -> tuple[int, int, int]:
    wu = max(120, round(total_seconds * 0.22))
    cd = max(60, round(total_seconds * 0.10))
    core = max(180, total_seconds - wu - cd)
    return wu, core, cd


def _distribute_budget(weights: list[int], budget_s: int, min_each: int = 30) -> list[int]:
    if not weights:
        return []
    n = len(weights)
    if budget_s <= n * min_each:
        base = max(min_each, budget_s // n)
        return [base] * n
    rem = budget_s - n * min_each
    total_w = sum(max(1, w) for w in weights)
    raw = [min_each + rem * (max(1, w) / total_w) for w in weights]
    floored = [int(math.floor(x)) for x in raw]
    diff = budget_s - sum(floored)
    fracs = sorted(range(n), key=lambda i: (-(raw[i] - floored[i]), i))
    for idx in fracs[: max(0, diff)]:
        floored[idx] += 1
    return floored


_KEY_PC: dict[str, int] = {
    "C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "Fb": 4, "E#": 5,
    "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10,
    "B": 11, "Cb": 11, "B#": 0,
}

_MIDI_PNAME: list[tuple[str, str | None]] = [
    ("c", None), ("c", "s"), ("d", None), ("e", "f"), ("e", None), ("f", None),
    ("f", "s"), ("g", None), ("a", "f"), ("a", None), ("b", "f"), ("b", None),
]

_CDE_TO_DOREMI: dict[str, str] = {
    "C": "Do", "D": "Re", "E": "Mi", "F": "Fa", "G": "Sol", "A": "La", "B": "Si",
}


def _to_doremi(note_name: str) -> str:
    if not note_name:
        return note_name
    letter = note_name[0].upper()
    acc = note_name[1:]
    return _CDE_TO_DOREMI.get(letter, letter) + acc


def _find_best_course_fret(midi: int, courses: dict[int, int], pref_fret: int = 5, max_fret: int = 22) -> tuple[int, int]:
    best: tuple[float, int, int] | None = None
    for course in sorted(courses.keys(), reverse=True):
        fret = midi - courses[course]
        if 0 <= fret <= max_fret:
            dist = abs(fret - (pref_fret + 1.5)) + (2.0 if fret == 0 else 0.0)
            cand = (dist, course, fret)
            if best is None or cand < best:
                best = cand
    if best is None:
        lowest_course = max(courses.keys())
        return lowest_course, max(0, min(max_fret, midi - courses[lowest_course]))
    return best[1], best[2]


def _emit_mei_and_manifest(
    *,
    title: str,
    key: str,
    instrument: str,
    tuning: str,
    round_defs: list[dict[str, Any]],
    clean_nps_map: dict[str, float],
    pain_restricted: bool = False,
) -> EngineResolvedRoutine:
    """Build deterministic MEI 5.1 XML + manifest.v1 + DSL satisfying contracts/schemas/manifest.v1.json."""
    tuning_key = tuning if tuning in TUNING_SPECS else ("bass_4_standard" if instrument == "bass_4" else "E_standard")
    spec = TUNING_SPECS[tuning_key]
    instr_type = spec["instrument"]
    courses: dict[int, int] = spec["courses"]
    norm_key = key if key in {"C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"} else "A"
    root_pc = _KEY_PC.get(norm_key, 9)

    manifest_rounds: list[dict[str, Any]] = []
    dsl_rounds: list[dict[str, Any]] = []
    phase_xml_groups: dict[str, list[str]] = {"warmup": [], "core": [], "cooldown": []}

    piece_cursor_s = 0.0
    wu_s = 0.0
    core_s = 0.0
    cd_s = 0.0

    for idx, rd in enumerate(round_defs, start=1):
        phase = rd["phase"]
        technique = rd["technique"]
        subdiv = int(rd.get("subdiv", 4))
        if subdiv not in (2, 3, 4, 6):
            subdiv = 4
        meter_count = 4
        meter_unit = 4
        beats_per_pass = float(meter_count)
        seconds = max(30, int(rd["seconds"]))
        profile_name = rd.get("tempo_profile", "standard")
        if phase in ("warmup", "cooldown"):
            ratios = [0.60 if phase == "warmup" else 0.55]
            splits = [1.0]
            labels = ["Continuo"]
            profile_name = "steady"
        else:
            if pain_restricted and profile_name == "challenge":
                profile_name = "conservative"
            ratios, splits, labels = TEMPO_PROFILES.get(profile_name, TEMPO_PROFILES["standard"])

        clean_nps = float(clean_nps_map.get(technique, 5.0))
        round_id = f"r{idx:02d}"
        ex_slug = re.sub(r"[^a-z0-9]+", "", str(rd.get("template_id", "ex")).lower())[:12] or "ex"
        ex_id = f"{round_id}-{ex_slug}"
        tmpl_ref = f"{rd.get('template_id', 'repeated-notes')}@{rd.get('version', 1)}"

        # Build 4 notes (or subdiv*1 measure = 4 beats) per pass
        notes_per_pass = max(4, meter_count * subdiv)
        # Keep note count compact yet realistic (1 measure = meter_count * subdiv notes)
        base_midi = (36 if instr_type == "bass_4" else 48) + root_pc
        scale_offsets = [0, 2, 3, 5, 7, 8, 10, 12]
        notes_list: list[dict[str, Any]] = []
        staff1_notes_xml: list[str] = []
        staff2_notes_xml: list[str] = []
        qdur = round(1.0 / subdiv, 4)
        dur_mei = {2: "8", 3: "8", 4: "16", 6: "16"}.get(subdiv, "16")

        for n_idx in range(notes_per_pass):
            midi = base_midi + scale_offsets[n_idx % len(scale_offsets)]
            course, fret = _find_best_course_fret(midi, courses, pref_fret=5, max_fret=spec["frets"])
            nid = f"{round_id}-{ex_slug}-m1n{n_idx + 1}"
            tnid = f"{nid}t"
            qstamp = round(n_idx * qdur, 4)
            pname, accid = _MIDI_PNAME[midi % 12]
            octave = (midi // 12) - 1
            artic = "dnbow" if n_idx % 2 == 0 else "upbow"
            if technique == "legato":
                artic = "hammer" if n_idx % 2 == 1 else "none"
            finger = 0 if fret == 0 else min(4, max(1, (fret - 4) if fret >= 5 else fret))
            notes_list.append(
                {
                    "note_id": nid,
                    "tab_note_id": tnid,
                    "qstamp": qstamp,
                    "qdur": qdur,
                    "midi": midi,
                    "course": course,
                    "fret": fret,
                    "finger": finger,
                    "artic": artic,
                    "measure_n": 1,
                }
            )
            acc_attr = f' accid="{accid}"' if accid else ""
            staff1_notes_xml.append(
                f'<note xml:id="{nid}" pname="{pname}" oct="{octave}" dur="{dur_mei}"{acc_attr} tab.course="{course}" tab.fret="{fret}"/>'
            )
            staff2_notes_xml.append(
                f'<tabGrp dur="{dur_mei}"><note xml:id="{tnid}" tab.course="{course}" tab.fret="{fret}"/></tabGrp>'
            )

        # Build tempo ladder passes matching round seconds
        passes: list[dict[str, Any]] = []
        stage_sections_xml: list[str] = []
        expansion_refs: list[str] = []
        round_t = 0.0
        pass_index = 0
        bpms_stage: list[int] = []

        for st_idx, (ratio, split, st_label) in enumerate(zip(ratios, splits, labels), start=1):
            bpm = bpm_from_nps(clean_nps, ratio, subdiv)
            bpms_stage.append(bpm)
            st_id = f"{round_id}-t{st_idx}"
            stage_sections_xml.append(f'<section xml:id="{st_id}"><scoreDef midi.bpm="{bpm}"/></section>')
            pass_dur_s = round(beats_per_pass * 60.0 / bpm, 4)
            st_budget = seconds * split
            n_passes = max(1, int(round(st_budget / pass_dur_s)))
            for _ in range(n_passes):
                t0 = round(round_t, 4)
                t1 = round(round_t + pass_dur_s, 4)
                passes.append(
                    {
                        "pass_index": pass_index,
                        "stage_id": st_id,
                        "stage_label": st_label,
                        "stage_ratio": ratio,
                        "bpm": bpm,
                        "nps": nps_from_bpm(bpm, subdiv),
                        "t0_s": t0,
                        "t1_s": t1,
                        "piece_t0_s": round(piece_cursor_s + t0, 4),
                        "piece_t1_s": round(piece_cursor_s + t1, 4),
                        "beats": beats_per_pass,
                    }
                )
                expansion_refs.extend([f"#{st_id}", f"#{ex_id}"])
                round_t = t1
                pass_index += 1

        actual_round_dur = round(round_t, 4)
        if phase == "warmup":
            wu_s += actual_round_dur
        elif phase == "core":
            core_s += actual_round_dur
        else:
            cd_s += actual_round_dur

        clef_shape = "F" if instr_type == "bass_4" else "G"
        clef_line = "4" if instr_type == "bass_4" else "2"
        tuning_courses_xml = "".join(
            f'<course n="{c}" pname="{_MIDI_PNAME[m % 12][0]}" oct="{(m // 12) - 1}"/>'
            for c, m in sorted(courses.items())
        )
        safe_label = (
            str(rd.get("label", f"Round {idx}"))
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )[:60]
        round_xml = (
            f'<mdiv xml:id="{round_id}" type="round" attacca="true" label="{safe_label}">'
            f"<score>"
            f'<scoreDef meter.count="{meter_count}" meter.unit="{meter_unit}">'
            f"<staffGrp>"
            f'<staffDef n="1" lines="5" clef.shape="{clef_shape}" clef.line="{clef_line}" clef.dis="8" clef.dis.place="below"/>'
            f'<staffDef n="2" lines="{len(courses)}" notationtype="tab.guitar"><tuning>{tuning_courses_xml}</tuning></staffDef>'
            f"</staffGrp>"
            f"</scoreDef>"
            f'<section xml:id="{round_id}-main">'
            f'<expansion xml:id="{round_id}-exp" plist="{" ".join(expansion_refs)}"/>'
            f"{''.join(stage_sections_xml)}"
            f'<section xml:id="{ex_id}">'
            f'<measure n="1">'
            f'<dir staff="1" tstamp="1" place="above">{safe_label}</dir>'
            f'<staff n="1"><layer n="1">{"".join(staff1_notes_xml)}</layer></staff>'
            f'<staff n="2"><layer n="1">{"".join(staff2_notes_xml)}</layer></staff>'
            f"</measure>"
            f"</section>"
            f"</section>"
            f"</score>"
            f"</mdiv>"
        )
        phase_xml_groups[phase].append(round_xml)

        chord_root_midi = (36 if instr_type == "bass_4" else 48) + root_pc
        manifest_rounds.append(
            {
                "round_id": round_id,
                "slot": idx,
                "phase": phase,
                "label": str(rd.get("label", f"Round {idx}"))[:60],
                "technique": technique,
                "exercise_id": ex_id,
                "template_ref": tmpl_ref,
                "license": rd.get("license", "original"),
                "subdiv": subdiv,
                "meter_count": meter_count,
                "meter_unit": meter_unit,
                "beats_per_pass": beats_per_pass,
                "locked": bool(rd.get("locked", False)),
                "high_intensity": bool(rd.get("high_load", False)) and not pain_restricted,
                "primary_hand": rd.get("primary_hand", "both"),
                "start_s": round(piece_cursor_s, 4),
                "duration_s": actual_round_dur,
                "harmony_chords": [
                    {
                        "degree": "i",
                        "symbol": f"{norm_key}m",
                        "midi_notes": [chord_root_midi, chord_root_midi + 3, chord_root_midi + 7],
                    }
                ],
                "passes": passes,
                "notes": notes_list,
            }
        )
        dsl_rounds.append(
            {
                "slot": idx,
                "phase": phase,
                "exercise_id": str(rd.get("exercise_uuid", "")),
                "template_id": rd.get("template_id", "repeated-notes"),
                "label": str(rd.get("label", f"Round {idx}"))[:60],
                "technique": technique,
                "seconds": int(round(actual_round_dur)),
                "bpm_start": bpms_stage[0],
                "bpm_end": bpms_stage[-1],
                "tempo_profile": profile_name,
                "locked": bool(rd.get("locked", False)),
                "primary_hand": rd.get("primary_hand", "both"),
                "high_load": bool(rd.get("high_load", False)),
            }
        )
        piece_cursor_s = round(piece_cursor_s + actual_round_dur, 4)

    total_dur = max(1.0, round(piece_cursor_s, 4))
    safe_title = title.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")[:120]
    body_phases = "".join(
        f'<mdiv xml:id="phase-{ph}" type="phase" label="{ph}">{"".join(items)}</mdiv>'
        for ph, items in phase_xml_groups.items()
        if items
    )
    mei_raw = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<mei xmlns="http://www.music-encoding.org/ns/mei" meiversion="5.1">'
        "<meiHead>"
        "<fileDesc>"
        f"<titleStmt><title>{safe_title}</title></titleStmt>"
        "<pubStmt/>"
        "</fileDesc>"
        '<altId type="content_hash"></altId>'
        "<encodingDesc><appInfo>"
        f'<application version="{ENGINE_VERSION}"><name>mgym-engine</name></application>'
        "</appInfo></encodingDesc>"
        "</meiHead>"
        f"<music><body>{body_phases}</body></music>"
        "</mei>"
    )
    content_hash = compute_canonical_mei_hash(mei_raw)
    mei_xml = mei_raw.replace(
        '<altId type="content_hash"></altId>',
        f'<altId type="content_hash">{content_hash}</altId>',
        1,
    )

    manifest: dict[str, Any] = {
        "schema_version": "manifest.v1",
        "engine_version": ENGINE_VERSION,
        "content_hash": content_hash,
        "routine_title": title[:120],
        "key": norm_key,
        "instrument": {
            "type": instr_type,
            "tuning_name": tuning_key,
            "open_midi": list(spec["open_midi"]),
            "scale_mm": spec["scale_mm"],
            "frets": spec["frets"],
        },
        "total_duration_s": total_dur,
        "phase_breakdown": {
            "warmup_s": round(wu_s, 4),
            "core_s": round(core_s, 4),
            "cooldown_s": round(cd_s, 4),
            "warmup_pct": round(wu_s * 100.0 / total_dur, 2),
            "core_pct": round(core_s * 100.0 / total_dur, 2),
            "cooldown_pct": round(cd_s * 100.0 / total_dur, 2),
        },
        "rounds": manifest_rounds,
    }
    dsl: dict[str, Any] = {
        "schema_version": "routine.v1",
        "title": title[:120],
        "key": norm_key,
        "instrument": instr_type,
        "tuning": tuning_key,
        "total_seconds": int(round(total_dur)),
        "pain_restricted": pain_restricted,
        "rounds": dsl_rounds,
    }
    safety = validate_mei_safety(mei_xml, verify_hash=True)
    return EngineResolvedRoutine(
        dsl=dsl,
        manifest=manifest,
        mei_xml=mei_xml,
        content_hash=content_hash,
        violations=safety.violations,
        coverage_debt=[],
    )


def build_template_routine(
    *,
    constraints: dict[str, Any],
    profile: dict[str, Any],
    catalog_exercises: list[dict[str, Any]],
    slug: str | None = None,
) -> EngineResolvedRoutine:
    """Deterministic L2 routine builder (delegates directly to `music_engine` when installed)."""
    if HAS_REAL_ENGINE and hasattr(_me, "build_template_routine"):
        try:
            prof_dict = dict(profile)
            if constraints.get("pain_restricted"):
                prof_dict["pain_restricted"] = True
            prof_spec = _to_engine_profile(prof_dict)
            res = _me.build_template_routine(constraints=constraints, profile=prof_spec, slug=slug)
            wrapped = _wrap_real_resolved(res)
            if constraints.get("title"):
                wrapped.dsl["title"] = str(constraints["title"])[:120]
            return wrapped
        except Exception:
            pass
    target_minutes = int(constraints.get("total_minutes") or profile.get("minutes_per_day") or 30)
    target_minutes = max(10, min(120, target_minutes))
    total_s = target_minutes * 60
    instrument = str(constraints.get("instrument") or profile.get("instrument") or "guitar_6")
    tuning = str(constraints.get("tuning") or profile.get("tuning") or ("bass_4_standard" if instrument == "bass_4" else "E_standard"))
    key = str(constraints.get("key") or "A")
    if key == "auto":
        key = "A"
    pain_restricted = bool(constraints.get("pain_restricted") or profile.get("pain_restricted"))
    tempo_profile = str(constraints.get("tempo_profile") or ("conservative" if pain_restricted else "standard"))
    focus: list[str] = list(constraints.get("focus") or [])
    title = str(constraints.get("title") or "")

    ex_by_template = {ex["template_id"]: ex for ex in catalog_exercises}

    preset = next((p for p in PRESET_ROUTINE_SPECS if slug and p["slug"] == slug), None)
    selected_specs: list[tuple[str, dict[str, Any]]] = []
    if preset:
        if not title:
            title = preset["title"]
        instrument = preset["instrument"]
        tuning = preset["tuning"]
        key = constraints.get("key") or preset["key"]
        if key == "auto":
            key = preset["key"]
        tempo_profile = constraints.get("tempo_profile") or preset["tempo_profile"]
        for ph, tmpl_id in preset["templates"]:
            ex = ex_by_template.get(tmpl_id)
            if ex is None:
                continue
            if pain_restricted and ex.get("high_load") and ph == "core":
                ex = ex_by_template.get("interval-seq") or ex_by_template.get("perm-1234") or ex
            selected_specs.append((ph, ex))
    else:
        if not title:
            title = f"Rutina Determinística {target_minutes} min"
        pool = [ex for ex in catalog_exercises if ex.get("instrument") == instrument]
        if not pool:
            pool = list(catalog_exercises)
        if pain_restricted:
            safe_pool = [ex for ex in pool if not ex.get("high_load")]
            if safe_pool:
                pool = safe_pool
        wu = [ex for ex in pool if ex.get("phase_default") == "warmup"] or pool[:1]
        cd = [ex for ex in pool if ex.get("phase_default") == "cooldown"] or pool[-1:]
        cores = [ex for ex in pool if ex.get("phase_default") == "core"]
        if focus:
            prioritized = [ex for ex in cores if ex.get("technique") in focus]
            others = [ex for ex in cores if ex.get("technique") not in focus]
            cores = prioritized + others
        if not cores:
            cores = pool[:2]
        n_core = 2 if target_minutes <= 20 else (3 if target_minutes <= 40 else min(5, len(cores)))
        selected_specs.append(("warmup", wu[0]))
        for ex in cores[:n_core]:
            selected_specs.append(("core", ex))
        selected_specs.append(("cooldown", cd[0]))

    wu_b, core_b, cd_b = _phase_budgets(total_s)
    phase_items: dict[str, list[dict[str, Any]]] = {"warmup": [], "core": [], "cooldown": []}
    for ph, ex in selected_specs:
        phase_items[ph].append(ex)

    round_defs: list[dict[str, Any]] = []
    for ph, budget in (("warmup", wu_b), ("core", core_b), ("cooldown", cd_b)):
        items = phase_items[ph]
        if not items:
            continue
        durations = _distribute_budget([1] * len(items), budget, min_each=60 if ph != "cooldown" else 60)
        for ex, secs in zip(items, durations):
            spec_t = ex.get("theory_spec") or {}
            round_defs.append(
                {
                    "phase": ph,
                    "exercise_uuid": str(ex.get("id", "")),
                    "template_id": ex["template_id"],
                    "version": ex.get("version", 1),
                    "label": ex["label"],
                    "technique": ex["technique"],
                    "primary_hand": ex.get("primary_hand", "both"),
                    "high_load": bool(ex.get("high_load", False)),
                    "license": ex.get("license", "original"),
                    "subdiv": int(spec_t.get("subdiv", 4)),
                    "seconds": secs,
                    "tempo_profile": "steady" if ph in ("warmup", "cooldown") else tempo_profile,
                    "locked": False,
                }
            )

    clean_nps_map = dict(profile.get("clean_nps_by_technique") or {})
    return _emit_mei_and_manifest(
        title=title,
        key=key,
        instrument=instrument,
        tuning=tuning,
        round_defs=round_defs,
        clean_nps_map=clean_nps_map,
        pain_restricted=pain_restricted,
    )


def resolve_plan_v1(
    *,
    plan: dict[str, Any],
    candidates_by_handle: dict[str, dict[str, Any]],
    profile: dict[str, Any],
    catalog_exercises: list[dict[str, Any]],
    instrument: str,
    tuning: str,
    title: str | None = None,
) -> EngineResolvedRoutine:
    """Resolve a schema-validated `plan.v1` JSON object into canonical MEI + manifest + DSL.

    Zero numbers come from the LLM: only handles (`c01..c60`), weights (1..5), and enum profiles.
    """
    if HAS_REAL_ENGINE and hasattr(_me, "resolve_plan_v1"):
        try:
            prof_dict = {**profile, "instrument": instrument, "tuning": tuning}
            if "health_restriction_applied" in (plan.get("unresolved") or []):
                prof_dict["pain_restricted"] = True
            prof_spec = _to_engine_profile(prof_dict)
            handle_specs = {h: _to_engine_template(ex) for h, ex in candidates_by_handle.items()}
            res = _me.resolve_plan_v1(plan=plan, candidates_by_handle=handle_specs, profile=prof_spec)
            wrapped = _wrap_real_resolved(res)
            if title:
                wrapped.dsl["title"] = title[:120]
            return wrapped
        except Exception:
            pass
    constraints = plan.get("constraints") or {}
    total_minutes = int(constraints.get("total_minutes") or profile.get("minutes_per_day") or 30)
    total_s = max(10, min(120, total_minutes)) * 60
    key = constraints.get("key") or "A"
    if key == "auto":
        key = "A"
    pain_restricted = bool(profile.get("pain_restricted")) or (
        "health_restriction_applied" in (plan.get("unresolved") or [])
    )

    plan_rounds = plan.get("rounds") or []
    phase_groups: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {
        "warmup": [],
        "core": [],
        "cooldown": [],
    }
    for pr in plan_rounds:
        handle = pr.get("candidate")
        if not handle or handle not in candidates_by_handle:
            continue
        ex = candidates_by_handle[handle]
        if pain_restricted and ex.get("high_load"):
            continue
        phase = pr.get("phase") or ex.get("phase_default") or "core"
        if phase not in phase_groups:
            phase = "core"
        phase_groups[phase].append((pr, ex))

    # Ensure I1/I2 physiological completeness: warmup + core + cooldown present
    pool = [ex for ex in catalog_exercises if ex.get("instrument") == instrument] or catalog_exercises
    if pain_restricted:
        pool = [ex for ex in pool if not ex.get("high_load")] or pool
    if not phase_groups["warmup"]:
        wu = next((ex for ex in pool if ex.get("phase_default") == "warmup"), pool[0])
        phase_groups["warmup"].append(({"weight": 2, "tempo_profile": "steady"}, wu))
    if not phase_groups["core"]:
        core = next((ex for ex in pool if ex.get("phase_default") == "core"), pool[0])
        phase_groups["core"].append(({"weight": 3, "tempo_profile": "conservative" if pain_restricted else "standard"}, core))
    if not phase_groups["cooldown"]:
        cd = next((ex for ex in pool if ex.get("phase_default") == "cooldown"), pool[-1])
        phase_groups["cooldown"].append(({"weight": 1, "tempo_profile": "steady"}, cd))

    wu_b, core_b, cd_b = _phase_budgets(total_s)
    round_defs: list[dict[str, Any]] = []
    for ph, budget in (("warmup", wu_b), ("core", core_b), ("cooldown", cd_b)):
        entries = phase_groups[ph]
        weights = [int(pr.get("weight", 2)) for pr, _ in entries]
        durations = _distribute_budget(weights, budget, min_each=60)
        for (pr, ex), secs in zip(entries, durations):
            spec_t = ex.get("theory_spec") or {}
            tp = pr.get("tempo_profile", "standard")
            if ph in ("warmup", "cooldown"):
                tp = "steady"
            elif pain_restricted and tp == "challenge":
                tp = "conservative"
            round_defs.append(
                {
                    "phase": ph,
                    "exercise_uuid": str(ex.get("id", "")),
                    "template_id": ex["template_id"],
                    "version": ex.get("version", 1),
                    "label": ex["label"],
                    "technique": ex["technique"],
                    "primary_hand": ex.get("primary_hand", "both"),
                    "high_load": bool(ex.get("high_load", False)),
                    "license": ex.get("license", "original"),
                    "subdiv": int(spec_t.get("subdiv", 4)),
                    "seconds": secs,
                    "tempo_profile": tp,
                    "locked": False,
                }
            )

    routine_title = title or f"Plan Personalizado {total_minutes} min ({key})"
    return _emit_mei_and_manifest(
        title=routine_title,
        key=key,
        instrument=instrument,
        tuning=tuning,
        round_defs=round_defs,
        clean_nps_map=dict(profile.get("clean_nps_by_technique") or {}),
        pain_restricted=pain_restricted,
    )


def apply_remix(
    *,
    base_dsl: dict[str, Any],
    remix_req: dict[str, Any],
    profile: dict[str, Any],
    catalog_by_id: dict[str, dict[str, Any]],
) -> EngineResolvedRoutine:
    """Apply deterministic remix operation and regenerate canonical MEI + manifest + violations."""
    if HAS_REAL_ENGINE and hasattr(_me, "apply_remix") and hasattr(_me, "RoutineSpec"):
        try:
            routine_spec = _me.RoutineSpec.model_validate(base_dsl)
            prof_spec = _to_engine_profile(profile)
            cat_specs = {cid: _to_engine_template(ex) for cid, ex in catalog_by_id.items()}
            res = _me.apply_remix(routine_spec, remix_req, prof_spec, cat_specs)
            return _wrap_real_resolved(res)
        except ValueError:
            # Propagate domain validation errors (e.g. locked round / last round in phase) to 422
            raise
        except Exception:
            pass
    dsl = copy.deepcopy(base_dsl)
    op = remix_req["operation"]
    rounds: list[dict[str, Any]] = list(dsl.get("rounds") or [])
    key = str(dsl.get("key", "A"))
    instrument = str(dsl.get("instrument", "guitar_6"))
    tuning = str(dsl.get("tuning", "E_standard"))
    title = str(remix_req.get("title") or dsl.get("title") or "Rutina")
    pain_restricted = bool(profile.get("pain_restricted") or dsl.get("pain_restricted"))
    coverage_debt: list[str] = []

    if op == "rescale":
        target_min = int(remix_req.get("target_minutes") or 30)
        total_s = max(10, min(120, target_min)) * 60
        wu_b, core_b, cd_b = _phase_budgets(total_s)
        for ph, budget in (("warmup", wu_b), ("core", core_b), ("cooldown", cd_b)):
            ph_rounds = [r for r in rounds if r["phase"] == ph]
            if not ph_rounds:
                continue
            # Drop unlocked lowest-priority rounds if budget < min_s * count
            while len(ph_rounds) > 1 and len(ph_rounds) * 60 > budget:
                unlocked = [r for r in ph_rounds if not r.get("locked")]
                if not unlocked:
                    break
                victim = unlocked[-1]
                coverage_debt.append(str(victim.get("template_id") or victim.get("technique")))
                rounds.remove(victim)
                ph_rounds.remove(victim)
            weights = [max(1, int(r.get("seconds", 120))) for r in ph_rounds]
            new_durs = _distribute_budget(weights, budget, min_each=60)
            for r, sec in zip(ph_rounds, new_durs):
                r["seconds"] = sec
    elif op == "transpose":
        if remix_req.get("key"):
            key = str(remix_req["key"])
    elif op == "tuning":
        if remix_req.get("tuning") and remix_req["tuning"] in TUNING_SPECS:
            tuning = str(remix_req["tuning"])
            instrument = TUNING_SPECS[tuning]["instrument"]
    elif op == "tempo_profile":
        tp = remix_req.get("tempo_profile") or "standard"
        slot = remix_req.get("slot")
        for r in rounds:
            if slot is None or r["slot"] == slot:
                if r["phase"] == "core":
                    r["tempo_profile"] = tp
    elif op == "toggle_lock":
        slot = remix_req.get("slot")
        for r in rounds:
            if r["slot"] == slot:
                r["locked"] = not bool(r.get("locked", False))
    elif op == "swap_round":
        slot = remix_req.get("slot")
        ex_id = str(remix_req.get("exercise_id") or "")
        ex = catalog_by_id.get(ex_id)
        if ex:
            for r in rounds:
                if r["slot"] == slot:
                    r["exercise_id"] = str(ex["id"])
                    r["template_id"] = ex["template_id"]
                    r["label"] = ex["label"]
                    r["technique"] = ex["technique"]
                    r["primary_hand"] = ex.get("primary_hand", "both")
                    r["high_load"] = bool(ex.get("high_load", False))
    elif op == "reorder":
        src = remix_req.get("slot")
        dst = remix_req.get("target_slot")
        if src and dst and 1 <= src <= len(rounds) and 1 <= dst <= len(rounds):
            item = rounds.pop(src - 1)
            rounds.insert(dst - 1, item)
            # Enforce I1 phase order (warmup -> core -> cooldown)
            order = {"warmup": 0, "core": 1, "cooldown": 2}
            rounds.sort(key=lambda r: order.get(r["phase"], 1))
    elif op == "fork":
        title = remix_req.get("title") or f"{title} (Copia)"

    # Normalize into round_defs
    round_defs: list[dict[str, Any]] = []
    for r in rounds:
        ex_meta = catalog_by_id.get(str(r.get("exercise_id", "")))
        spec_t = (ex_meta or {}).get("theory_spec") or {}
        round_defs.append(
            {
                "phase": r["phase"],
                "exercise_uuid": str(r.get("exercise_id", "")),
                "template_id": r.get("template_id", "repeated-notes"),
                "version": 1,
                "label": r.get("label", "Ejercicio"),
                "technique": r.get("technique", "alt_picking"),
                "primary_hand": r.get("primary_hand", "both"),
                "high_load": bool(r.get("high_load", False)),
                "license": (ex_meta or {}).get("license", "original"),
                "subdiv": int(spec_t.get("subdiv", 4)),
                "seconds": max(60, int(r.get("seconds", 120))),
                "tempo_profile": r.get("tempo_profile", "standard"),
                "locked": bool(r.get("locked", False)),
            }
        )

    resolved = _emit_mei_and_manifest(
        title=title,
        key=key,
        instrument=instrument,
        tuning=tuning,
        round_defs=round_defs,
        clean_nps_map=dict(profile.get("clean_nps_by_technique") or {}),
        pain_restricted=pain_restricted,
    )
    resolved.coverage_debt = coverage_debt
    return resolved


# ---------------------------------------------------------------------------
# F7 Music Theory Solver + Deterministic Fallback Parser (ENGINE_ABI.md)
# ---------------------------------------------------------------------------
_CHORD_INTERVALS: dict[str, list[int]] = {
    "maj": [0, 4, 7],
    "m": [0, 3, 7],
    "7": [0, 4, 7, 10],
    "maj7": [0, 4, 7, 11],
    "m7": [0, 3, 7, 10],
    "m7b5": [0, 3, 6, 10],
    "dim7": [0, 3, 6, 9],
    "aug": [0, 4, 8],
    "add9": [0, 4, 7, 2],
    "7b9": [0, 4, 7, 10, 1],
    "6": [0, 4, 7, 9],
    "m6": [0, 3, 7, 9],
}

_SCALE_INTERVALS: dict[str, list[int]] = {
    "ionian": [0, 2, 4, 5, 7, 9, 11],
    "dorian": [0, 2, 3, 5, 7, 9, 10],
    "phrygian": [0, 1, 3, 5, 7, 8, 10],
    "lydian": [0, 2, 4, 6, 7, 9, 11],
    "mixolydian": [0, 2, 4, 5, 7, 9, 10],
    "aeolian": [0, 2, 3, 5, 7, 8, 10],
    "locrian": [0, 1, 3, 5, 6, 8, 10],
    "melodic_minor": [0, 2, 3, 5, 7, 9, 11],
    "harmonic_minor": [0, 2, 3, 5, 7, 8, 11],
    "diminished_hw": [0, 1, 3, 4, 6, 7, 9, 10],
    "diminished_wh": [0, 2, 3, 5, 6, 8, 9, 11],
    "whole_tone": [0, 2, 4, 6, 8, 10],
    "pentatonic_minor": [0, 3, 5, 7, 10],
    "pentatonic_major": [0, 2, 4, 7, 9],
}

_LETTERS = ["C", "D", "E", "F", "G", "A", "B"]
_LETTER_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_INTERVAL_NAMES_ES: dict[int, tuple[str, str]] = {
    0: ("unísono", "P1"),
    1: ("segunda menor", "m2"),
    2: ("segunda mayor", "M2"),
    3: ("tercera menor", "m3"),
    4: ("tercera mayor", "M3"),
    5: ("cuarta justa", "P4"),
    6: ("tritono", "TT"),
    7: ("quinta justa", "P5"),
    8: ("sexta menor", "m6"),
    9: ("sexta mayor", "M6"),
    10: ("séptima menor", "m7"),
    11: ("séptima mayor", "M7"),
}
_PC_SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_PC_FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]


def _spell_heptatonic(root: str, intervals: list[int]) -> list[str]:
    root_letter = root[0].upper()
    start_idx = _LETTERS.index(root_letter)
    root_pc = _KEY_PC[root]
    notes: list[str] = []
    for deg, iv in enumerate(intervals):
        target_pc = (root_pc + iv) % 12
        letter = _LETTERS[(start_idx + deg) % 7]
        base_pc = _LETTER_PC[letter]
        diff = (target_pc - base_pc) % 12
        if diff == 0:
            notes.append(letter)
        elif diff == 1:
            notes.append(f"{letter}#")
        elif diff == 2:
            notes.append(f"{letter}##")
        elif diff == 11:
            notes.append(f"{letter}b")
        elif diff == 10:
            notes.append(f"{letter}bb")
        else:
            notes.append(_PC_FLAT[target_pc] if "b" in root else _PC_SHARP[target_pc])
    return notes


def _spell_pc_list(pcs: list[int], prefer_flat: bool = False) -> list[str]:
    table = _PC_FLAT if prefer_flat else _PC_SHARP
    return [table[pc % 12] for pc in pcs]


def solve_theory_query(consulta: dict[str, Any]) -> dict[str, Any]:
    """Deterministic F7 Theory Solver (delegates to `music_engine` when installed)."""
    if HAS_REAL_ENGINE and hasattr(_me, "solve_theory_query"):
        try:
            ans = _me.solve_theory_query(consulta)
            return ans.model_dump() if hasattr(ans, "model_dump") else dict(ans)
        except Exception:
            pass

    op = consulta["op"]
    tuning_name = consulta.get("afinacion", "E_standard")
    spec = TUNING_SPECS.get(tuning_name, TUNING_SPECS["E_standard"])

    if op in ("acorde_notas", "enarmonias"):
        acorde = consulta.get("acorde") or {"raiz": "C", "calidad": "maj", "bajo": None}
        raiz = acorde["raiz"]
        cal = acorde["calidad"]
        root_pc = _KEY_PC[raiz]
        pcs = [(root_pc + iv) % 12 for iv in _CHORD_INTERVALS.get(cal, [0, 4, 7])]
        use_flat = "b" in raiz or cal in {"m", "m7", "7", "m7b5", "dim7", "7b9"}
        notes_cde = _spell_pc_list(pcs, prefer_flat=use_flat)
        if raiz in notes_cde or raiz[0] in _LETTERS:
            notes_cde[0] = raiz
        notes_doremi = [_to_doremi(n) for n in notes_cde]
        answer: dict[str, Any] = {
            "pitch_classes": pcs,
            "notes_cde": notes_cde,
            "notes_doremi": notes_doremi,
        }
        if op == "enarmonias":
            equiv: list[str] = []
            if cal == "m7":
                rel_major = _PC_FLAT[(root_pc + 3) % 12] if use_flat else _PC_SHARP[(root_pc + 3) % 12]
                equiv.append(f"{rel_major}6/{raiz}")
            answer["enharmonic_spellings"] = [f"{raiz}{cal}"]
            answer["equivalent_chords_same_pcs"] = equiv
            txt_cde = f"{raiz}{cal}: notas {', '.join(notes_cde)} (equivalentes: {', '.join(equiv) or 'ninguno'})."
            txt_do = f"{_to_doremi(raiz)}{cal}: notas {', '.join(notes_doremi)}."
        else:
            txt_cde = f"Acorde {raiz}{cal}: {', '.join(notes_cde)}."
            txt_do = f"Acorde {_to_doremi(raiz)}{cal}: {', '.join(notes_doremi)}."
        return {
            "consulta": consulta,
            "answer": answer,
            "answer_text_cde": txt_cde,
            "answer_text_doremi": txt_do,
        }

    if op == "escala_notas":
        escala = consulta.get("escala") or {"raiz": "C", "tipo": "ionian"}
        raiz = escala["raiz"]
        tipo = escala["tipo"]
        ivs = _SCALE_INTERVALS.get(tipo, [0, 2, 4, 5, 7, 9, 11])
        root_pc = _KEY_PC[raiz]
        pcs = [(root_pc + iv) % 12 for iv in ivs]
        if len(ivs) == 7:
            notes_cde = _spell_heptatonic(raiz, ivs)
        else:
            notes_cde = _spell_pc_list(pcs, prefer_flat="b" in raiz)
        notes_doremi = [_to_doremi(n) for n in notes_cde]
        return {
            "consulta": consulta,
            "answer": {
                "pitch_classes": pcs,
                "notes_cde": notes_cde,
                "notes_doremi": notes_doremi,
                "distinct_letter_count": len({n[0] for n in notes_cde}),
            },
            "answer_text_cde": f"Escala {raiz} {tipo}: {', '.join(notes_cde)}.",
            "answer_text_doremi": f"Escala {_to_doremi(raiz)} {tipo}: {', '.join(notes_doremi)}.",
        }

    if op == "compatibilidad_acorde_escala":
        acorde = consulta.get("acorde") or {"raiz": "A", "calidad": "7b9", "bajo": None}
        escala = consulta.get("escala") or {"raiz": "A", "tipo": "diminished_hw"}
        c_root = _KEY_PC[acorde["raiz"]]
        s_root = _KEY_PC[escala["raiz"]]
        c_pcs = [(c_root + iv) % 12 for iv in _CHORD_INTERVALS.get(acorde["calidad"], [0, 4, 7])]
        s_pcs = [(s_root + iv) % 12 for iv in _SCALE_INTERVALS.get(escala["tipo"], [0, 2, 4, 5, 7, 9, 11])]
        missing = [pc for pc in c_pcs if pc not in set(s_pcs)]
        compatible = len(missing) == 0
        verdict = "es compatible" if compatible else "no es compatible"
        return {
            "consulta": consulta,
            "answer": {
                "compatible": compatible,
                "chord_pitch_classes": c_pcs,
                "scale_pitch_classes": s_pcs,
                "missing_pitch_classes": missing,
            },
            "answer_text_cde": f"{acorde['raiz']}{acorde['calidad']} sobre {escala['raiz']} {escala['tipo']}: {verdict}.",
            "answer_text_doremi": f"{_to_doremi(acorde['raiz'])}{acorde['calidad']} sobre {_to_doremi(escala['raiz'])} {escala['tipo']}: {verdict}.",
        }

    if op == "intervalo":
        n1 = consulta.get("nota_origen") or "C"
        n2 = consulta.get("nota_destino") or "G"
        semi = (_KEY_PC[n2] - _KEY_PC[n1]) % 12
        name_es, short = _INTERVAL_NAMES_ES[semi]
        return {
            "consulta": consulta,
            "answer": {
                "semitones": semi,
                "interval_name_es": name_es,
                "interval_short": short,
            },
            "answer_text_cde": f"Intervalo de {n1} a {n2}: {name_es} ({short}, {semi} semitonos).",
            "answer_text_doremi": f"Intervalo de {_to_doremi(n1)} a {_to_doremi(n2)}: {name_es} ({short}, {semi} semitonos).",
        }

    # posiciones_diapason
    target_note = consulta.get("nota_origen") or (consulta.get("acorde") or {}).get("raiz") or "D"
    target_pc = _KEY_PC.get(target_note, 2)
    positions: list[dict[str, int]] = []
    for course, open_m in sorted(spec["courses"].items(), reverse=True):
        for fret in range(0, min(15, spec["frets"] + 1)):
            if (open_m + fret) % 12 == target_pc:
                positions.append({"course": course, "fret": fret, "midi": open_m + fret})
    pos_str = ", ".join(f"C{p['course']}:T{p['fret']}" for p in positions[:8])
    return {
        "consulta": consulta,
        "answer": {"note": target_note, "tuning": tuning_name, "positions": positions},
        "answer_text_cde": f"Posiciones de {target_note} ({tuning_name}): {pos_str}.",
        "answer_text_doremi": f"Posiciones de {_to_doremi(target_note)} ({tuning_name}): {pos_str}.",
    }


def parse_theory_question_deterministic(question: str) -> dict[str, Any]:
    """Deterministic fallback parser mapping natural Spanish/English music questions to consulta.v1."""
    if HAS_REAL_ENGINE and hasattr(_me, "parse_theory_question_deterministic"):
        try:
            parsed = _me.parse_theory_question_deterministic(question)
            if isinstance(parsed, dict) and parsed.get("schema_version") == "consulta.v1":
                return parsed
        except Exception:
            pass

    q = question.strip()
    ql = q.lower()
    note_pat = re.compile(r"\b([A-G][#b]?)(m7b5|maj7|dim7|add9|7b9|m7|m6|aug|m|7|6)?\b")
    matches = note_pat.findall(q)

    base: dict[str, Any] = {
        "schema_version": "consulta.v1",
        "op": "acorde_notas",
        "acorde": None,
        "escala": None,
        "nota_origen": None,
        "nota_destino": None,
        "instrumento": "bass_4" if "bajo" in ql or "bass" in ql else "guitar_6",
        "afinacion": "bass_4_standard" if "bajo" in ql or "bass" in ql else "E_standard",
        "unresolved": [],
    }

    scale_map = {
        "ionian": "ionian", "jónica": "ionian", "jonica": "ionian", "mayor": "ionian",
        "dorian": "dorian", "dórica": "dorian", "dorica": "dorian",
        "phrygian": "phrygian", "frigia": "phrygian",
        "lydian": "lydian", "lidia": "lydian",
        "mixolydian": "mixolydian", "mixolidia": "mixolydian",
        "aeolian": "aeolian", "eólica": "aeolian", "eolica": "aeolian", "menor natural": "aeolian",
        "locrian": "locrian", "locria": "locrian",
        "melodic": "melodic_minor", "melódica": "melodic_minor",
        "harmonic": "harmonic_minor", "armónica": "harmonic_minor",
        "diminished_hw": "diminished_hw", "disminuida": "diminished_hw", "semi-tono": "diminished_hw",
        "pentatónica menor": "pentatonic_minor", "pentatonica menor": "pentatonic_minor",
        "pentatónica mayor": "pentatonic_major", "pentatonica mayor": "pentatonic_major",
    }
    detected_scale: str | None = None
    for kw, stype in scale_map.items():
        if kw in ql:
            detected_scale = stype
            break

    if "intervalo" in ql or "interval" in ql:
        base["op"] = "intervalo"
        base["nota_origen"] = matches[0][0] if len(matches) >= 1 else "D"
        base["nota_destino"] = matches[1][0] if len(matches) >= 2 else "F"
        return base

    if "diapas" in ql or "traste" in ql or "posici" in ql or "fretboard" in ql:
        base["op"] = "posiciones_diapason"
        base["nota_origen"] = matches[0][0] if matches else "D"
        return base

    if ("compatib" in ql or "sobre" in ql or "funciona" in ql) and detected_scale and matches:
        base["op"] = "compatibilidad_acorde_escala"
        root, qual = matches[0]
        base["acorde"] = {"raiz": root, "calidad": qual or "maj", "bajo": None}
        s_root = matches[1][0] if len(matches) >= 2 else root
        base["escala"] = {"raiz": s_root, "tipo": detected_scale}
        return base

    if "enarmon" in ql:
        base["op"] = "enarmonias"
        root, qual = matches[0] if matches else ("D", "m7")
        base["acorde"] = {"raiz": root, "calidad": qual or "m7", "bajo": None}
        return base

    if "escala" in ql or "scale" in ql or detected_scale:
        base["op"] = "escala_notas"
        root = matches[0][0] if matches else "C"
        base["escala"] = {"raiz": root, "tipo": detected_scale or "ionian"}
        return base

    # Default chord notes
    root, qual = matches[0] if matches else ("D", "m7")
    base["op"] = "acorde_notas"
    base["acorde"] = {"raiz": root, "calidad": qual or "maj", "bajo": None}
    return base


def verify_numeric_grounding(text: str, allowed_numbers: set[float | int]) -> bool:
    """Verify F3 coaching numbers via real `music_engine` if present, else local verifier."""
    if HAS_REAL_ENGINE and hasattr(_me, "verify_numeric_grounding"):
        try:
            return bool(_me.verify_numeric_grounding(text, allowed_numbers))
        except Exception:
            pass
    return verify_coaching_numbers(text, allowed_numbers)
