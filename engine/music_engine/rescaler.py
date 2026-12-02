"""Duration rescaler, cycle quantizer, cursor lookup, L2 template builder, plan.v1 resolver, and remix engine."""

from __future__ import annotations

import bisect
import math
import re
import unicodedata
from typing import Any

from .catalog import (
    PRESET_SLUGS,
    build_preset_routine_spec,
    get_template_by_ref,
    list_catalog_templates,
)
from .invariants import repair_routine, validate_invariants
from .mei_emitter import emit_mei_and_manifest
from .models import (
    ExerciseTemplateSpec,
    InstrumentSpec,
    ResolvedRoutine,
    RoundSpec,
    RoutineSpec,
    TechnicalProfileSpec,
)
from .theory import normalize_key_name


def rescale_phase_durations(
    rounds: list[dict[str, Any]],
    phase_budget_s: int,
) -> tuple[list[int], float, list[str]]:
    """Rescale phase round durations via linear lambda interpolation + largest-remainder quantization.

    Exact algorithm from contracts/ENGINE_ABI.md §2.4 (parity with dr-01 and dr-02):
    - Locked rounds keep their exact duration_s and are never dropped.
    - While sum(m_i) > remaining_budget, drop lowest-priority (highest priority number) unlocked round
      and record its id in coverage_debt.
    - lambda = (B - sum(m_i)) / (sum(d_i) - sum(m_i)) (0.0 if denominator == 0).
    - r_i = m_i + (d_i - m_i) * lambda; floor each and distribute B - sum(floor(r_i)) by largest
      fractional part (tie-break: smallest index).
    """
    if not rounds:
        return [], 0.0, []

    locked_entries: list[tuple[int, dict[str, Any]]] = []
    unlocked_entries: list[tuple[int, dict[str, Any]]] = []
    for idx, r in enumerate(rounds):
        if bool(r.get("locked", False)):
            locked_entries.append((idx, r))
        else:
            unlocked_entries.append((idx, r))

    locked_sum = sum(int(r["duration_s"]) for _, r in locked_entries)
    budget_free = max(0, int(phase_budget_s) - locked_sum)

    dropped_ids: list[str] = []
    active = list(unlocked_entries)

    # Drop lowest-priority (highest priority number, tie-break rightmost) unlocked rounds while sum(min_s) > budget_free
    while active and sum(int(r.get("min_s", 60)) for _, r in active) > budget_free:
        if len(active) == 1 and not locked_entries:
            # Must keep at least one round in phase; clamp its min_s to budget_free
            break
        drop_pos = max(
            range(len(active)),
            key=lambda pos: (int(active[pos][1].get("priority", 1)), pos),
        )
        _, dropped = active.pop(drop_pos)
        dropped_ids.append(str(dropped["id"]))

    lam = 0.0
    allocated_by_orig_idx: dict[int, int] = {
        idx: int(r["duration_s"]) for idx, r in locked_entries
    }

    if active:
        mins = [min(budget_free, int(r.get("min_s", 60))) for _, r in active]
        durs = [int(r["duration_s"]) for _, r in active]
        sum_m = sum(mins)
        sum_d = sum(durs)
        denom = sum_d - sum_m
        if denom == 0:
            lam = 0.0
            raw = [float(budget_free) / len(active)] * len(active)
        else:
            lam = (budget_free - sum_m) / float(denom)
            raw = [m + (d - m) * lam for m, d in zip(mins, durs)]

        floored = [math.floor(x) for x in raw]
        remainder = budget_free - sum(floored)
        fracs = [x - f for x, f in zip(raw, floored)]

        if remainder > 0:
            order = sorted(range(len(active)), key=lambda i: (-fracs[i], i))
            for i in order[:remainder]:
                floored[i] += 1
        elif remainder < 0:
            order = sorted(range(len(active)), key=lambda i: (fracs[i], -i))
            for i in order[: (-remainder)]:
                floored[i] = max(1, floored[i] - 1)

        for (orig_idx, _), dur_val in zip(active, floored):
            allocated_by_orig_idx[orig_idx] = int(dur_val)

    # Preserve original surviving order
    surviving_indices = sorted(allocated_by_orig_idx.keys())
    durations_out = [allocated_by_orig_idx[i] for i in surviving_indices]
    return durations_out, round(lam, 6), dropped_ids


