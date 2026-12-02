"""F7 deterministic music theory solver, deterministic NLP fallback parser, and synthetic dataset generator."""

from __future__ import annotations

import random
import re
import unicodedata
from typing import Any

from .fretboard import fretboard_candidates
from .models import InstrumentSpec, TUNING_PRESETS, TheoryAnswer
from .theory import (
    CANONICAL_KEYS,
    CHORD_SYMBOL_SUFFIX,
    CONSULTA_CHORD_QUALITIES,
    SCALE_STEPS,
    cde_to_doremi,
    check_chord_scale_compatibility,
    compute_interval,
    enharmonic_chord_analysis,
    enharmonic_root_spellings,
    format_note_cde,
    format_note_doremi,
    note_to_pc,
    parse_note_name,
    spell_chord,
    spell_scale,
)

SCALE_NAMES_ES: dict[str, str] = {
    "ionian": "jónica (mayor)",
    "dorian": "dórica",
    "phrygian": "frigia",
    "lydian": "lidia",
    "mixolydian": "mixolidia",
    "aeolian": "eólica (menor natural)",
    "locrian": "locria",
    "melodic_minor": "menor melódica",
    "harmonic_minor": "menor armónica",
    "diminished_hw": "disminuida semitono-tono",
    "diminished_wh": "disminuida tono-semitono",
    "whole_tone": "tonos enteros",
    "pentatonic_minor": "pentatónica menor",
    "pentatonic_major": "pentatónica mayor",
}

_VALID_ROOTS_ACORDE = {
    "C", "C#", "Db", "D", "D#", "Eb", "E", "Fb", "E#",
    "F", "F#", "Gb", "G", "G#", "Ab", "A", "A#", "Bb", "B", "Cb", "B#",
}
_VALID_ROOTS_SIMPLE = {
    "C", "C#", "Db", "D", "D#", "Eb", "E",
    "F", "F#", "Gb", "G", "G#", "Ab", "A", "A#", "Bb", "B",
}


def _default_midi_for_pc(pc: int, instrument: InstrumentSpec) -> int:
    """Pick the canonical reference octave MIDI pitch for a pitch class on the instrument.
    For guitar_6 E_standard, D -> D3 (MIDI 50, matching vector f7-06 [[6,10],[5,5],[4,0]]).
    """
    if instrument.type == "bass_4":
        base = 36 + pc  # C2..B2 (36..47)
    else:
        base = 48 + pc  # C3..B3 (48..59) -> D3 = 50!
    min_open = min(instrument.open_midi)
    while base < min_open:
        base += 12
    return base


def _positions_for_pc(
    pc: int,
    instrument: InstrumentSpec,
) -> tuple[int, list[list[int]], list[dict[str, Any]]]:
    tmap = instrument.tuning_map()
    ref_midi = _default_midi_for_pc(pc, instrument)
    ref_positions = [list(pos) for pos in fretboard_candidates(ref_midi, tmap, frets=instrument.frets)]

    all_pos: list[dict[str, Any]] = []
    for course in sorted(tmap.keys(), reverse=True):
        open_p = tmap[course]
        for fret in range(0, instrument.frets + 1):
            midi = open_p + fret
            if midi % 12 == pc:
                all_pos.append(
                    {
                        "course": course,
                        "fret": fret,
                        "midi": midi,
                        "octave": midi // 12 - 1,
                    }
                )
    return ref_midi, ref_positions, all_pos


