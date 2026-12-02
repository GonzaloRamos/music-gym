"""Canonical MEI 5.1 XML emitter, manifest.v1 projector, SHA-256 content hasher, and I13-I15 validator."""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from typing import Any
from xml.sax.saxutils import escape as xml_escape

import defusedxml.ElementTree as DefusedET

from .fretboard import bpm_from_nps, nps_from_bpm
from .generators import GeneratedExercise, generate_exercise
from .models import (
    ENGINE_VERSION,
    InstrumentSpec,
    InvariantViolation,
    PHASE_LABELS_ES,
    PHASE_XML_IDS,
    RoundSpec,
    RoutineSpec,
    TEMPO_PROFILES,
    TechnicalProfileSpec,
)
from .theory import (
    mei_pitch_to_midi,
    midi_to_mei_pitch,
    normalize_key_name,
)

MEI_NS = "http://www.music-encoding.org/ns/mei"
XML_ID_ATTR = "{http://www.w3.org/XML/1998/namespace}id"

_ALTID_RE = re.compile(
    r'(<altId\s+type="content_hash">)(.*?)(</altId>)',
    flags=re.DOTALL,
)

_FORBIDDEN_MEI_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("<!DOCTYPE", re.compile(r"<!DOCTYPE\b", re.IGNORECASE)),
    ("<!ENTITY", re.compile(r"<!ENTITY\b", re.IGNORECASE)),
    ("<svg", re.compile(r"<\s*(?:[a-zA-Z0-9_]+:)?svg\b", re.IGNORECASE)),
    ("<fig", re.compile(r"<\s*(?:[a-zA-Z0-9_]+:)?fig\b", re.IGNORECASE)),
    ("<graphic", re.compile(r"<\s*(?:[a-zA-Z0-9_]+:)?graphic\b", re.IGNORECASE)),
    ("<symbolTable", re.compile(r"<\s*(?:[a-zA-Z0-9_]+:)?symbolTable\b", re.IGNORECASE)),
)

_STANDARD_TUNING_MAPS: dict[str, dict[int, int]] = {
    "guitar.standard": {1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 40},
    "guitar.drop.D": {1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 38},
    "bass.standard": {1: 43, 2: 38, 3: 33, 4: 28},
}

_MAX_MEI_BYTES = 10 * 1024 * 1024  # 10 MB safety cap