def quantize_block_cycles(
    block_duration_s: float,
    countin_s: float,
    notes_per_cycle: int,
    bpm: int,
    subdiv: int,
) -> dict[str, Any]:
    """Quantize a stage block duration to exact integer exercise cycles per ENGINE_ABI.md §2.4."""
    if bpm <= 0 or subdiv <= 0 or notes_per_cycle <= 0:
        raise ValueError("bpm, subdiv, and notes_per_cycle must be positive")
    cycle_s = float(notes_per_cycle) * (60.0 / (float(bpm) * float(subdiv)))
    passes = max(1, math.floor((float(block_duration_s) - float(countin_s)) / cycle_s))
    actual_s = float(countin_s) + passes * cycle_s
    remainder_s = float(block_duration_s) - actual_s
    return {
        "cycle_s": round(cycle_s, 6),
        "passes": int(passes),
        "actual_s": round(actual_s, 6),
        "remainder_s": round(remainder_s, 6),
    }


def cursor_lookup(
    passes: list[dict[str, Any]],
    notes: list[dict[str, Any]],
    t_audible_s: float,
    manual_factor: float = 1.0,
) -> dict[str, Any]:
    """Real-time Verovio cursor lookup mirror matching ENGINE_ABI.md §5 & cursor_sync_mirror."""
    if not passes or not notes:
        raise ValueError("passes and notes must be non-empty")

    effective_t = float(t_audible_s) * float(manual_factor)
    starts = [float(p["t0_s"]) for p in passes]
    idx = bisect.bisect_right(starts, effective_t) - 1
    idx = max(0, min(len(passes) - 1, idx))
    cur_pass = passes[idx]

    q = max(0.0, (effective_t - float(cur_pass["t0_s"])) * float(cur_pass["bpm"]) / 60.0)
    note_qstamps = [float(n["qstamp"]) for n in notes]
    n_idx = bisect.bisect_right(note_qstamps, q + 1e-9) - 1
    n_idx = max(0, min(len(notes) - 1, n_idx))
    active_note = notes[n_idx]

    return {
        "pass_index": int(cur_pass["pass_index"]),
        "stage_label": str(cur_pass["stage_label"]),
        "bpm": int(cur_pass["bpm"]),
        "qstamp": round(q, 4),
        "active_note_id": str(active_note["note_id"]),
        "active_tab_note_id": str(active_note["tab_note_id"]),
    }


def _finalize_routine(
    routine: RoutineSpec,
    profile: TechnicalProfileSpec,
    repair: bool = True,
    *,
    preserve_user_durations: bool = False,
    protected_round_ids: set[str] | None = None,
) -> ResolvedRoutine:
    coverage_debt: list[str] = []
    working = routine
    if repair:
        working, coverage_debt = repair_routine(
            working,
            profile,
            preserve_user_durations=preserve_user_durations,
            protected_round_ids=protected_round_ids,
        )

    mei_xml, manifest, content_hash = emit_mei_and_manifest(working, profile)
    violations = validate_invariants(working, manifest, mei_xml, profile)
    return ResolvedRoutine(
        dsl=working.model_dump(),
        manifest=manifest,
        mei_xml=mei_xml,
        content_hash=content_hash,
        violations=violations,
        coverage_debt=coverage_debt,
    )


def _choose_preset_slug(
    constraints: dict[str, Any],
    profile: TechnicalProfileSpec,
    slug: str | None = None,
) -> str:
    if slug and slug in PRESET_SLUGS:
        return slug

    inst = constraints.get("instrument", profile.instrument)
    focus = list(constraints.get("focus", []))
    total_min = int(constraints.get("total_minutes", profile.minutes_per_day))

    if inst == "bass_4" or "bass_fundamentals" in focus:
        return "bajo-fundamentos-30"
    if profile.pain_restricted or constraints.get("tempo_profile") == "conservative":
        return "descarga-30"
    if "legato" in focus:
        return "legato-lab-30"
    if "sweep" in focus:
        return "sweep-ladder-30"
    if "string_skipping" in focus:
        return "saltos-30"
    if "alt_picking" in focus and total_min <= 25:
        return "express-20-pua"
    if total_min >= 45:
        return "tecnica-total-60"
    if total_min <= 15:
        return "express-15"
    return "express-20-pua"


