"""Deterministic music theory primitives: pitch, spelling, scales, chords, intervals, Roman degrees."""

from __future__ import annotations

import re
from typing import Any

LETTERS: tuple[str, ...] = ("C", "D", "E", "F", "G", "A", "B")
LETTER_INDEX: dict[str, int] = {ltr: i for i, ltr in enumerate(LETTERS)}
NATURAL_PC: dict[str, int] = {
    "C": 0,
    "D": 2,
    "E": 4,
    "F": 5,
    "G": 7,
    "A": 9,
    "B": 11,
}

LETTER_TO_DOREMI: dict[str, str] = {
    "C": "Do",
    "D": "Re",
    "E": "Mi",
    "F": "Fa",
    "G": "Sol",
    "A": "La",
    "B": "Si",
}
DOREMI_TO_LETTER: dict[str, str] = {v.lower(): k for k, v in LETTER_TO_DOREMI.items()}

CANONICAL_KEYS: tuple[str, ...] = (
    "C",
    "Db",
    "D",
    "Eb",
    "E",
    "F",
    "Gb",
    "G",
    "Ab",
    "A",
    "Bb",
    "B",
)

SHARP_PC_SPELL: tuple[tuple[str, int], ...] = (
    ("C", 0),
    ("C", 1),
    ("D", 0),
    ("D", 1),
    ("E", 0),
    ("F", 0),
    ("F", 1),
    ("G", 0),
    ("G", 1),
    ("A", 0),
    ("A", 1),
    ("B", 0),
)

FLAT_PC_SPELL: tuple[tuple[str, int], ...] = (
    ("C", 0),
    ("D", -1),
    ("D", 0),
    ("E", -1),
    ("E", 0),
    ("F", 0),
    ("G", -1),
    ("G", 0),
    ("A", -1),
    ("A", 0),
    ("B", -1),
    ("B", 0),
)

FLAT_KEYS: frozenset[str] = frozenset({"F", "Bb", "Eb", "Ab", "Db", "Gb", "Cb"})

ACC_INT_TO_STR: dict[int, str] = {-2: "bb", -1: "b", 0: "", 1: "#", 2: "##"}
ACC_INT_TO_MEI: dict[int, str] = {-2: "ff", -1: "f", 0: "", 1: "s", 2: "ss"}
MEI_ACC_TO_INT: dict[str, int] = {
    "": 0,
    "n": 0,
    "s": 1,
    "ss": 2,
    "x": 2,
    "f": -1,
    "ff": -2,
}

# All 14 scales from consulta.v1.json
SCALE_STEPS: dict[str, tuple[int, ...]] = {
    "ionian": (2, 2, 1, 2, 2, 2, 1),
    "dorian": (2, 1, 2, 2, 2, 1, 2),
    "phrygian": (1, 2, 2, 2, 1, 2, 2),
    "lydian": (2, 2, 2, 1, 2, 2, 1),
    "mixolydian": (2, 2, 1, 2, 2, 1, 2),
    "aeolian": (2, 1, 2, 2, 1, 2, 2),
    "locrian": (1, 2, 2, 1, 2, 2, 2),
    "melodic_minor": (2, 1, 2, 2, 2, 2, 1),
    "harmonic_minor": (2, 1, 2, 2, 1, 3, 1),
    "diminished_hw": (1, 2, 1, 2, 1, 2, 1, 2),
    "diminished_wh": (2, 1, 2, 1, 2, 1, 2, 1),
    "whole_tone": (2, 2, 2, 2, 2, 2),
    "pentatonic_minor": (3, 2, 2, 3, 2),
    "pentatonic_major": (2, 2, 3, 2, 3),
}

HEPTATONIC_SCALES: frozenset[str] = frozenset(
    {
        "ionian",
        "dorian",
        "phrygian",
        "lydian",
        "mixolydian",
        "aeolian",
        "locrian",
        "melodic_minor",
        "harmonic_minor",
    }
)