def compute_mei_content_hash(mei_xml: str) -> str:
    """Compute canonical SHA-256 content hash of MEI 5.1 XML per ENGINE_ABI.md §4.

    1. Normalize string to Unicode NFC.
    2. Replace inner text of <altId type="content_hash">...</altId> with empty string.
    3. Return "sha256:" + sha256(utf8).hexdigest().
    """
    nfc = unicodedata.normalize("NFC", mei_xml)
    empty = _ALTID_RE.sub(r"\1\3", nfc, count=1)
    digest = hashlib.sha256(empty.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def _inject_content_hash(mei_xml: str) -> tuple[str, str]:
    nfc = unicodedata.normalize("NFC", mei_xml)
    content_hash = compute_mei_content_hash(nfc)
    final_xml = _ALTID_RE.sub(rf"\g<1>{content_hash}\g<3>", nfc, count=1)
    return final_xml, content_hash


def _render_tuning_xml(instrument: InstrumentSpec) -> str:
    if instrument.type == "guitar_6" and instrument.tuning_name == "E_standard":
        return '<tuning tuning.standard="guitar.standard"/>'
    if instrument.type == "guitar_6" and instrument.tuning_name == "drop_D":
        return '<tuning tuning.standard="guitar.drop.D"/>'
    tmap = instrument.tuning_map()
    courses_xml: list[str] = []
    for course in sorted(tmap.keys()):
        pname, octv, acc = midi_to_mei_pitch(tmap[course], prefer_flat=True)
        acc_attr = f' accid="{acc}"' if acc else ""
        courses_xml.append(f'<course n="{course}" pname="{pname}" oct="{octv}"{acc_attr}/>')
    return f"<tuning>{''.join(courses_xml)}</tuning>"


def _render_staff_defs(instrument: InstrumentSpec) -> tuple[str, str]:
    if instrument.type == "bass_4":
        s1 = '<staffDef n="1" lines="5" clef.shape="F" clef.line="4" clef.dis="8" clef.dis.place="below"/>'
        s2 = f'<staffDef n="2" lines="4" notationtype="tab.guitar">{_render_tuning_xml(instrument)}</staffDef>'
    else:
        s1 = '<staffDef n="1" lines="5" clef.shape="G" clef.line="2" clef.dis="8" clef.dis.place="below"/>'
        s2 = f'<staffDef n="2" lines="6" notationtype="tab.guitar">{_render_tuning_xml(instrument)}</staffDef>'
    return s1, s2


def _mei_dur_for_subdiv(subdiv: int) -> str:
    return {2: "8", 3: "8", 4: "16", 6: "16"}[subdiv]


def _resolve_stage_schedule(
    rnd: RoundSpec,
    exercise: GeneratedExercise,
    profile: TechnicalProfileSpec,
) -> list[dict[str, Any]]:
    """Compute deterministic tempo ladder stages & integer pass counts for one round."""
    prof = TEMPO_PROFILES.get(rnd.tempo_profile, TEMPO_PROFILES["standard"])
    if rnd.tempo_profile == "steady" and rnd.phase == "cooldown":
        ratios = list(prof["cooldown_ratios"])
    else:
        ratios = list(prof["ratios"])
    splits = list(prof["split"])
    labels = list(prof["labels"])

    # Honor explicit overrides if provided in params (e.g. testing/custom fixtures)
    if "override_ratios" in rnd.params:
        ratios = [float(x) for x in rnd.params["override_ratios"]]
    if "override_splits" in rnd.params:
        splits = [float(x) for x in rnd.params["override_splits"]]
    if "override_labels" in rnd.params:
        labels = [str(x) for x in rnd.params["override_labels"]]

    # Enforce I4 phase caps on ratios
    if rnd.phase == "warmup":
        ratios = [min(0.65, r) for r in ratios]
    elif rnd.phase == "cooldown":
        ratios = [min(0.60, r) for r in ratios]

    clean_nps = rnd.clean_nps_override if rnd.clean_nps_override is not None else profile.clean_nps_for(rnd.technique)
    clean_nps = max(1.0, min(18.0, float(clean_nps)))

    bpms: list[int] = []
    override_bpms = rnd.params.get("override_bpms")
    for idx, ratio in enumerate(ratios):
        if override_bpms and idx < len(override_bpms):
            bpm = int(override_bpms[idx])
        else:
            bpm = bpm_from_nps(clean_nps, ratio, exercise.subdiv)
            bpm = max(30, min(300, bpm))
            # Respect human 20 NPS cap (I10)
            while nps_from_bpm(bpm, exercise.subdiv) > 20.0 and bpm > 30:
                bpm -= 1
            # Ensure integer rounding never causes a jump > 1.20x over previous stage (I4)
            if bpms:
                max_next = math.floor(bpms[-1] * 1.20)
                if bpm > max_next:
                    bpm = max(bpms[-1], max_next)
        bpms.append(bpm)

    # Recompute effective ratios relative to clean_nps if clamped, keeping original declared stage_ratio <= 1.05
    stages: list[dict[str, Any]] = []
    target_round_s = float(rnd.duration_s)
    beats = exercise.beats_per_pass

    for idx, (ratio, split, label, bpm) in enumerate(zip(ratios, splits, labels, bpms)):
        pass_s = beats * 60.0 / bpm
        stage_budget_s = target_round_s * split
        if ratio > 1.00:
            # I4 overspeed cap: overspeed stage must stay <= 25% of round duration
            max_overspeed_passes = max(1, math.floor((target_round_s * 0.25) / pass_s))
            passes = min(max_overspeed_passes, max(1, int(round(stage_budget_s / pass_s))))
        else:
            passes = max(1, int(round(stage_budget_s / pass_s)))
        stages.append(
            {
                "stage_id": f"{rnd.round_id}-t{idx + 1}",
                "stage_label": label,
                "stage_ratio": round(min(1.05, max(0.30, ratio)), 4),
                "bpm": bpm,
                "nps": nps_from_bpm(bpm, exercise.subdiv),
                "passes": passes,
                "pass_s": pass_s,
            }
        )

    # Fine-tune non-overspeed stage pass count so quantization stays tight & never undercuts WU/CD minimums
    if not override_bpms and len(stages) >= 1:
        adj_idx = 0
        for i in range(len(stages) - 1, -1, -1):
            if stages[i]["stage_ratio"] <= 1.0:
                adj_idx = i
                break
        current_total = sum(s["passes"] * s["pass_s"] for s in stages)
        diff = target_round_s - current_total
        step_s = stages[adj_idx]["pass_s"]
        if abs(diff) > step_s * 0.5:
            delta_passes = int(round(diff / step_s))
            stages[adj_idx]["passes"] = max(1, stages[adj_idx]["passes"] + delta_passes)
        # Ensure cooldown (>=60s) and warmup (>=120s) never dip slightly below hard I2 floors due to pass rounding
        min_floor = 60.0 if (rnd.phase == "cooldown" and target_round_s >= 60.0) else (
            120.0 if (rnd.phase == "warmup" and target_round_s >= 120.0) else 0.0
        )
        if min_floor > 0.0:
            while sum(s["passes"] * s["pass_s"] for s in stages) < min_floor - 1e-6:
                stages[adj_idx]["passes"] += 1

    return stages


def emit_mei_and_manifest(
    routine: RoutineSpec,
    profile: TechnicalProfileSpec,
) -> tuple[str, dict[str, Any], str]:
    """Emit canonical MEI 5.1 XML, manifest.v1 JSON dict, and SHA-256 content_hash."""
    instrument = routine.instrument
    s1_def, s2_def = _render_staff_defs(instrument)

    # Group rounds by phase in document order (preserving routine.rounds order for validation/emission)
    # Build per-phase buckets while preserving phase sequence as authored in routine.rounds
    phase_groups: list[tuple[str, list[RoundSpec]]] = []
    for rnd in routine.rounds:
        if not phase_groups or phase_groups[-1][0] != rnd.phase:
            phase_groups.append((rnd.phase, [rnd]))
        else:
            phase_groups[-1][1].append(rnd)

    phase_mdivs_xml: list[str] = []
    manifest_rounds: list[dict[str, Any]] = []
    piece_cursor_s = 0.0
    phase_totals: dict[str, float] = {"warmup": 0.0, "core": 0.0, "cooldown": 0.0}
    used_phase_xml_ids: set[str] = set()

    for p_idx, (phase_name, rounds_in_phase) in enumerate(phase_groups):
        base_pid = PHASE_XML_IDS.get(phase_name, f"p{p_idx + 1}")
        pid = base_pid if base_pid not in used_phase_xml_ids else f"{base_pid}{p_idx + 1}"
        used_phase_xml_ids.add(pid)
        phase_label = PHASE_LABELS_ES.get(phase_name, phase_name)

        round_mdivs_xml: list[str] = []
        for rnd in rounds_in_phase:
            rnd_key = normalize_key_name(routine.key if rnd.key == "auto" else rnd.key)
            exercise = generate_exercise(
                template_ref=rnd.template_ref,
                key=rnd_key,
                instrument=instrument,
                max_span_mm=float(profile.max_span_mm),
                subdiv=rnd.subdiv,
                meter_count=rnd.meter_count,
                meter_unit=rnd.meter_unit,
                params=rnd.params,
            )
            stages = _resolve_stage_schedule(rnd, exercise, profile)
            ex_id = f"{rnd.round_id}-{exercise.exercise_slug}"

            # Build expansion plist & tempo sections
            plist_tokens: list[str] = []
            tempo_sections_xml: list[str] = []
            dir_parts: list[str] = []
            passes_manifest: list[dict[str, Any]] = []
            round_local_s = 0.0
            pass_idx = 0

            for st in stages:
                sid = st["stage_id"]
                slabel = st["stage_label"]
                sbpm = st["bpm"]
                scount = st["passes"]
                pass_s = st["pass_s"]

                plist_tokens.append(f"#{sid}")
                plist_tokens.extend([f"#{ex_id}"] * scount)
                tempo_sections_xml.append(
                    f'<section xml:id="{sid}" label="{xml_escape(slabel)}">'
                    f'<scoreDef midi.bpm="{sbpm}"/></section>'
                )
                dir_parts.append(f"{slabel} {sbpm} ×{scount}")

                for _ in range(scount):
                    t0 = round(round_local_s, 6)
                    t1 = round(round_local_s + pass_s, 6)
                    pt0 = round(piece_cursor_s + round_local_s, 6)
                    pt1 = round(piece_cursor_s + round_local_s + pass_s, 6)
                    passes_manifest.append(
                        {
                            "pass_index": pass_idx,
                            "stage_id": sid,
                            "stage_label": slabel,
                            "stage_ratio": st["stage_ratio"],
                            "bpm": sbpm,
                            "nps": st["nps"],
                            "t0_s": t0,
                            "t1_s": t1,
                            "piece_t0_s": pt0,
                            "piece_t1_s": pt1,
                            "beats": exercise.beats_per_pass,
                        }
                    )
                    round_local_s += pass_s
                    pass_idx += 1

            round_duration_s = round(round_local_s, 6)
            round_start_s = round(piece_cursor_s, 6)
            piece_cursor_s += round_local_s
            if phase_name in phase_totals:
                phase_totals[phase_name] += round_local_s

            # Build measures XML + manifest notes list
            dur_str = _mei_dur_for_subdiv(exercise.subdiv)
            notes_by_measure: dict[int, list[tuple[int, Any]]] = {}
            for global_i, gn in enumerate(exercise.notes):
                notes_by_measure.setdefault(gn.measure_n, []).append((global_i, gn))

            measures_xml: list[str] = []
            notes_manifest: list[dict[str, Any]] = []
            dir_text = xml_escape(" · ".join(dir_parts))

            for m_num in range(1, exercise.measures_count + 1):
                m_id = f"{ex_id}-m{m_num}"
                m_items = notes_by_measure.get(m_num, [])
                acc_state: dict[tuple[str, int], str] = {}
                cmn_elems: list[str] = []
                tab_elems: list[str] = []
                slurs_xml: list[str] = []
                pending_slur_start: str | None = None

                for local_idx, (_, gn) in enumerate(m_items):
                    nid = f"{m_id}n{local_idx + 1}"
                    tab_nid = f"{nid}t"
                    pname, octv, acc = midi_to_mei_pitch(
                        gn.midi,
                        prefer_flat=exercise.prefer_flat,
                        pc_spelling=exercise.pc_spelling or None,
                    )
                    cur_acc = acc_state.get((pname, octv), "")
                    written = ""
                    if acc != cur_acc:
                        written = acc or "n"
                        acc_state[(pname, octv)] = acc

                    a_attr = f' accid="{written}"' if written else ""
                    g_attr = f' accid.ges="{acc}"' if acc and not written else ""
                    art_attr = (
                        f' artic="{gn.artic}"'
                        if gn.artic in ("dnbow", "upbow")
                        else ""
                    )

                    cmn_elems.append(
                        f'<note xml:id="{nid}" dur="{dur_str}" pname="{pname}" oct="{octv}"'
                        f'{a_attr}{g_attr} tab.course="{gn.course}" tab.fret="{gn.fret}"{art_attr}/>'
                    )
                    tab_elems.append(
                        f'<tabGrp xml:id="{nid}g" dur="{dur_str}">'
                        f'<note xml:id="{tab_nid}" tab.course="{gn.course}" tab.fret="{gn.fret}"/>'
                        f"</tabGrp>"
                    )

                    if gn.slur_start:
                        pending_slur_start = nid
                    if gn.slur_end and pending_slur_start:
                        slurs_xml.append(
                            f'<slur staff="1" startid="#{pending_slur_start}" endid="#{nid}"/>'
                        )
                        pending_slur_start = None

                    notes_manifest.append(
                        {
                            "note_id": nid,
                            "tab_note_id": tab_nid,
                            "qstamp": gn.qstamp,
                            "qdur": gn.qdur,
                            "midi": gn.midi,
                            "course": gn.course,
                            "fret": gn.fret,
                            "finger": gn.finger,
                            "artic": gn.artic,
                            "measure_n": m_num,
                        }
                    )

                # Beam / tuplet grouping per beat
                group_len = exercise.subdiv if exercise.subdiv in (3, 4, 6) else 4
                cmn_grouped: list[str] = []
                tab_grouped: list[str] = []
                for k in range(0, len(cmn_elems), group_len):
                    chunk_c = "".join(cmn_elems[k : k + group_len])
                    chunk_t = "".join(tab_elems[k : k + group_len])
                    if exercise.subdiv == 3:
                        cmn_grouped.append(f'<tuplet num="3" numbase="2"><beam>{chunk_c}</beam></tuplet>')
                        tab_grouped.append(f'<tuplet num="3" numbase="2">{chunk_t}</tuplet>')
                    elif exercise.subdiv == 6:
                        cmn_grouped.append(f'<tuplet num="6" numbase="4"><beam>{chunk_c}</beam></tuplet>')
                        tab_grouped.append(f'<tuplet num="6" numbase="4">{chunk_t}</tuplet>')
                    else:
                        cmn_grouped.append(f"<beam>{chunk_c}</beam>")
                        tab_grouped.append(chunk_t)

                rpt_attrs = (
                    (' left="rptstart"' if m_num == 1 else "")
                    + (' right="rptend"' if m_num == exercise.measures_count else "")
                )
                dir_el = f'<dir staff="1" tstamp="1" place="above">{dir_text}</dir>' if m_num == 1 else ""
                measures_xml.append(
                    f'      <measure xml:id="{m_id}" n="{m_num}"{rpt_attrs}>'
                    f'<staff n="1"><layer n="1">{"".join(cmn_grouped)}</layer></staff>'
                    f'<staff n="2"><layer n="1">{"".join(tab_grouped)}</layer></staff>'
                    f"{dir_el}{''.join(slurs_xml)}</measure>"
                )

            initial_bpm = stages[0]["bpm"]
            round_mdivs_xml.append(
                f'   <mdiv xml:id="{rnd.round_id}" type="round" n="{rnd.slot}" '
                f'label="{xml_escape(rnd.label)}" attacca="true"><score>\n'
                f'    <scoreDef meter.count="{exercise.meter_count}" meter.unit="{exercise.meter_unit}" '
                f'midi.bpm="{initial_bpm}"><staffGrp>\n'
                f"     {s1_def}\n"
                f"     {s2_def}\n"
                f"    </staffGrp></scoreDef>\n"
                f'    <section xml:id="{rnd.round_id}-plan">\n'
                f'     <expansion xml:id="{rnd.round_id}-exp" plist="{" ".join(plist_tokens)}"/>\n'
                f'     {"".join(tempo_sections_xml)}\n'
                f'     <section xml:id="{ex_id}" type="exercise">\n'
                + "\n".join(measures_xml)
                + "\n"
                f"     </section>\n"
                f"    </section>\n"
                f"   </score></mdiv>"
            )

            harmony_clean = [
                {
                    "degree": hc["degree"],
                    "symbol": hc["symbol"],
                    "midi_notes": list(hc["midi_notes"]),
                }
                for hc in exercise.harmony_chords
            ]

            manifest_rounds.append(
                {
                    "round_id": rnd.round_id,
                    "slot": rnd.slot,
                    "phase": rnd.phase,
                    "label": rnd.label,
                    "technique": rnd.technique,
                    "exercise_id": ex_id,
                    "template_ref": rnd.template_ref,
                    "license": rnd.license,
                    "subdiv": exercise.subdiv,
                    "meter_count": exercise.meter_count,
                    "meter_unit": exercise.meter_unit,
                    "beats_per_pass": exercise.beats_per_pass,
                    "locked": rnd.locked,
                    "high_intensity": rnd.high_intensity,
                    "primary_hand": rnd.primary_hand,
                    "start_s": round_start_s,
                    "duration_s": round_duration_s,
                    "harmony_chords": harmony_clean,
                    "passes": passes_manifest,
                    "notes": notes_manifest,
                }
            )

        phase_mdivs_xml.append(
            f'  <mdiv xml:id="{pid}" type="phase" label="{xml_escape(phase_label)}">\n'
            + "\n".join(round_mdivs_xml)
            + "\n  </mdiv>"
        )

    raw_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<mei xmlns="{MEI_NS}" meiversion="5.1">\n'
        " <meiHead>\n"
        '  <altId type="content_hash"></altId>\n'
        f"  <fileDesc><titleStmt><title>{xml_escape(routine.title)}</title></titleStmt><pubStmt/></fileDesc>\n"
        f'  <encodingDesc><appInfo><application version="{ENGINE_VERSION}"><name>mgym-engine</name></application></appInfo></encodingDesc>\n'
        " </meiHead>\n"
        " <music><body>\n"
        + "\n".join(phase_mdivs_xml)
        + "\n </body></music>\n"
        "</mei>\n"
    )

    final_xml, content_hash = _inject_content_hash(raw_xml)
    total_s = round(piece_cursor_s, 6)
    wu_s = round(phase_totals["warmup"], 6)
    core_s = round(phase_totals["core"], 6)
    cd_s = round(phase_totals["cooldown"], 6)
    denom = total_s if total_s > 0 else 1.0

    manifest: dict[str, Any] = {
        "schema_version": "manifest.v1",
        "engine_version": ENGINE_VERSION,
        "content_hash": content_hash,
        "routine_title": routine.title,
        "key": normalize_key_name(routine.key),
        "instrument": {
            "type": instrument.type,
            "tuning_name": instrument.tuning_name,
            "open_midi": list(instrument.open_midi),
            "scale_mm": instrument.scale_mm,
            "frets": instrument.frets,
        },
        "total_duration_s": total_s,
        "phase_breakdown": {
            "warmup_s": wu_s,
            "core_s": core_s,
            "cooldown_s": cd_s,
            "warmup_pct": round(wu_s * 100.0 / denom, 2),
            "core_pct": round(core_s * 100.0 / denom, 2),
            "cooldown_pct": round(cd_s * 100.0 / denom, 2),
        },
        "rounds": manifest_rounds,
    }
    return final_xml, manifest, content_hash


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _parse_tuning_from_scoredef(score_def: Any) -> dict[int, int]:
    for sdef in score_def.iter():
        if _local_tag(sdef.tag) == "staffDef" and sdef.attrib.get("n") == "2":
            for child in sdef:
                if _local_tag(child.tag) == "tuning":
                    std = child.attrib.get("tuning.standard")
                    if std and std in _STANDARD_TUNING_MAPS:
                        return dict(_STANDARD_TUNING_MAPS[std])
                    tmap: dict[int, int] = {}
                    for course_el in child:
                        if _local_tag(course_el.tag) == "course":
                            n = int(course_el.attrib["n"])
                            pname = course_el.attrib["pname"]
                            octv = int(course_el.attrib["oct"])
                            acc = course_el.attrib.get("accid", "")
                            tmap[n] = mei_pitch_to_midi(pname, octv, acc)
                    if tmap:
                        return tmap
    return dict(_STANDARD_TUNING_MAPS["guitar.standard"])