def build_template_routine(
    constraints: dict[str, Any],
    profile: TechnicalProfileSpec,
    slug: str | None = None,
) -> ResolvedRoutine:
    """Build a fully validated L2 deterministic template routine from constraints and profile."""
    chosen_slug = _choose_preset_slug(constraints, profile, slug=slug)
    raw_key = str(constraints.get("key", "A"))
    key = normalize_key_name(raw_key)
    spec = build_preset_routine_spec(chosen_slug, profile, key=key)

    target_minutes = constraints.get("total_minutes")
    if target_minutes is not None:
        target_s = max(600, min(7200, int(target_minutes) * 60))
    else:
        target_s = spec.target_s

    level = constraints.get("level", profile.level)
    if level not in ("beginner", "intermediate", "advanced"):
        level = profile.level

    # Respect requested tuning / instrument if explicit
    inst_type = constraints.get("instrument")
    tuning_name = constraints.get("tuning")
    instrument = spec.instrument
    if inst_type or tuning_name:
        instrument = InstrumentSpec.from_tuning(
            inst_type or spec.instrument.type,
            tuning_name or (profile.tuning if (inst_type or spec.instrument.type) == profile.instrument else None),
        )
    elif chosen_slug != "bajo-fundamentos-30" and profile.instrument == "guitar_6":
        instrument = profile.instrument_spec()

    tempo_profile = constraints.get("tempo_profile", spec.tempo_profile)
    updated_rounds = []
    for r in spec.rounds:
        tp = r.tempo_profile
        hi = r.high_intensity
        if r.phase == "core" and tempo_profile in ("conservative", "standard", "challenge"):
            if tempo_profile == "conservative":
                tp = "conservative"
                hi = False
            elif tempo_profile == "challenge" and r.high_intensity:
                tp = "challenge"
        updated_rounds.append(r.model_copy(update={"key": key, "tempo_profile": tp, "high_intensity": hi}))

    updated_spec = spec.model_copy(
        update={
            "target_s": target_s,
            "key": key,
            "level": level,
            "instrument": instrument,
            "tempo_profile": tempo_profile if tempo_profile in ("steady", "conservative", "standard", "challenge") else spec.tempo_profile,
            "rounds": updated_rounds,
        }
    )
    return _finalize_routine(updated_spec, profile, repair=True)


def _round_from_candidate(
    tpl: ExerciseTemplateSpec,
    slot: int,
    phase: str,
    duration_s: int,
    tempo_profile: str,
    key: str,
    weight: int = 3,
    label_override: str | None = None,
) -> RoundSpec:
    params = dict(tpl.theory_spec)
    subdiv = int(params.get("subdiv", 4))
    if subdiv not in (2, 3, 4, 6):
        subdiv = 4
    hi = bool(tpl.high_load) and phase == "core" and tempo_profile in ("standard", "challenge")
    return RoundSpec(
        round_id=f"r{slot:02d}",
        slot=slot,
        phase=phase,
        label=(label_override or tpl.label)[:60],
        technique=tpl.technique,
        template_ref=tpl.template_ref,
        exercise_id=tpl.id,
        duration_s=duration_s,
        min_s=int(params.get("min_s", 60)),
        priority=max(1, 6 - weight),
        tempo_profile=tempo_profile,  # type: ignore[arg-type]
        key=normalize_key_name(key),
        subdiv=subdiv,  # type: ignore[arg-type]
        meter_count=int(params.get("meter_count", 4)),  # type: ignore[arg-type]
        meter_unit=int(params.get("meter_unit", 4)),  # type: ignore[arg-type]
        locked=False,
        high_intensity=hi,
        primary_hand=tpl.primary_hand,
        license=tpl.license,
        weight=weight,
        params=params,
    )