# All 12 chord qualities from consulta.v1.json plus internal helpers (madd9, sus4, 5)
# Values are tuples of (semitones_from_root, diatonic_degree_offset)
CHORD_FORMULAS: dict[str, tuple[tuple[int, int], ...]] = {
    "maj": ((0, 0), (4, 2), (7, 4)),
    "m": ((0, 0), (3, 2), (7, 4)),
    "7": ((0, 0), (4, 2), (7, 4), (10, 6)),
    "maj7": ((0, 0), (4, 2), (7, 4), (11, 6)),
    "m7": ((0, 0), (3, 2), (7, 4), (10, 6)),
    "m7b5": ((0, 0), (3, 2), (6, 4), (10, 6)),
    "dim7": ((0, 0), (3, 2), (6, 4), (9, 6)),
    "aug": ((0, 0), (4, 2), (8, 4)),
    "add9": ((0, 0), (4, 2), (7, 4), (2, 1)),
    "7b9": ((0, 0), (4, 2), (7, 4), (10, 6), (1, 1)),
    "6": ((0, 0), (4, 2), (7, 4), (9, 5)),
    "m6": ((0, 0), (3, 2), (7, 4), (9, 5)),
    "madd9": ((0, 0), (3, 2), (7, 4), (2, 1)),
}

CONSULTA_CHORD_QUALITIES: tuple[str, ...] = (
    "maj",
    "m",
    "7",
    "maj7",
    "m7",
    "m7b5",
    "dim7",
    "aug",
    "add9",
    "7b9",
    "6",
    "m6",
)

CHORD_SYMBOL_SUFFIX: dict[str, str] = {
    "maj": "",
    "m": "m",
    "7": "7",
    "maj7": "maj7",
    "m7": "m7",
    "m7b5": "m7b5",
    "dim7": "dim7",
    "aug": "aug",
    "add9": "add9",
    "7b9": "7b9",
    "6": "6",
    "m6": "m6",
    "madd9": "m(add9)",
}

# Mapping (diatonic_step_1_based, semitones) -> (spanish_name, short_code)
INTERVAL_TABLE: dict[tuple[int, int], tuple[str, str]] = {
    (1, 0): ("unísono justo", "P1"),
    (1, 1): ("unísono aumentado", "A1"),
    (2, 0): ("segunda disminuida", "d2"),
    (2, 1): ("segunda menor", "m2"),
    (2, 2): ("segunda mayor", "M2"),
    (2, 3): ("segunda aumentada", "A2"),
    (3, 2): ("tercera disminuida", "d3"),
    (3, 3): ("tercera menor", "m3"),
    (3, 4): ("tercera mayor", "M3"),
    (3, 5): ("tercera aumentada", "A3"),
    (4, 4): ("cuarta disminuida", "d4"),
    (4, 5): ("cuarta justa", "P4"),
    (4, 6): ("cuarta aumentada", "A4"),
    (5, 6): ("quinta disminuida", "d5"),
    (5, 7): ("quinta justa", "P5"),
    (5, 8): ("quinta aumentada", "A5"),
    (6, 7): ("sexta disminuida", "d6"),
    (6, 8): ("sexta menor", "m6"),
    (6, 9): ("sexta mayor", "M6"),
    (6, 10): ("sexta aumentada", "A6"),
    (7, 9): ("séptima disminuida", "d7"),
    (7, 10): ("séptima menor", "m7"),
    (7, 11): ("séptima mayor", "M7"),
}

SEMITONE_FALLBACK_INTERVAL: dict[int, tuple[str, str]] = {
    0: ("unísono justo", "P1"),
    1: ("segunda menor", "m2"),
    2: ("segunda mayor", "M2"),
    3: ("tercera menor", "m3"),
    4: ("tercera mayor", "M3"),
    5: ("cuarta justa", "P4"),
    6: ("tritono (cuarta aumentada / quinta disminuida)", "TT"),
    7: ("quinta justa", "P5"),
    8: ("sexta menor", "m6"),
    9: ("sexta mayor", "M6"),
    10: ("séptima menor", "m7"),
    11: ("séptima mayor", "M7"),
}

_NOTE_RE = re.compile(
    r"^(Do|Re|Mi|Fa|Sol|La|Si|[A-Ga-g])\s*(##|bb|x|♯♯|♭♭|#|b|♯|♭)?$",
    re.IGNORECASE,
)