def solve_theory_query(consulta: dict[str, Any]) -> TheoryAnswer:
    """Deterministically solve any consulta.v1 query (zero LLM computation)."""
    op = str(consulta.get("op", ""))
    unresolved = list(consulta.get("unresolved") or [])
    inst_type = str(consulta.get("instrumento") or "guitar_6")
    tuning_name = str(consulta.get("afinacion") or ("bass_4_standard" if inst_type == "bass_4" else "E_standard"))
    if tuning_name not in TUNING_PRESETS:
        tuning_name = "bass_4_standard" if inst_type == "bass_4" else "E_standard"
    instrument = InstrumentSpec.from_tuning(inst_type, tuning_name)

    if unresolved:
        msg = f"Consulta no resuelta ({', '.join(unresolved)}). Reformulá especificando acorde, escala o notas."
        return TheoryAnswer(
            consulta=consulta,
            answer={"unresolved": unresolved},
            answer_text_cde=msg,
            answer_text_doremi=msg,
        )

    if op == "enarmonias":
        acorde = consulta.get("acorde")
        nota = consulta.get("nota_origen")
        if acorde:
            res = enharmonic_chord_analysis(acorde["raiz"], acorde["calidad"], acorde.get("bajo"))
            notes_cde_str = ", ".join(res["notes_cde"])
            notes_dr_str = ", ".join(res["notes_doremi"])
            enh_str = ", ".join(res["enharmonic_spellings"]) or "ninguna"
            eq_str = ", ".join(res["equivalent_chords_same_pcs"]) or "ninguno en catálogo base"
            text_cde = (
                f"{res['symbol']}: notas [{notes_cde_str}]. "
                f"Enarmonías de raíz: {enh_str}. Acordes equivalentes (mismas alturas): {eq_str}."
            )
            text_dr = (
                f"{res['symbol']}: notas [{notes_dr_str}]. "
                f"Enarmonías de raíz: {enh_str}. Acordes equivalentes (mismas alturas): {eq_str}."
            )
            return TheoryAnswer(
                consulta=consulta,
                answer=res,
                answer_text_cde=text_cde,
                answer_text_doremi=text_dr,
            )
        if nota:
            ltr, acc, pc = parse_note_name(nota)
            cde = format_note_cde(ltr, acc)
            dr = format_note_doremi(ltr, acc)
            enhs = enharmonic_root_spellings(cde)
            enhs_dr = [cde_to_doremi(e) for e in enhs]
            ans = {
                "pitch_classes": [pc],
                "notes_cde": [cde],
                "notes_doremi": [dr],
                "enharmonic_spellings": enhs,
                "enharmonic_spellings_doremi": enhs_dr,
                "equivalent_chords_same_pcs": [],
            }
            return TheoryAnswer(
                consulta=consulta,
                answer=ans,
                answer_text_cde=f"Enarmonías de {cde}: {', '.join(enhs)}.",
                answer_text_doremi=f"Enarmonías de {dr}: {', '.join(enhs_dr)}.",
            )
        raise ValueError("op='enarmonias' requires 'acorde' or 'nota_origen'")

    if op == "acorde_notas":
        acorde = consulta.get("acorde")
        if not acorde:
            raise ValueError("op='acorde_notas' requires 'acorde'")
        res = spell_chord(acorde["raiz"], acorde["calidad"], acorde.get("bajo"))
        text_cde = f"Acorde {res['symbol']}: {', '.join(res['notes_cde'])}."
        text_dr = f"Acorde {res['symbol']}: {', '.join(res['notes_doremi'])}."
        return TheoryAnswer(
            consulta=consulta,
            answer=res,
            answer_text_cde=text_cde,
            answer_text_doremi=text_dr,
        )

    if op == "escala_notas":
        escala = consulta.get("escala")
        if not escala:
            raise ValueError("op='escala_notas' requires 'escala'")
        res = spell_scale(escala["raiz"], escala["tipo"])
        ans = {
            "root": res["root"],
            "scale_type": res["scale_type"],
            "pitch_classes": res["pitch_classes"],
            "notes_cde": res["notes_cde"],
            "notes_doremi": res["notes_doremi"],
            "distinct_letter_count": res["distinct_letter_count"],
        }
        scale_es = SCALE_NAMES_ES.get(escala["tipo"], escala["tipo"])
        text_cde = (
            f"Escala de {res['root']} {scale_es}: {', '.join(res['notes_cde'])} "
            f"({res['distinct_letter_count']} letras distintas)."
        )
        text_dr = (
            f"Escala de {cde_to_doremi(res['root'])} {scale_es}: {', '.join(res['notes_doremi'])} "
            f"({res['distinct_letter_count']} letras distintas)."
        )
        return TheoryAnswer(
            consulta=consulta,
            answer=ans,
            answer_text_cde=text_cde,
            answer_text_doremi=text_dr,
        )

    if op == "compatibilidad_acorde_escala":
        acorde = consulta.get("acorde")
        escala = consulta.get("escala")
        if not acorde or not escala:
            raise ValueError("op='compatibilidad_acorde_escala' requires both 'acorde' and 'escala'")
        res = check_chord_scale_compatibility(
            acorde["raiz"],
            acorde["calidad"],
            escala["raiz"],
            escala["tipo"],
            chord_bass=acorde.get("bajo"),
        )
        scale_es = SCALE_NAMES_ES.get(escala["tipo"], escala["tipo"])
        if res["compatible"]:
            text_cde = (
                f"Sí, {res['chord_symbol']} ({', '.join(res['chord_notes_cde'])}) es 100% compatible "
                f"con {res['scale_root']} {scale_es}."
            )
            text_dr = (
                f"Sí, {res['chord_symbol']} ({', '.join(res['chord_notes_doremi'])}) es 100% compatible "
                f"con {cde_to_doremi(res['scale_root'])} {scale_es}."
            )
        else:
            text_cde = (
                f"No, {res['chord_symbol']} no está contenido en {res['scale_root']} {scale_es}. "
                f"Notas fuera de la escala: {', '.join(res['missing_notes_cde'])}."
            )
            text_dr = (
                f"No, {res['chord_symbol']} no está contenido en {cde_to_doremi(res['scale_root'])} {scale_es}. "
                f"Notas fuera de la escala: {', '.join(res['missing_notes_doremi'])}."
            )
        return TheoryAnswer(
            consulta=consulta,
            answer=res,
            answer_text_cde=text_cde,
            answer_text_doremi=text_dr,
        )

    if op == "intervalo":
        n1 = consulta.get("nota_origen")
        n2 = consulta.get("nota_destino")
        if not n1 or not n2:
            raise ValueError("op='intervalo' requires 'nota_origen' and 'nota_destino'")
        res = compute_interval(n1, n2)
        text_cde = (
            f"Intervalo de {res['from_cde']} a {res['to_cde']}: "
            f"{res['interval_name_es']} ({res['interval_short']}, {res['semitones']} semitonos)."
        )
        text_dr = (
            f"Intervalo de {res['from_doremi']} a {res['to_doremi']}: "
            f"{res['interval_name_es']} ({res['interval_short']}, {res['semitones']} semitonos)."
        )
        return TheoryAnswer(
            consulta=consulta,
            answer=res,
            answer_text_cde=text_cde,
            answer_text_doremi=text_dr,
        )

    if op == "posiciones_diapason":
        nota = consulta.get("nota_origen")
        acorde = consulta.get("acorde")
        escala = consulta.get("escala")

        if nota:
            ltr, acc, pc = parse_note_name(nota)
            cde = format_note_cde(ltr, acc)
            dr = format_note_doremi(ltr, acc)
            ref_midi, ref_pos, all_pos = _positions_for_pc(pc, instrument)
            ans = {
                "instrument": instrument.type,
                "tuning": instrument.tuning_name,
                "note_cde": cde,
                "note_doremi": dr,
                "pitch_class": pc,
                "reference_midi": ref_midi,
                "positions": ref_pos,
                "all_positions": all_pos,
            }
            pos_str = ", ".join(f"cuerda {c} traste {f}" for c, f in ref_pos)
            text_cde = f"Posiciones de {cde} (MIDI {ref_midi}) en {instrument.tuning_name}: {pos_str}."
            text_dr = f"Posiciones de {dr} (MIDI {ref_midi}) en {instrument.tuning_name}: {pos_str}."
            return TheoryAnswer(
                consulta=consulta,
                answer=ans,
                answer_text_cde=text_cde,
                answer_text_doremi=text_dr,
            )

        if acorde:
            ch = spell_chord(acorde["raiz"], acorde["calidad"], acorde.get("bajo"))
            tmap = instrument.tuning_map()
            by_note: list[dict[str, Any]] = []
            flat_pos: list[list[int]] = []
            for n_cde, n_dr, pc in zip(ch["notes_cde"], ch["notes_doremi"], ch["pitch_classes"]):
                _, _, all_p = _positions_for_pc(pc, instrument)
                low_box = [[p["course"], p["fret"]] for p in all_p if p["fret"] <= 12]
                by_note.append({"note_cde": n_cde, "note_doremi": n_dr, "positions": low_box})
                flat_pos.extend(low_box)
            ans = {
                "instrument": instrument.type,
                "tuning": instrument.tuning_name,
                "symbol": ch["symbol"],
                "notes_cde": ch["notes_cde"],
                "notes_doremi": ch["notes_doremi"],
                "positions": flat_pos,
                "positions_by_note": by_note,
                "tuning_map": {str(k): v for k, v in tmap.items()},
            }
            text_cde = f"Posiciones de {ch['symbol']} ({', '.join(ch['notes_cde'])}) en {instrument.tuning_name} (trastes 0-12)."
            text_dr = f"Posiciones de {ch['symbol']} ({', '.join(ch['notes_doremi'])}) en {instrument.tuning_name} (trastes 0-12)."
            return TheoryAnswer(
                consulta=consulta,
                answer=ans,
                answer_text_cde=text_cde,
                answer_text_doremi=text_dr,
            )

        if escala:
            sc = spell_scale(escala["raiz"], escala["tipo"])
            pc_set = set(sc["pitch_classes"])
            tmap = instrument.tuning_map()
            box: list[list[int]] = []
            for course in sorted(tmap.keys(), reverse=True):
                open_p = tmap[course]
                for fret in range(0, 13):
                    if ((open_p + fret) % 12) in pc_set:
                        box.append([course, fret])
            ans = {
                "instrument": instrument.type,
                "tuning": instrument.tuning_name,
                "root": sc["root"],
                "scale_type": sc["scale_type"],
                "notes_cde": sc["notes_cde"],
                "notes_doremi": sc["notes_doremi"],
                "positions": box,
            }
            scale_es = SCALE_NAMES_ES.get(escala["tipo"], escala["tipo"])
            text_cde = f"Mapa de diapasón para {sc['root']} {scale_es} en {instrument.tuning_name} ({len(box)} puntos en trastes 0-12)."
            text_dr = f"Mapa de diapasón para {cde_to_doremi(sc['root'])} {scale_es} en {instrument.tuning_name} ({len(box)} puntos en trastes 0-12)."
            return TheoryAnswer(
                consulta=consulta,
                answer=ans,
                answer_text_cde=text_cde,
                answer_text_doremi=text_dr,
            )

        raise ValueError("op='posiciones_diapason' requires 'nota_origen', 'acorde', or 'escala'")

    raise ValueError(f"Unsupported consulta.v1 op: {op!r}")


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