def resolve_plan_v1(
    plan: dict[str, Any],
    candidates_by_handle: dict[str, ExerciseTemplateSpec],
    profile: TechnicalProfileSpec,
    base_routine: RoutineSpec | None = None,
) -> ResolvedRoutine:
    """Resolve a structured plan.v1 JSON payload (generate / edit / import) into a verified ResolvedRoutine."""
    intent = str(plan.get("intent", "generate"))
    constraints = dict(plan.get("constraints", {}))
    total_minutes = int(constraints.get("total_minutes", profile.minutes_per_day))
    target_s = max(600, min(7200, total_minutes * 60))
    level = str(constraints.get("level", profile.level))
    if level not in ("beginner", "intermediate", "advanced"):
        level = profile.level
    focus = list(constraints.get("focus", ["scales_3nps"]))
    key = normalize_key_name(str(constraints.get("key", "A")))
    instrument = profile.instrument_spec()

    catalog = list_catalog_templates()

    def _fallback_tpl_for_phase(phase: str) -> ExerciseTemplateSpec:
        for t in catalog:
            if t.phase_default == phase and t.instrument == instrument.type:
                return t
        return catalog[0]

    if intent == "edit":
        if base_routine is None:
            base_resolved = build_template_routine(constraints, profile)
            working = RoutineSpec.model_validate(base_resolved.dsl)
        else:
            working = base_routine.model_copy(deep=True)

        rounds = list(working.rounds)
        for op_obj in plan.get("ops", []):
            op = op_obj.get("op")
            slot = op_obj.get("slot")
            target_slot = op_obj.get("target_slot")
            handle = op_obj.get("candidate")
            tpl = candidates_by_handle.get(handle) if handle else None

            if op == "set_total" and op_obj.get("total_minutes") is not None:
                working = working.model_copy(
                    update={"target_s": max(600, min(7200, int(op_obj["total_minutes"]) * 60))}
                )
            elif op == "set_key" and op_obj.get("key"):
                new_key = normalize_key_name(str(op_obj["key"]))
                working = working.model_copy(update={"key": new_key})
                rounds = [
                    r if r.locked else r.model_copy(update={"key": new_key})
                    for r in rounds
                ]
            elif op == "set_tempo_profile" and op_obj.get("tempo_profile"):
                tp = str(op_obj["tempo_profile"])
                if slot is not None:
                    rounds = [
                        r.model_copy(update={"tempo_profile": tp, "high_intensity": tp in ("standard", "challenge") and r.phase == "core"})
                        if (r.slot == slot and not r.locked)
                        else r
                        for r in rounds
                    ]
                else:
                    working = working.model_copy(update={"tempo_profile": tp})
                    rounds = [
                        r.model_copy(update={"tempo_profile": tp, "high_intensity": tp in ("standard", "challenge")})
                        if (r.phase == "core" and not r.locked)
                        else r
                        for r in rounds
                    ]
            elif op == "replace" and slot is not None and tpl is not None:
                new_rounds = []
                for r in rounds:
                    if r.slot == slot and not r.locked:
                        tp = op_obj.get("tempo_profile") or r.tempo_profile
                        w = int(op_obj.get("weight") or r.weight)
                        new_rounds.append(
                            _round_from_candidate(
                                tpl,
                                slot=r.slot,
                                phase=op_obj.get("phase") or r.phase,
                                duration_s=r.duration_s,
                                tempo_profile=tp,
                                key=op_obj.get("key") or r.key,
                                weight=w,
                            )
                        )
                    else:
                        new_rounds.append(r)
                rounds = new_rounds
            elif op == "insert" and tpl is not None and len(rounds) < 14:
                phase = op_obj.get("phase") or tpl.phase_default
                tp = op_obj.get("tempo_profile") or ("steady" if phase in ("warmup", "cooldown") else "standard")
                w = int(op_obj.get("weight") or 3)
                new_r = _round_from_candidate(
                    tpl,
                    slot=len(rounds) + 1,
                    phase=phase,
                    duration_s=180,
                    tempo_profile=tp,
                    key=op_obj.get("key") or working.key,
                    weight=w,
                )
                insert_at = len(rounds)
                if slot is not None:
                    insert_at = max(0, min(len(rounds), int(slot) - 1))
                else:
                    # Insert at end of matching phase
                    phase_indices = [i for i, rr in enumerate(rounds) if rr.phase == phase]
                    if phase_indices:
                        insert_at = phase_indices[-1] + 1
                rounds.insert(insert_at, new_r)
            elif op == "remove" and slot is not None:
                rounds = [r for r in rounds if not (r.slot == slot and not r.locked)]
            elif op == "move" and slot is not None and target_slot is not None:
                src_idx = next((i for i, r in enumerate(rounds) if r.slot == slot), None)
                if src_idx is not None and not rounds[src_idx].locked:
                    item = rounds.pop(src_idx)
                    dst_idx = max(0, min(len(rounds), int(target_slot) - 1))
                    rounds.insert(dst_idx, item)

        working = working.model_copy(update={"version": working.version + 1, "rounds": rounds})
        return _finalize_routine(working, profile, repair=True)

    # intent == "generate" or "import"
    plan_rounds = sorted(plan.get("rounds", []), key=lambda x: int(x.get("slot", 99)))
    if not plan_rounds:
        return build_template_routine(constraints, profile)

    # Calculate per-phase weighted initial durations before repair_routine
    phase_budgets = {
        "warmup": max(120, int(round(target_s * 0.22))),
        "core": max(300, int(round(target_s * 0.68))),
        "cooldown": max(60, int(round(target_s * 0.10))),
    }
    phase_weights: dict[str, int] = {"warmup": 0, "core": 0, "cooldown": 0}
    for pr in plan_rounds:
        ph = str(pr.get("phase", "core"))
        if ph in phase_weights:
            phase_weights[ph] += max(1, int(pr.get("weight", 3)))

    built_rounds: list[RoundSpec] = []
    for idx, pr in enumerate(plan_rounds):
        ph = str(pr.get("phase", "core"))
        if ph not in phase_budgets:
            ph = "core"
        handle = pr.get("candidate")
        tpl = candidates_by_handle.get(handle) if handle else _fallback_tpl_for_phase(ph)
        if tpl is None:
            tpl = _fallback_tpl_for_phase(ph)
        w = max(1, int(pr.get("weight", 3)))
        pw = max(1, phase_weights[ph])
        est_dur = max(60, int(round(phase_budgets[ph] * (w / pw))))
        tp = str(pr.get("tempo_profile", "steady" if ph in ("warmup", "cooldown") else "standard"))
        r_key = str(pr.get("key", "auto"))
        if r_key == "auto":
            r_key = key
        built_rounds.append(
            _round_from_candidate(
                tpl,
                slot=idx + 1,
                phase=ph,
                duration_s=est_dur,
                tempo_profile=tp,
                key=r_key,
                weight=w,
                label_override=pr.get("label") if handle is None else None,
            )
        )

    # Ensure I6 focus coherence for generated focus routines
    core_techs = [r.technique for r in built_rounds if r.phase == "core"]
    distinct_core = set(core_techs)
    routine_kind = "total" if len(distinct_core) >= 5 else "focus"
    if routine_kind == "focus":
        # Pick focus from constraints if present in core, else dominant core technique
        matching_focus = [f for f in focus if f in distinct_core]
        if not matching_focus and core_techs:
            matching_focus = [core_techs[0]]
        focus = matching_focus

    title_prefix = "Rutina importada" if intent == "import" else "Rutina personalizada"
    spec = RoutineSpec(
        title=f"{title_prefix} {total_minutes} min ({key})",
        routine_kind=routine_kind,  # type: ignore[arg-type]
        focus_techniques=focus,
        instrument=instrument,
        target_s=target_s,
        key=key,
        level=level,  # type: ignore[arg-type]
        tempo_profile="conservative" if profile.pain_restricted else "standard",
        rounds=built_rounds,
    )
    return _finalize_routine(spec, profile, repair=True)