def _signed_mod12(delta: int) -> int:
    d = delta % 12
    return d - 12 if d > 6 else d


def parse_note_name(note: str) -> tuple[str, int, int]:
    """Parse a CDE or Do-Re-Mi note string into (letter, acc_int, pitch_class)."""
    cleaned = note.strip()
    m = _NOTE_RE.match(cleaned)
    if not m:
        raise ValueError(f"Invalid note name: {note!r}")
    raw_name, raw_acc = m.group(1), m.group(2) or ""
    low = raw_name.lower()
    if low in DOREMI_TO_LETTER:
        letter = DOREMI_TO_LETTER[low]
    else:
        letter = raw_name.upper()
    acc_map = {
        "": 0,
        "#": 1,
        "♯": 1,
        "##": 2,
        "x": 2,
        "♯♯": 2,
        "b": -1,
        "♭": -1,
        "bb": -2,
        "♭♭": -2,
    }
    acc = acc_map[raw_acc]
    pc = (NATURAL_PC[letter] + acc) % 12
    return letter, acc, pc


def format_note_cde(letter: str, acc: int) -> str:
    return f"{letter}{ACC_INT_TO_STR[acc]}"


def format_note_doremi(letter: str, acc: int) -> str:
    return f"{LETTER_TO_DOREMI[letter]}{ACC_INT_TO_STR[acc]}"


def cde_to_doremi(note_cde: str) -> str:
    letter, acc, _ = parse_note_name(note_cde)
    return format_note_doremi(letter, acc)


def note_to_pc(note: str) -> int:
    return parse_note_name(note)[2]


def normalize_key_name(key: str) -> str:
    """Normalize a key name to one of the 12 canonical manifest.v1 keys."""
    if not key or key == "auto":
        return "A"
    _, _, pc = parse_note_name(key)
    return CANONICAL_KEYS[pc]


def prefer_flats_for_key(key: str) -> bool:
    return key in FLAT_KEYS or "b" in key


def midi_to_mei_pitch(
    midi: int,
    prefer_flat: bool = False,
    pc_spelling: dict[int, tuple[str, int]] | None = None,
) -> tuple[str, int, str]:
    """Convert MIDI pitch number to MEI (pname, oct, acc) using exact sounding octave."""
    pc = midi % 12
    if pc_spelling and pc in pc_spelling:
        letter, acc = pc_spelling[pc]
    else:
        table = FLAT_PC_SPELL if prefer_flat else SHARP_PC_SPELL
        letter, acc = table[pc]
    octv = (midi - acc - NATURAL_PC[letter]) // 12 - 1
    return letter.lower(), octv, ACC_INT_TO_MEI[acc]


def mei_pitch_to_midi(pname: str, octv: int, acc: str = "") -> int:
    """Convert MEI (pname, oct, acc) to exact MIDI pitch number."""
    letter = pname.upper()
    if letter not in NATURAL_PC:
        raise ValueError(f"Invalid MEI pname: {pname!r}")
    if acc not in MEI_ACC_TO_INT:
        raise ValueError(f"Invalid MEI accidental: {acc!r}")
    return NATURAL_PC[letter] + (octv + 1) * 12 + MEI_ACC_TO_INT[acc]


def _spell_pc_with_letter(target_pc: int, letter: str) -> tuple[str, int]:
    acc = _signed_mod12(target_pc - NATURAL_PC[letter])
    if acc < -2 or acc > 2:
        # Fallback to simplest enharmonic if triple accidental would be needed
        for cand_l, cand_a in FLAT_PC_SPELL:
            if (NATURAL_PC[cand_l] + cand_a) % 12 == target_pc:
                return cand_l, cand_a
    return letter, acc