_SCALE_ALIASES: tuple[tuple[str, str], ...] = (
    ("disminuida semitono-tono", "diminished_hw"),
    ("disminuida semitono tono", "diminished_hw"),
    ("diminished hw", "diminished_hw"),
    ("diminished_hw", "diminished_hw"),
    ("half-whole", "diminished_hw"),
    ("half whole", "diminished_hw"),
    ("disminuida tono-semitono", "diminished_wh"),
    ("disminuida tono semitono", "diminished_wh"),
    ("diminished wh", "diminished_wh"),
    ("diminished_wh", "diminished_wh"),
    ("whole-half", "diminished_wh"),
    ("whole half", "diminished_wh"),
    ("menor armonica", "harmonic_minor"),
    ("harmonic minor", "harmonic_minor"),
    ("harmonic_minor", "harmonic_minor"),
    ("menor melodica", "melodic_minor"),
    ("melodic minor", "melodic_minor"),
    ("melodic_minor", "melodic_minor"),
    ("pentatonica menor", "pentatonic_minor"),
    ("pentatonic minor", "pentatonic_minor"),
    ("pentatonic_minor", "pentatonic_minor"),
    ("pentatonica mayor", "pentatonic_major"),
    ("pentatonic major", "pentatonic_major"),
    ("pentatonic_major", "pentatonic_major"),
    ("tonos enteros", "whole_tone"),
    ("whole tone", "whole_tone"),
    ("whole_tone", "whole_tone"),
    ("mixolidia", "mixolydian"),
    ("mixolidio", "mixolydian"),
    ("mixolydian", "mixolydian"),
    ("dorica", "dorian"),
    ("dorico", "dorian"),
    ("dorian", "dorian"),
    ("frigia", "phrygian"),
    ("frigio", "phrygian"),
    ("phrygian", "phrygian"),
    ("lidia", "lydian"),
    ("lidio", "lydian"),
    ("lydian", "lydian"),
    ("locria", "locrian"),
    ("locrio", "locrian"),
    ("locrian", "locrian"),
    ("eolica", "aeolian"),
    ("eolico", "aeolian"),
    ("aeolian", "aeolian"),
    ("menor natural", "aeolian"),
    ("jonica", "ionian"),
    ("jonico", "ionian"),
    ("ionian", "ionian"),
    ("mayor", "ionian"),
    ("major", "ionian"),
    ("menor", "aeolian"),
    ("minor", "aeolian"),
)