_VALID_PHASES = ("warmup", "core", "cooldown")
_VALID_TEMPO_PROFILES = ("steady", "conservative", "standard", "challenge")
_LABEL_SAFE_RE = re.compile(r"[^A-Za-z0-9ÁÉÍÓÚáéíóúÑñÜü .,:/()\-+#]")


def _sanitize_round_label(raw_label: str) -> str:
    """Sanitize a user-supplied round label to <=60 chars matching catalog/SQL safety rules."""
    cleaned = unicodedata.normalize("NFKC", raw_label)
    cleaned = _LABEL_SAFE_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        raise ValueError("El nombre del round no puede estar vacío.")
    return cleaned[:60].rstrip()


def _resolve_catalog_template(
    exercise_key: Any,
    catalog_by_id: dict[str, Any],
) -> ExerciseTemplateSpec:
    """Resolve an exercise template by DB UUID, template_ref, or template_id."""
    key_str = str(exercise_key).strip()
    raw_tpl = catalog_by_id.get(key_str)
    if raw_tpl is None:
        for cand in catalog_by_id.values():
            cand_ref = cand.template_ref if isinstance(cand, ExerciseTemplateSpec) else cand.get("template_ref")
            cand_id = cand.template_id if isinstance(cand, ExerciseTemplateSpec) else cand.get("template_id")
            if key_str in (cand_ref, cand_id):
                raw_tpl = cand
                break
    if raw_tpl is None:
        raw_tpl = get_template_by_ref(key_str)
    if raw_tpl is None:
        raw_tpl = get_template_by_ref(f"{key_str}@1")
    if raw_tpl is None:
        raise ValueError(f"No se encontró el ejercicio {key_str!r} en el catálogo.")
    return (
        raw_tpl
        if isinstance(raw_tpl, ExerciseTemplateSpec)
        else ExerciseTemplateSpec.model_validate(raw_tpl)
    )


def _reindex_rounds(rounds: list[RoundSpec]) -> list[RoundSpec]:
    return [
        r.model_copy(update={"slot": i + 1, "round_id": f"r{i + 1:02d}"})
        for i, r in enumerate(rounds)
    ]