def spell_scale(root: str, scale_type: str) -> dict[str, Any]:
    """Compute pitch classes and strict orthographic spelling for any supported scale."""
    if scale_type not in SCALE_STEPS:
        raise ValueError(f"Unsupported scale type: {scale_type!r}")
    root_letter, root_acc, root_pc = parse_note_name(root)
    steps = SCALE_STEPS[scale_type]
    pcs: list[int] = [root_pc]
    acc_pc = root_pc
    for step in steps[:-1]:
        acc_pc = (acc_pc + step) % 12
        pcs.append(acc_pc)

    root_idx = LETTER_INDEX[root_letter]
    spelled: list[tuple[str, int]] = []

    if scale_type in HEPTATONIC_SCALES:
        for i, pc in enumerate(pcs):
            letter = LETTERS[(root_idx + i) % 7]
            spelled.append(_spell_pc_with_letter(pc, letter))
    elif scale_type == "pentatonic_major":
        # Degrees 0, 1, 2, 4, 5 of Ionian
        deg_offsets = (0, 1, 2, 4, 5)
        for deg, pc in zip(deg_offsets, pcs):
            letter = LETTERS[(root_idx + deg) % 7]
            spelled.append(_spell_pc_with_letter(pc, letter))
    elif scale_type == "pentatonic_minor":
        # Degrees 0, 2, 3, 4, 6 of Aeolian
        deg_offsets = (0, 2, 3, 4, 6)
        for deg, pc in zip(deg_offsets, pcs):
            letter = LETTERS[(root_idx + deg) % 7]
            spelled.append(_spell_pc_with_letter(pc, letter))
    else:
        # Symmetric scales (diminished_hw, diminished_wh, whole_tone)
        use_flat = root_acc < 0 or root in FLAT_KEYS
        table = FLAT_PC_SPELL if use_flat else SHARP_PC_SPELL
        for i, pc in enumerate(pcs):
            if i == 0:
                spelled.append((root_letter, root_acc))
            else:
                spelled.append(table[pc])

    notes_cde = [format_note_cde(l, a) for l, a in spelled]
    notes_doremi = [format_note_doremi(l, a) for l, a in spelled]
    distinct_letters = len({l for l, _ in spelled})
    pc_spelling = {pc: pair for pc, pair in zip(pcs, spelled)}

    return {
        "root": format_note_cde(root_letter, root_acc),
        "scale_type": scale_type,
        "pitch_classes": pcs,
        "notes_cde": notes_cde,
        "notes_doremi": notes_doremi,
        "distinct_letter_count": distinct_letters,
        "pc_spelling": pc_spelling,
    }


def spell_chord(root: str, quality: str, bass: str | None = None) -> dict[str, Any]:
    """Spell chord tones from root + quality (+ optional slash bass)."""
    if quality not in CHORD_FORMULAS:
        raise ValueError(f"Unsupported chord quality: {quality!r}")
    root_letter, root_acc, root_pc = parse_note_name(root)
    root_idx = LETTER_INDEX[root_letter]
    formula = CHORD_FORMULAS[quality]

    pcs: list[int] = []
    spelled: list[tuple[str, int]] = []
    for semi, deg_off in formula:
        pc = (root_pc + semi) % 12
        letter = LETTERS[(root_idx + deg_off) % 7]
        l_sp, a_sp = _spell_pc_with_letter(pc, letter)
        pcs.append(pc)
        spelled.append((l_sp, a_sp))

    bass_cde: str | None = None
    if bass:
        b_l, b_a, b_pc = parse_note_name(bass)
        bass_cde = format_note_cde(b_l, b_a)
        if b_pc not in pcs:
            pcs.append(b_pc)
            spelled.append((b_l, b_a))

    root_cde = format_note_cde(root_letter, root_acc)
    suffix = CHORD_SYMBOL_SUFFIX[quality]
    symbol = f"{root_cde}{suffix}" + (f"/{bass_cde}" if bass_cde and bass_cde != root_cde else "")

    return {
        "root": root_cde,
        "quality": quality,
        "bass": bass_cde,
        "symbol": symbol,
        "pitch_classes": pcs,
        "notes_cde": [format_note_cde(l, a) for l, a in spelled],
        "notes_doremi": [format_note_doremi(l, a) for l, a in spelled],
    }


def enharmonic_root_spellings(note: str) -> list[str]:
    """Return enharmonic spellings (up to double accidental) of a pitch class, excluding the input."""
    orig_letter, orig_acc, target_pc = parse_note_name(note)
    orig_str = format_note_cde(orig_letter, orig_acc)
    cands: list[tuple[int, int, str]] = []
    for idx, letter in enumerate(LETTERS):
        diff = _signed_mod12(target_pc - NATURAL_PC[letter])
        if -2 <= diff <= 2:
            s = format_note_cde(letter, diff)
            if s != orig_str:
                cands.append((abs(diff), idx, s))
    cands.sort(key=lambda t: (t[0], t[1]))
    return [c[2] for c in cands]