_CHORD_TOKEN_RE = re.compile(
    r"\b(Do|Re|Mi|Fa|Sol|La|Si|[A-G])(#|b|♯|♭)?\s*(m7b5|maj7|dim7|add9|7b9|m7|m6|aug|maj|7|6|m)(?:/(Do|Re|Mi|Fa|Sol|La|Si|[A-G])(#|b|♯|♭)?)?\b"
)

_NOTE_TOKEN_RE = re.compile(
    r"\b(Do|Re|Mi|Fa|Sol|La|Si|[A-G])(#|b|♯|♭)?(?:\s*(sostenido|bemol))?\b"
)


def _normalize_parsed_note(base: str, acc: str = "", word_acc: str = "", allow_acorde_roots: bool = False) -> str | None:
    acc_norm = acc.replace("♯", "#").replace("♭", "b")
    if not acc_norm and word_acc:
        wa = word_acc.lower()
        if wa == "sostenido":
            acc_norm = "#"
        elif wa == "bemol":
            acc_norm = "b"
    try:
        ltr, a_int, pc = parse_note_name(f"{base}{acc_norm}")
    except ValueError:
        return None
    cand = format_note_cde(ltr, a_int)
    valid = _VALID_ROOTS_ACORDE if allow_acorde_roots else _VALID_ROOTS_SIMPLE
    if cand in valid:
        return cand
    return CANONICAL_KEYS[pc]