def _insert_into_phase_block(
    rounds: list[RoundSpec],
    new_round: RoundSpec,
    target_phase: str,
    insert_after_slot: int | None = None,
) -> list[RoundSpec]:
    """Insert a round cleanly inside target_phase preserving WU+ -> CORE+ -> CD+ ordering."""
    phase_rank = {"warmup": 0, "core": 1, "cooldown": 2}
    target_rank = phase_rank[target_phase]
    phase_indices = [i for i, r in enumerate(rounds) if r.phase == target_phase]

    if insert_after_slot is not None:
        anchor_idx = next((i for i, r in enumerate(rounds) if r.slot == int(insert_after_slot)), None)
        if anchor_idx is not None:
            anchor_phase = rounds[anchor_idx].phase
            if anchor_phase == target_phase:
                out = list(rounds)
                out.insert(anchor_idx + 1, new_round)
                return out
            if phase_rank.get(anchor_phase, 1) < target_rank and phase_indices:
                out = list(rounds)
                out.insert(phase_indices[0], new_round)
                return out

    out = list(rounds)
    if phase_indices:
        out.insert(phase_indices[-1] + 1, new_round)
    else:
        insert_pos = next(
            (i for i, r in enumerate(out) if phase_rank.get(r.phase, 1) > target_rank),
            len(out),
        )
        out.insert(insert_pos, new_round)
    return out