def enharmonic_chord_analysis(
    root: str,
    quality: str,
    bass: str | None = None,
) -> dict[str, Any]:
    """Compute chord tones, enharmonic root re-spellings, and equivalent chords sharing exact pitch classes."""
    base = spell_chord(root, quality, bass)
    base_pc_set = frozenset(base["pitch_classes"])
    suffix = CHORD_SYMBOL_SUFFIX[quality]
    bass_label = base["bass"] or base["root"]

    enharmonic_spellings = [
        f"{alt_root}{suffix}" + (f"/{base['bass']}" if base["bass"] else "")
        for alt_root in enharmonic_root_spellings(root)
    ]

    # Search canonical 12 roots x 12 consulta qualities for exact pitch-class-set equivalents
    equivalent_chords: list[str] = []
    seen_equiv: set[str] = set()
    root_pc = note_to_pc(root)
    for cand_root in CANONICAL_KEYS:
        cand_pc = note_to_pc(cand_root)
        for cand_qual in CONSULTA_CHORD_QUALITIES:
            if cand_pc == root_pc and cand_qual == quality:
                continue
            cand_pcs = frozenset((cand_pc + semi) % 12 for semi, _ in CHORD_FORMULAS[cand_qual])
            if cand_pcs == base_pc_set:
                cand_sym = f"{cand_root}{CHORD_SYMBOL_SUFFIX[cand_qual]}"
                if cand_root != bass_label:
                    cand_sym = f"{cand_sym}/{bass_label}"
                if cand_sym not in seen_equiv:
                    seen_equiv.add(cand_sym)
                    equivalent_chords.append(cand_sym)

    return {
        "symbol": base["symbol"],
        "pitch_classes": base["pitch_classes"],
        "notes_cde": base["notes_cde"],
        "notes_doremi": base["notes_doremi"],
        "enharmonic_spellings": enharmonic_spellings,
        "equivalent_chords_same_pcs": equivalent_chords,
    }


def check_chord_scale_compatibility(
    chord_root: str,
    chord_quality: str,
    scale_root: str,
    scale_type: str,
    chord_bass: str | None = None,
) -> dict[str, Any]:
    """Verify I9 harmonic coherence: chord pitch classes subset of scale pitch classes."""
    chord = spell_chord(chord_root, chord_quality, chord_bass)
    scale = spell_scale(scale_root, scale_type)
    scale_pc_set = set(scale["pitch_classes"])
    missing_pcs = [pc for pc in chord["pitch_classes"] if pc not in scale_pc_set]
    missing_cde = [
        note
        for note, pc in zip(chord["notes_cde"], chord["pitch_classes"])
        if pc not in scale_pc_set
    ]
    missing_doremi = [cde_to_doremi(n) for n in missing_cde]
    return {
        "compatible": len(missing_pcs) == 0,
        "chord_symbol": chord["symbol"],
        "chord_pitch_classes": chord["pitch_classes"],
        "chord_notes_cde": chord["notes_cde"],
        "chord_notes_doremi": chord["notes_doremi"],
        "scale_root": scale["root"],
        "scale_type": scale_type,
        "scale_pitch_classes": scale["pitch_classes"],
        "scale_notes_cde": scale["notes_cde"],
        "scale_notes_doremi": scale["notes_doremi"],
        "missing_pitch_classes": missing_pcs,
        "missing_notes_cde": missing_cde,
        "missing_notes_doremi": missing_doremi,
    }