def parse_theory_question_deterministic(question: str) -> dict[str, Any]:
    """Deterministic Spanish/English fallback parser producing strict consulta.v1 JSON."""
    raw = unicodedata.normalize("NFKC", question).strip()
    low = _strip_accents(raw).lower()

    # Detect instrument and tuning
    instrumento = "bass_4" if re.search(r"\b(bajo|bass)\b", low) else "guitar_6"
    afinacion = "bass_4_standard" if instrumento == "bass_4" else "E_standard"
    if re.search(r"\bdrop\s*d\b", low):
        afinacion = "drop_D"
        instrumento = "guitar_6"
    elif re.search(r"\b(eb|mi\s*bemol)\s*(estandar|standard)?\b", low) and "afinacion" in low:
        afinacion = "Eb_standard"
        instrumento = "guitar_6"
    elif re.search(r"\bd\s*(estandar|standard)\b", low):
        afinacion = "D_standard"
        instrumento = "guitar_6"

    # Extract explicit chord token (e.g. Dm7, A7b9, F#m7b5, Cmaj7, F6/D)
    acorde: dict[str, Any] | None = None
    chord_match = _CHORD_TOKEN_RE.search(raw)
    if chord_match:
        r_base, r_acc, qual, b_base, b_acc = chord_match.groups()
        # Avoid false-matching Spanish preposition "A" + "m" unless followed directly without space
        matched_text = chord_match.group(0)
        if not (matched_text.lower() in ("am", "la", "mi", "si", "do", "re", "fa", "sol") and " " in matched_text):
            raiz = _normalize_parsed_note(r_base, r_acc or "", allow_acorde_roots=True)
            bajo = _normalize_parsed_note(b_base, b_acc or "", allow_acorde_roots=True) if b_base else None
            if raiz and qual in CONSULTA_CHORD_QUALITIES:
                acorde = {"raiz": raiz, "calidad": qual, "bajo": bajo}

    # Detect Spanish verbal chord phrases like "Re menor 7", "La mayor", "Sol 7"
    if acorde is None and any(k in low for k in ("acorde", "enarmoni", "compatib", "triada")):
        m_es = re.search(
            r"\b(do|re|mi|fa|sol|la|si|[a-g])\s*(#|b|sostenido|bemol)?\s*"
            r"(menor\s*7\s*b5|semidisminuido|disminuido\s*7|menor\s*7|mayor\s*7|7\s*b9|add9|menor\s*6|menor|mayor|aumentado|7|6)\b",
            low,
        )
        if m_es:
            nb, na, nq = m_es.groups()
            raiz = _normalize_parsed_note(
                nb.capitalize() if len(nb) > 1 else nb.upper(),
                na if na in ("#", "b") else "",
                na if na in ("sostenido", "bemol") else "",
                allow_acorde_roots=True,
            )
            q_clean = re.sub(r"\s+", " ", nq.strip())
            q_map = {
                "menor 7 b5": "m7b5",
                "semidisminuido": "m7b5",
                "disminuido 7": "dim7",
                "menor 7": "m7",
                "mayor 7": "maj7",
                "7 b9": "7b9",
                "add9": "add9",
                "menor 6": "m6",
                "menor": "m",
                "mayor": "maj",
                "aumentado": "aug",
                "7": "7",
                "6": "6",
            }
            if raiz and q_clean in q_map:
                acorde = {"raiz": raiz, "calidad": q_map[q_clean], "bajo": None}

    # Detect scale type & scale root
    escala: dict[str, Any] | None = None
    detected_scale_type: str | None = None
    scale_pos = -1
    for alias, stype in _SCALE_ALIASES:
        pos = low.find(alias)
        if pos != -1:
            # Make sure "mayor"/"menor" wasn't only part of an explicit chord when scale word is absent
            if alias in ("mayor", "menor", "major", "minor") and "escala" not in low and "modo" not in low and "scale" not in low:
                continue
            detected_scale_type = stype
            scale_pos = pos
            break

    if detected_scale_type is not None:
        # Look for root note near the scale keyword (prefer just before alias or after "escala de")
        search_slice = raw[max(0, scale_pos - 24) : scale_pos + 24]
        root_found: str | None = None
        for nm in _NOTE_TOKEN_RE.finditer(search_slice):
            tok = nm.group(0)
            # Skip Spanish words "la" / "mi" / "si" / "a" / "e" / "de" when lowercase articles/prepositions
            if tok.lower() in ("a", "e", "la", "mi", "si", "do") and tok.islower():
                continue
            root_found = _normalize_parsed_note(nm.group(1), nm.group(2) or "", nm.group(3) or "")
            if root_found:
                break
        if root_found is None:
            # Fall back to searching full question for capitalized note or Do-Re-Mi before scale
            for nm in _NOTE_TOKEN_RE.finditer(raw):
                tok = nm.group(0)
                if tok.lower() in ("a", "e", "la", "mi", "si", "do") and tok.islower():
                    continue
                root_found = _normalize_parsed_note(nm.group(1), nm.group(2) or "", nm.group(3) or "")
                if root_found:
                    break
        if root_found:
            escala = {"raiz": root_found, "tipo": detected_scale_type}

    # Collect standalone notes (for intervalo / posiciones_diapason)
    # Match notes explicitly: skip lowercase Spanish articles/prepositions ("a", "la", "mi", "si", "de")
    standalone_notes: list[str] = []
    # Also match Spanish "de X a Y" or "entre X y Y" explicitly
    m_pair = re.search(
        r"\b(?:de|desde|entre)\s+(Do|Re|Mi|Fa|Sol|La|Si|[A-G])(#|b|♯|♭)?\s*(?:a|hasta|y)\s+(Do|Re|Mi|Fa|Sol|La|Si|[A-G])(#|b|♯|♭)?\b",
        raw,
        re.IGNORECASE,
    )
    if m_pair:
        n_a = _normalize_parsed_note(m_pair.group(1), m_pair.group(2) or "")
        n_b = _normalize_parsed_note(m_pair.group(3), m_pair.group(4) or "")
        if n_a and n_b:
            standalone_notes = [n_a, n_b]
    else:
        for nm in _NOTE_TOKEN_RE.finditer(raw):
            tok = nm.group(0)
            if tok.lower() in ("a", "e", "la", "mi", "si", "do") and tok.islower():
                continue
            n_val = _normalize_parsed_note(nm.group(1), nm.group(2) or "", nm.group(3) or "")
            if n_val:
                standalone_notes.append(n_val)

    # Decide operation
    def _base(
        op: str,
        ac: dict[str, Any] | None = None,
        sc: dict[str, Any] | None = None,
        n1: str | None = None,
        n2: str | None = None,
        unres: list[str] | None = None,
    ) -> dict[str, Any]:
        return {
            "schema_version": "consulta.v1",
            "op": op,
            "acorde": ac,
            "escala": sc,
            "nota_origen": n1,
            "nota_destino": n2,
            "instrumento": instrumento,
            "afinacion": afinacion,
            "unresolved": unres or [],
        }

    if any(k in low for k in ("enarmoni", "enharmonic", "equivalente")):
        if acorde:
            return _base("enarmonias", ac=acorde)
        if standalone_notes:
            return _base("enarmonias", n1=standalone_notes[0])
        return _base("enarmonias", unres=["ambiguous_chord"])

    if any(k in low for k in ("compatib", "funciona sobre", "sirve sobre", "encaja", "pertenece a la escala", "tocar sobre")):
        if acorde and escala:
            return _base("compatibilidad_acorde_escala", ac=acorde, sc=escala)
        return _base("compatibilidad_acorde_escala", ac=acorde, sc=escala, unres=["ambiguous_scale" if not escala else "ambiguous_chord"])

    if any(k in low for k in ("intervalo", "interval", "semitonos", "distancia entre")):
        if len(standalone_notes) >= 2:
            return _base("intervalo", n1=standalone_notes[0], n2=standalone_notes[1])
        return _base("intervalo", unres=["unsupported_query"])

    if any(k in low for k in ("diapason", "traste", "posicion", "donde tocar", "fretboard", "cuerda")):
        if acorde:
            return _base("posiciones_diapason", ac=acorde)
        if escala:
            return _base("posiciones_diapason", sc=escala)
        if standalone_notes:
            return _base("posiciones_diapason", n1=standalone_notes[0])
        return _base("posiciones_diapason", unres=["unsupported_query"])

    if escala and ("escala" in low or "modo" in low or "scale" in low or acorde is None):
        return _base("escala_notas", sc=escala)

    if acorde:
        return _base("acorde_notas", ac=acorde)

    return _base("acorde_notas", unres=["out_of_domain"])