def apply_remix(
    routine: RoutineSpec,
    remix_req: dict[str, Any],
    profile: TechnicalProfileSpec,
    catalog_by_id: dict[str, Any],
) -> ResolvedRoutine:
    """Apply synchronous deterministic remix operations (rescale, transpose, swap_round,
    tempo_profile, tuning, toggle_lock, reorder, fork, add_round, edit_round, remove_round)
    and revalidate I1-I15."""
    op = str(remix_req.get("operation", "")).strip()
    working = routine.model_copy(deep=True)
    rounds = list(working.rounds)
    preserve_user_durations = False
    protected_round_ids: set[str] | None = None

    if op == "rescale":
        target_min = remix_req.get("target_minutes")
        if target_min is None:
            raise ValueError("rescale requires target_minutes")
        target_s = max(600, min(7200, int(target_min) * 60))
        working = working.model_copy(update={"target_s": target_s})

    elif op == "transpose":
        new_key_raw = remix_req.get("key")
        if not new_key_raw:
            raise ValueError("transpose requires key")
        new_key = normalize_key_name(str(new_key_raw))
        working = working.model_copy(update={"key": new_key})
        rounds = [
            r if r.locked else r.model_copy(update={"key": new_key})
            for r in rounds
        ]
        working = working.model_copy(update={"rounds": rounds})

    elif op == "swap_round":
        slot = remix_req.get("slot")
        ex_key = remix_req.get("exercise_id")
        if slot is None or ex_key is None:
            raise ValueError("swap_round requires slot and exercise_id")
        tpl = _resolve_catalog_template(ex_key, catalog_by_id)
        new_rounds: list[RoundSpec] = []
        for r in rounds:
            if r.slot == int(slot) and not r.locked:
                new_rounds.append(
                    _round_from_candidate(
                        tpl,
                        slot=r.slot,
                        phase=r.phase,
                        duration_s=r.duration_s,
                        tempo_profile=r.tempo_profile,
                        key=r.key,
                        weight=r.weight,
                    )
                )
            else:
                new_rounds.append(r)
        working = working.model_copy(update={"rounds": new_rounds})

    elif op == "tempo_profile":
        tp = remix_req.get("tempo_profile")
        if tp not in _VALID_TEMPO_PROFILES:
            raise ValueError(f"Unsupported tempo_profile: {tp!r}")
        slot = remix_req.get("slot")
        new_rounds = []
        for r in rounds:
            if r.locked:
                new_rounds.append(r)
            elif slot is not None:
                if r.slot == int(slot) and r.phase == "core":
                    new_rounds.append(
                        r.model_copy(
                            update={
                                "tempo_profile": tp,
                                "high_intensity": tp in ("standard", "challenge"),
                            }
                        )
                    )
                else:
                    new_rounds.append(r)
            else:
                if r.phase == "core":
                    new_rounds.append(
                        r.model_copy(
                            update={
                                "tempo_profile": tp,
                                "high_intensity": tp in ("standard", "challenge"),
                            }
                        )
                    )
                else:
                    new_rounds.append(r)
        working = working.model_copy(update={"tempo_profile": tp, "rounds": new_rounds})

    elif op == "tuning":
        tuning_name = remix_req.get("tuning")
        if not tuning_name:
            raise ValueError("tuning operation requires tuning")
        inst_type = "bass_4" if tuning_name == "bass_4_standard" else "guitar_6"
        new_inst = InstrumentSpec.from_tuning(inst_type, str(tuning_name))
        working = working.model_copy(update={"instrument": new_inst})

    elif op == "toggle_lock":
        slot = remix_req.get("slot")
        if slot is None:
            raise ValueError("toggle_lock requires slot")
        rounds = [
            r.model_copy(update={"locked": not r.locked}) if r.slot == int(slot) else r
            for r in rounds
        ]
        working = working.model_copy(update={"rounds": rounds})

    elif op == "reorder":
        slot = remix_req.get("slot")
        target_slot = remix_req.get("target_slot")
        if slot is None or target_slot is None:
            raise ValueError("reorder requires slot and target_slot")
        src_idx = next((i for i, r in enumerate(rounds) if r.slot == int(slot)), None)
        dst_idx = next((i for i, r in enumerate(rounds) if r.slot == int(target_slot)), None)
        if src_idx is not None and dst_idx is not None:
            src_r = rounds[src_idx]
            dst_r = rounds[dst_idx]
            if not src_r.locked and not dst_r.locked and src_r.phase == dst_r.phase:
                moved = rounds.pop(src_idx)
                rounds.insert(dst_idx, moved)
                working = working.model_copy(update={"rounds": _reindex_rounds(rounds)})

    elif op == "fork":
        parent_ref = f"{working.slug or working.title}@{working.version}"
        new_title = remix_req.get("title") or f"{working.title} (Fork)"
        working = working.model_copy(
            update={
                "title": str(new_title)[:120],
                "version": working.version + 1,
                "fork_of": parent_ref,
                "slug": None,
            }
        )

    elif op == "add_round":
        if len(rounds) >= 14:
            raise ValueError("La rutina alcanzó el máximo permitido de 14 rounds.")
        phase = str(remix_req.get("phase") or "").strip()
        if phase not in _VALID_PHASES:
            raise ValueError("Elegí una fase válida: warmup, core o cooldown.")
        ex_key = remix_req.get("exercise_id")
        if not ex_key:
            raise ValueError("Elegí un ejercicio del catálogo para agregar el round.")
        tpl = _resolve_catalog_template(ex_key, catalog_by_id)

        raw_dur = remix_req.get("duration_s")
        duration_s = 180 if raw_dur is None else int(raw_dur)
        if not (60 <= duration_s <= 900):
            raise ValueError("La duración del round debe estar entre 60 y 900 segundos.")

        raw_tp = remix_req.get("tempo_profile")
        if raw_tp is None:
            tp = "steady" if phase in ("warmup", "cooldown") else working.tempo_profile
        else:
            tp = str(raw_tp)
            if tp not in _VALID_TEMPO_PROFILES:
                raise ValueError(f"Perfil de tempo inválido: {tp!r}.")

        raw_key = remix_req.get("key")
        rnd_key = normalize_key_name(str(raw_key)) if raw_key else working.key

        raw_label = remix_req.get("label")
        label_override = _sanitize_round_label(str(raw_label)) if raw_label is not None and str(raw_label).strip() else None

        new_round = _round_from_candidate(
            tpl,
            slot=len(rounds) + 1,
            phase=phase,
            duration_s=duration_s,
            tempo_profile=tp,
            key=rnd_key,
            weight=4,
            label_override=label_override,
        ).model_copy(update={"round_id": "r99", "priority": 0})

        insert_after = remix_req.get("insert_after_slot")
        inserted = _insert_into_phase_block(
            rounds,
            new_round,
            target_phase=phase,
            insert_after_slot=int(insert_after) if insert_after is not None else None,
        )
        reindexed = _reindex_rounds(inserted)
        # Track the new round's assigned round_id so repair_routine never drops it
        new_pos = next(i for i, r in enumerate(inserted) if r.round_id == "r99")
        protected_round_ids = {reindexed[new_pos].round_id}
        new_target_s = max(600, min(7200, sum(r.duration_s for r in reindexed)))
        working = working.model_copy(update={"target_s": new_target_s, "rounds": reindexed})
        preserve_user_durations = True

    elif op == "edit_round":
        slot = remix_req.get("slot")
        if slot is None:
            raise ValueError("Indicá la posición del round que querés editar.")
        idx = next((i for i, r in enumerate(rounds) if r.slot == int(slot)), None)
        if idx is None:
            raise ValueError(f"No se encontró el round en la posición {slot}.")
        target = rounds[idx]
        if target.locked:
            raise ValueError("El round está bloqueado; desbloquealo antes de editarlo.")

        new_phase = target.phase
        if remix_req.get("phase") is not None:
            cand_phase = str(remix_req["phase"]).strip()
            if cand_phase not in _VALID_PHASES:
                raise ValueError("Elegí una fase válida: warmup, core o cooldown.")
            if cand_phase != target.phase:
                same_phase_count = sum(1 for r in rounds if r.phase == target.phase)
                if same_phase_count <= 1:
                    raise ValueError(
                        "Cada rutina necesita al menos un round de entrada en calor, núcleo y calma."
                    )
            new_phase = cand_phase

        new_duration_s = target.duration_s
        if remix_req.get("duration_s") is not None:
            new_duration_s = int(remix_req["duration_s"])
            if not (60 <= new_duration_s <= 900):
                raise ValueError("La duración del round debe estar entre 60 y 900 segundos.")

        new_key = target.key
        if remix_req.get("key") is not None and str(remix_req["key"]).strip():
            new_key = normalize_key_name(str(remix_req["key"]))

        new_tp = target.tempo_profile
        if remix_req.get("tempo_profile") is not None:
            cand_tp = str(remix_req["tempo_profile"]).strip()
            if cand_tp not in _VALID_TEMPO_PROFILES:
                raise ValueError(f"Perfil de tempo inválido: {cand_tp!r}.")
            new_tp = cand_tp  # type: ignore[assignment]
        elif new_phase != target.phase:
            new_tp = "steady" if new_phase in ("warmup", "cooldown") else "standard"

        explicit_label = (
            _sanitize_round_label(str(remix_req["label"]))
            if remix_req.get("label") is not None
            else None
        )

        if remix_req.get("exercise_id") is not None and str(remix_req["exercise_id"]).strip():
            tpl = _resolve_catalog_template(remix_req["exercise_id"], catalog_by_id)
            edited = _round_from_candidate(
                tpl,
                slot=target.slot,
                phase=new_phase,
                duration_s=new_duration_s,
                tempo_profile=new_tp,
                key=new_key,
                weight=target.weight,
                label_override=explicit_label,
            ).model_copy(update={"round_id": "r99", "priority": 0})
        else:
            edited = target.model_copy(
                update={
                    "round_id": "r99",
                    "phase": new_phase,
                    "duration_s": new_duration_s,
                    "key": new_key,
                    "tempo_profile": new_tp,
                    "high_intensity": (new_phase == "core") and (new_tp in ("standard", "challenge")),
                    "label": explicit_label if explicit_label is not None else target.label,
                    "priority": 0,
                }
            )

        remaining = [r for i, r in enumerate(rounds) if i != idx]
        if new_phase != target.phase:
            updated_list = _insert_into_phase_block(remaining, edited, target_phase=new_phase)
        else:
            updated_list = list(rounds)
            updated_list[idx] = edited

        reindexed = _reindex_rounds(updated_list)
        edited_pos = next(i for i, r in enumerate(updated_list) if r.round_id == "r99")
        protected_round_ids = {reindexed[edited_pos].round_id}
        new_target_s = max(600, min(7200, sum(r.duration_s for r in reindexed)))
        working = working.model_copy(update={"target_s": new_target_s, "rounds": reindexed})
        preserve_user_durations = True

    elif op == "remove_round":
        slot = remix_req.get("slot")
        if slot is None:
            raise ValueError("Indicá la posición del round que querés eliminar.")
        idx = next((i for i, r in enumerate(rounds) if r.slot == int(slot)), None)
        if idx is None:
            raise ValueError(f"No se encontró el round en la posición {slot}.")
        target = rounds[idx]
        if target.locked:
            raise ValueError("El round está bloqueado; desbloquealo antes de eliminarlo.")
        same_phase_count = sum(1 for r in rounds if r.phase == target.phase)
        if same_phase_count <= 1:
            raise ValueError(
                "Cada rutina necesita al menos un round de entrada en calor, núcleo y calma."
            )
        remaining = _reindex_rounds([r for i, r in enumerate(rounds) if i != idx])
        new_target_s = max(600, min(7200, sum(r.duration_s for r in remaining)))
        working = working.model_copy(update={"target_s": new_target_s, "rounds": remaining})
        preserve_user_durations = True

    else:
        raise ValueError(f"Unsupported remix operation: {op!r}")

    return _finalize_routine(
        working,
        profile,
        repair=True,
        preserve_user_durations=preserve_user_durations,
        protected_round_ids=protected_round_ids,
    )