def compute_interval(note_from: str, note_to: str) -> dict[str, Any]:
    """Compute exact ascending diatonic + chromatic interval between two note names."""
    l1, a1, pc1 = parse_note_name(note_from)
    l2, a2, pc2 = parse_note_name(note_to)
    semitones = (pc2 - pc1) % 12
    step = ((LETTER_INDEX[l2] - LETTER_INDEX[l1]) % 7) + 1
    name_es, short = INTERVAL_TABLE.get(
        (step, semitones),
        SEMITONE_FALLBACK_INTERVAL[semitones],
    )
    return {
        "from_cde": format_note_cde(l1, a1),
        "to_cde": format_note_cde(l2, a2),
        "from_doremi": format_note_doremi(l1, a1),
        "to_doremi": format_note_doremi(l2, a2),
        "semitones": semitones,
        "diatonic_step": step,
        "interval_name_es": name_es,
        "interval_short": short,
    }


_ROMAN_RE = re.compile(
    r"^(b|#)?(VII|VI|IV|V|III|II|I|vii|vi|iv|v|iii|ii|i)(.*)$"
)
_ROMAN_DEGREE_SEMITONES: dict[str, int] = {
    "I": 0,
    "II": 2,
    "III": 4,
    "IV": 5,
    "V": 7,
    "VI": 9,
    "VII": 11,
}


def resolve_roman_degree(
    key: str,
    degree: str,
    base_octave: int = 3,
    is_minor_context: bool = False,
) -> dict[str, Any]:
    """Resolve a Roman numeral harmony degree relative to key into manifest.v1 harmony_chords item."""
    m = _ROMAN_RE.match(degree.strip())
    if not m:
        raise ValueError(f"Unsupported Roman degree: {degree!r}")
    acc_str, roman, tail = m.group(1) or "", m.group(2), m.group(3).strip()
    is_lower = roman.islower()
    upper_roman = roman.upper()

    key_norm = normalize_key_name(key)
    key_pc = note_to_pc(key_norm)
    deg_semi = _ROMAN_DEGREE_SEMITONES[upper_roman]
    if acc_str == "b":
        deg_semi -= 1
    elif acc_str == "#":
        deg_semi += 1
    root_pc = (key_pc + deg_semi) % 12

    use_flat = prefer_flats_for_key(key_norm) or acc_str == "b" or is_minor_context
    table = FLAT_PC_SPELL if use_flat else SHARP_PC_SPELL
    root_letter, root_acc = table[root_pc]
    root_cde = format_note_cde(root_letter, root_acc)

    # Determine chord quality (respect Roman case BEFORE direct table match for add9/7/6)
    if tail in ("", "M"):
        quality = "m" if is_lower else "maj"
    elif tail == "7":
        quality = "m7" if is_lower else "7"
    elif tail == "add9":
        quality = "madd9" if is_lower else "add9"
    elif tail == "6":
        quality = "m6" if is_lower else "6"
    elif tail in CHORD_FORMULAS:
        quality = tail
    elif tail in ("°", "dim", "o"):
        quality = "dim7"
    elif tail in ("ø", "ø7", "m7b5"):
        quality = "m7b5"
    else:
        quality = "m" if is_lower else "maj"

    chord_info = spell_chord(root_cde, quality)
    # Build voiced MIDI notes in [36..67] sorted ascending for clean ergonomic arpeggios
    root_midi = (base_octave + 1) * 12 + root_pc
    while root_midi < 36:
        root_midi += 12
    while root_midi > 55:
        root_midi -= 12

    midi_notes: list[int] = []
    for semi, _ in CHORD_FORMULAS[quality]:
        n = root_midi + (semi if semi >= 0 else semi + 12)
        if semi in (1, 2) and midi_notes:
            # 9th / b9 voiced an octave above root
            n = root_midi + 12 + semi
        if n > 96:
            n -= 12
        midi_notes.append(n)
    midi_notes.sort()

    return {
        "degree": degree,
        "symbol": chord_info["symbol"],
        "midi_notes": midi_notes,
        "root": root_cde,
        "quality": quality,
        "pitch_classes": chord_info["pitch_classes"],
    }


def scale_midi_pitches(
    root: str,
    scale_type: str,
    low_midi: int,
    high_midi: int,
) -> list[int]:
    """Generate sorted MIDI pitches belonging to (root, scale_type) within [low_midi, high_midi]."""
    info = spell_scale(root, scale_type)
    pc_set = set(info["pitch_classes"])
    return [m for m in range(low_midi, high_midi + 1) if (m % 12) in pc_set]