def validate_mei_xml(
    mei_xml: str,
    manifest: dict[str, Any] | None = None,
) -> list[InvariantViolation]:
    """Validate canonical MEI 5.1 XML against hard invariants I13, I14, and I15."""
    violations: list[InvariantViolation] = []

    if not mei_xml or not isinstance(mei_xml, str):
        return [
            InvariantViolation(
                code="I15_MEI_SCHEMA_INTEGRITY",
                path="mei",
                message="MEI document is empty or not a string.",
            )
        ]

    if len(mei_xml.encode("utf-8")) > _MAX_MEI_BYTES:
        violations.append(
            InvariantViolation(
                code="I15_MEI_SCHEMA_INTEGRITY",
                path="mei",
                message="MEI document exceeds maximum allowed byte size (10 MB).",
            )
        )

    # I15: Reject forbidden XML constructs / SVG / XXE vectors BEFORE parsing
    for label, pattern in _FORBIDDEN_MEI_PATTERNS:
        if pattern.search(mei_xml):
            violations.append(
                InvariantViolation(
                    code="I15_MEI_SCHEMA_INTEGRITY",
                    path="mei",
                    message=f"Forbidden MEI construct detected: {label}",
                )
            )
    if violations:
        return violations

    try:
        root = DefusedET.fromstring(mei_xml.encode("utf-8"))
    except Exception as exc:
        return [
            InvariantViolation(
                code="I15_MEI_SCHEMA_INTEGRITY",
                path="mei",
                message=f"Malformed or unsafe MEI XML: {exc}",
            )
        ]

    # I15: Root element, namespace, meiversion="5.1"
    if root.tag != f"{{{MEI_NS}}}mei":
        violations.append(
            InvariantViolation(
                code="I15_MEI_SCHEMA_INTEGRITY",
                path="mei",
                message=f"Invalid root tag/namespace: expected {{{MEI_NS}}}mei, got {root.tag}",
            )
        )
    if root.attrib.get("meiversion") != "5.1":
        violations.append(
            InvariantViolation(
                code="I15_MEI_SCHEMA_INTEGRITY",
                path="mei/@meiversion",
                message=f"Expected meiversion='5.1', got {root.attrib.get('meiversion')!r}",
            )
        )

    # I15: Unique xml:id check
    seen_ids: set[str] = set()
    for elem in root.iter():
        xid = elem.attrib.get(XML_ID_ATTR)
        if xid is not None:
            if xid in seen_ids:
                violations.append(
                    InvariantViolation(
                        code="I15_MEI_SCHEMA_INTEGRITY",
                        path=f"//*[@xml:id='{xid}']",
                        message=f"Duplicate xml:id detected: {xid!r}",
                    )
                )
            seen_ids.add(xid)

    # I15: altId content_hash check
    alt_id_el = None
    for elem in root.iter():
        if _local_tag(elem.tag) == "altId" and elem.attrib.get("type") == "content_hash":
            alt_id_el = elem
            break
    if alt_id_el is None or not (alt_id_el.text or "").startswith("sha256:"):
        violations.append(
            InvariantViolation(
                code="I15_MEI_SCHEMA_INTEGRITY",
                path="meiHead/altId",
                message="Missing or invalid <altId type='content_hash'>sha256:...</altId>.",
            )
        )
    else:
        declared_hash = (alt_id_el.text or "").strip()
        computed_hash = compute_mei_content_hash(mei_xml)
        if declared_hash != computed_hash:
            violations.append(
                InvariantViolation(
                    code="I15_MEI_SCHEMA_INTEGRITY",
                    path="meiHead/altId",
                    message=f"altId content_hash mismatch: declared {declared_hash}, computed {computed_hash}.",
                )
            )
        if manifest is not None and manifest.get("content_hash") != declared_hash:
            violations.append(
                InvariantViolation(
                    code="I15_MEI_SCHEMA_INTEGRITY",
                    path="manifest.content_hash",
                    message="Manifest content_hash does not match MEI altId.",
                )
            )

    # Traverse rounds for I13 & I14
    manifest_rounds_by_id: dict[str, dict[str, Any]] = {}
    if manifest is not None:
        for mr in manifest.get("rounds", []):
            manifest_rounds_by_id[mr["round_id"]] = mr

    round_mdivs = [
        el
        for el in root.iter()
        if _local_tag(el.tag) == "mdiv" and el.attrib.get("type") == "round"
    ]
    if not round_mdivs:
        violations.append(
            InvariantViolation(
                code="I15_MEI_SCHEMA_INTEGRITY",
                path="music/body",
                message="MEI document contains zero <mdiv type='round'> elements.",
            )
        )
        return violations

    total_mei_s = 0.0
    for rm in round_mdivs:
        rid = rm.attrib.get(XML_ID_ATTR, "unknown")
        score_el = next((c for c in rm if _local_tag(c.tag) == "score"), None)
        if score_el is None:
            violations.append(
                InvariantViolation(
                    code="I15_MEI_SCHEMA_INTEGRITY",
                    path=f"mdiv#{rid}",
                    message=f"Round {rid} missing <score>.",
                )
            )
            continue

        score_def = next((c for c in score_el if _local_tag(c.tag) == "scoreDef"), None)
        if score_def is None:
            violations.append(
                InvariantViolation(
                    code="I15_MEI_SCHEMA_INTEGRITY",
                    path=f"mdiv#{rid}/score",
                    message=f"Round {rid} missing <scoreDef>.",
                )
            )
            continue

        meter_count = float(score_def.attrib.get("meter.count", "4"))
        meter_unit = float(score_def.attrib.get("meter.unit", "4"))
        current_bpm = float(score_def.attrib.get("midi.bpm", "60"))
        tuning_map = _parse_tuning_from_scoredef(score_def)

        # Locate sections & expansion
        sections_by_id: dict[str, Any] = {}
        expansion_el = None
        for elem in score_el.iter():
            tag = _local_tag(elem.tag)
            if tag == "section":
                sid = elem.attrib.get(XML_ID_ATTR)
                if sid:
                    sections_by_id[sid] = elem
            elif tag == "expansion" and expansion_el is None:
                expansion_el = elem

        # I13: Sum expansion passes duration
        if expansion_el is None or not expansion_el.attrib.get("plist"):
            violations.append(
                InvariantViolation(
                    code="I13_MEI_DURATION_SYNC",
                    path=f"mdiv#{rid}",
                    message=f"Round {rid} missing <expansion plist='...'>.",
                )
            )
        else:
            plist = expansion_el.attrib["plist"].split()
            round_exp_s = 0.0
            pass_count = 0
            for token in plist:
                ref = token.lstrip("#")
                target = sections_by_id.get(ref)
                if target is None:
                    violations.append(
                        InvariantViolation(
                            code="I13_MEI_DURATION_SYNC",
                            path=f"mdiv#{rid}/expansion",
                            message=f"Expansion plist references missing section #{ref}.",
                        )
                    )
                    continue
                if target.attrib.get("type") == "exercise":
                    measures = [c for c in target if _local_tag(c.tag) == "measure"]
                    beats = len(measures) * meter_count * (4.0 / meter_unit)
                    if current_bpm <= 0:
                        violations.append(
                            InvariantViolation(
                                code="I13_MEI_DURATION_SYNC",
                                path=f"mdiv#{rid}/expansion",
                                message="Non-positive BPM encountered during expansion.",
                            )
                        )
                    else:
                        round_exp_s += beats * 60.0 / current_bpm
                        pass_count += 1
                else:
                    sub_sd = next((c for c in target if _local_tag(c.tag) == "scoreDef"), None)
                    if sub_sd is not None and "midi.bpm" in sub_sd.attrib:
                        current_bpm = float(sub_sd.attrib["midi.bpm"])

            total_mei_s += round_exp_s
            if manifest is not None and rid in manifest_rounds_by_id:
                expected_s = float(manifest_rounds_by_id[rid]["duration_s"])
                tol_s = max(0.002, 0.001 * max(1, pass_count))
                if abs(round_exp_s - expected_s) > tol_s:
                    violations.append(
                        InvariantViolation(
                            code="I13_MEI_DURATION_SYNC",
                            path=f"rounds.{rid}.duration_s",
                            message=(
                                f"MEI expansion duration {round_exp_s:.3f}s differs from "
                                f"manifest duration {expected_s:.3f}s (tol ±{tol_s:.3f}s)."
                            ),
                        )
                    )

        # I14: Verify Staff 1 pitch == tuning[tab.course] + tab.fret AND Staff 2 exact projection
        for measure in score_el.iter():
            if _local_tag(measure.tag) != "measure":
                continue
            mid = measure.attrib.get(XML_ID_ATTR, "m?")
            staff1 = next(
                (c for c in measure if _local_tag(c.tag) == "staff" and c.attrib.get("n") == "1"),
                None,
            )
            staff2 = next(
                (c for c in measure if _local_tag(c.tag) == "staff" and c.attrib.get("n") == "2"),
                None,
            )
            if staff1 is None or staff2 is None:
                violations.append(
                    InvariantViolation(
                        code="I14_MEI_PITCH_TAB_MISMATCH",
                        path=f"measure#{mid}",
                        message=f"Measure {mid} must contain both staff n='1' and staff n='2'.",
                    )
                )
                continue

            tab_notes_by_id: dict[str, tuple[int, int]] = {}
            tab_note_count = 0
            for el in staff2.iter():
                if _local_tag(el.tag) == "note":
                    tab_note_count += 1
                    tid = el.attrib.get(XML_ID_ATTR, "")
                    try:
                        tc = int(el.attrib["tab.course"])
                        tf = int(el.attrib["tab.fret"])
                    except (KeyError, ValueError):
                        violations.append(
                            InvariantViolation(
                                code="I14_MEI_PITCH_TAB_MISMATCH",
                                path=f"note#{tid}",
                                message=f"Staff 2 tab note {tid} missing integer tab.course/tab.fret.",
                            )
                        )
                        continue
                    tab_notes_by_id[tid] = (tc, tf)

            acc_state: dict[tuple[str, int], str] = {}
            s1_note_count = 0
            for el in staff1.iter():
                if _local_tag(el.tag) != "note":
                    continue
                s1_note_count += 1
                nid = el.attrib.get(XML_ID_ATTR, "")
                pname = el.attrib.get("pname")
                oct_s = el.attrib.get("oct")
                c_s = el.attrib.get("tab.course")
                f_s = el.attrib.get("tab.fret")
                if not all([pname, oct_s, c_s, f_s]):
                    violations.append(
                        InvariantViolation(
                            code="I14_MEI_PITCH_TAB_MISMATCH",
                            path=f"note#{nid}",
                            message=f"Staff 1 note {nid} missing pname/oct/tab.course/tab.fret.",
                        )
                    )
                    continue

                assert pname is not None and oct_s is not None and c_s is not None and f_s is not None
                octv = int(oct_s)
                course = int(c_s)
                fret = int(f_s)

                if "accid" in el.attrib:
                    raw_acc = el.attrib["accid"]
                    eff_acc = "" if raw_acc == "n" else raw_acc
                    acc_state[(pname, octv)] = eff_acc
                elif "accid.ges" in el.attrib:
                    eff_acc = el.attrib["accid.ges"]
                else:
                    eff_acc = acc_state.get((pname, octv), "")

                try:
                    midi_cmn = mei_pitch_to_midi(pname, octv, eff_acc)
                except ValueError as exc:
                    violations.append(
                        InvariantViolation(
                            code="I14_MEI_PITCH_TAB_MISMATCH",
                            path=f"note#{nid}",
                            message=str(exc),
                        )
                    )
                    continue

                if course not in tuning_map:
                    violations.append(
                        InvariantViolation(
                            code="I14_MEI_PITCH_TAB_MISMATCH",
                            path=f"note#{nid}",
                            message=f"Course {course} not present in tuning {tuning_map}.",
                        )
                    )
                    continue

                if fret < 0 or fret > 24:
                    violations.append(
                        InvariantViolation(
                            code="I14_MEI_PITCH_TAB_MISMATCH",
                            path=f"note#{nid}",
                            message=f"Fret {fret} out of valid range [0, 24].",
                        )
                    )
                    continue

                midi_tab = tuning_map[course] + fret
                if midi_cmn != midi_tab:
                    violations.append(
                        InvariantViolation(
                            code="I14_MEI_PITCH_TAB_MISMATCH",
                            path=f"note#{nid}",
                            message=(
                                f"Staff 1 pitch {pname}{eff_acc}{octv} (MIDI {midi_cmn}) != "
                                f"tab course={course} fret={fret} (MIDI {midi_tab})."
                            ),
                        )
                    )

                expected_tab_id = f"{nid}t"
                if expected_tab_id not in tab_notes_by_id:
                    violations.append(
                        InvariantViolation(
                            code="I14_MEI_PITCH_TAB_MISMATCH",
                            path=f"note#{nid}",
                            message=f"Missing derived Staff 2 tab note #{expected_tab_id}.",
                        )
                    )
                elif tab_notes_by_id[expected_tab_id] != (course, fret):
                    tc, tf = tab_notes_by_id[expected_tab_id]
                    violations.append(
                        InvariantViolation(
                            code="I14_MEI_PITCH_TAB_MISMATCH",
                            path=f"note#{expected_tab_id}",
                            message=(
                                f"Staff 2 tab note ({tc}, {tf}) does not match Staff 1 ({course}, {fret})."
                            ),
                        )
                    )

            if s1_note_count != tab_note_count:
                violations.append(
                    InvariantViolation(
                        code="I14_MEI_PITCH_TAB_MISMATCH",
                        path=f"measure#{mid}",
                        message=(
                            f"Staff 1 note count ({s1_note_count}) != Staff 2 note count ({tab_note_count})."
                        ),
                    )
                )

    if manifest is not None:
        declared_total = float(manifest.get("total_duration_s", 0.0))
        tol_total = max(0.01, 0.002 * max(1, len(round_mdivs)))
        if abs(total_mei_s - declared_total) > tol_total:
            violations.append(
                InvariantViolation(
                    code="I13_MEI_DURATION_SYNC",
                    path="manifest.total_duration_s",
                    message=(
                        f"Total MEI duration {total_mei_s:.3f}s differs from "
                        f"manifest total_duration_s {declared_total:.3f}s."
                    ),
                )
            )

    return violations