def generate_f7_synthetic_dataset(n: int = 200, seed: int = 42) -> list[dict[str, Any]]:
    """Deterministically generate n verified F7 theory Q&A evaluation items across all 6 ops."""
    rng = random.Random(seed)
    scale_types = list(SCALE_STEPS.keys())
    qualities = list(CONSULTA_CHORD_QUALITIES)
    roots = list(CANONICAL_KEYS)
    tunings_guitar = ["E_standard", "Eb_standard", "D_standard", "drop_D"]
    ops = [
        "enarmonias",
        "acorde_notas",
        "escala_notas",
        "compatibilidad_acorde_escala",
        "intervalo",
        "posiciones_diapason",
    ]

    dataset: list[dict[str, Any]] = []
    for idx in range(n):
        op = ops[idx % len(ops)]
        is_bass = (idx % 7 == 0)
        inst = "bass_4" if is_bass else "guitar_6"
        tuning = "bass_4_standard" if is_bass else rng.choice(tunings_guitar)

        consulta: dict[str, Any] = {
            "schema_version": "consulta.v1",
            "op": op,
            "acorde": None,
            "escala": None,
            "nota_origen": None,
            "nota_destino": None,
            "instrumento": inst,
            "afinacion": tuning,
            "unresolved": [],
        }

        if op == "enarmonias":
            r = rng.choice(roots)
            q = rng.choice(qualities)
            consulta["acorde"] = {"raiz": r, "calidad": q, "bajo": None}
            sym = f"{r}{CHORD_SYMBOL_SUFFIX[q]}"
            question = f"¿Cuáles son las enarmonías y acordes equivalentes de {sym}?"
        elif op == "acorde_notas":
            r = rng.choice(roots)
            q = rng.choice(qualities)
            consulta["acorde"] = {"raiz": r, "calidad": q, "bajo": None}
            sym = f"{r}{CHORD_SYMBOL_SUFFIX[q]}"
            question = f"¿Qué notas forman el acorde {sym}?"
        elif op == "escala_notas":
            r = rng.choice(roots)
            st = rng.choice(scale_types)
            consulta["escala"] = {"raiz": r, "tipo": st}
            question = f"¿Qué notas tiene la escala de {r} {SCALE_NAMES_ES[st]}?"
        elif op == "compatibilidad_acorde_escala":
            r = rng.choice(roots)
            q = rng.choice(qualities)
            st = rng.choice(scale_types)
            consulta["acorde"] = {"raiz": r, "calidad": q, "bajo": None}
            consulta["escala"] = {"raiz": r, "tipo": st}
            sym = f"{r}{CHORD_SYMBOL_SUFFIX[q]}"
            question = f"¿Es compatible el acorde {sym} con la escala de {r} {SCALE_NAMES_ES[st]}?"
        elif op == "intervalo":
            n1 = rng.choice(roots)
            n2 = rng.choice(roots)
            consulta["nota_origen"] = n1
            consulta["nota_destino"] = n2
            question = f"¿Qué intervalo hay de {n1} a {n2}?"
        else:
            n1 = rng.choice(roots)
            consulta["nota_origen"] = n1
            inst_es = "bajo de 4 cuerdas" if is_bass else f"guitarra ({tuning})"
            question = f"¿Dónde puedo tocar la nota {n1} en el diapasón de {inst_es}?"

        solved = solve_theory_query(consulta)
        dataset.append(
            {
                "id": f"f7-syn-{idx + 1:04d}",
                "question": question,
                "consulta": solved.consulta,
                "expected_answer": solved.answer,
                "answer_text_cde": solved.answer_text_cde,
                "answer_text_doremi": solved.answer_text_doremi,
            }
        )

    return dataset
