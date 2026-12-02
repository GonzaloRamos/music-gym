"""OWASP LLM01 / LLM02 / LLM06 prompt sanitizer, opaque handle mapper, and schema validator."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from app.core.config import get_settings

# Bidirectional override and invisible formatting characters (Trojan Source / LLM01)
_BIDI_AND_CONTROL_RE = re.compile(
    r"[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f"
    r"\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]"
)

# Pre-LLM PII patterns (OWASP LLM02 + Ley 25.326)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?)\d{3,4}[\s.-]?\d{3,4}(?!\w)")
_DNI_CUIT_RE = re.compile(r"(?i)\b(?:dni|cuit|cuil|pasaporte|doc(?:umento)?)\s*[:#-]?\s*\d{2,3}[.\-]?\d{3,8}[.\-]?\d?\b")
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_SELF_NAME_RE = re.compile(r"(?i)\b(?:me llamo|mi nombre es)\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+){0,2}")

# Pain / health keywords (Ley 25.326 sensitive health signal)
_PAIN_KEYWORDS_RE = re.compile(
    r"(?i)\b(dolor(?:es)?|duele|molestia(?:s)?|tendinitis|tendonitis|lesi[oó]n(?:ado|ada)?|"
    r"calambre(?:s)?|inflamaci[oó]n|t[uú]nel\s+carpiano|sobrecarga|entumecimiento|"
    r"hormigueo|pain|hurt(?:s|ing)?|ache|injury|sore(?:ness)?|wrist\s+pain|carpal)\b"
)
_PAIN_SCORE_RE = re.compile(r"(?i)\b(dolor|molestia|pain)\s*(?:de|nivel|score)?\s*\d{1,2}\s*(?:/\s*10)?\b")

# Extraction patterns (non-PII domain hints)
_MINUTES_RE = re.compile(r"(?i)\b(\d{1,3})\s*(?:min(?:utos|s)?|m\b)")
_BPM_RE = re.compile(r"(?i)\b(\d{2,3})\s*bpm\b")
_TUNING_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)\bdrop\s*d\b"), "drop_D"),
    (re.compile(r"(?i)\b(?:eb|mi\s*bemol|half\s*step\s*down|medio\s*tono\s*abajo)\b"), "Eb_standard"),
    (re.compile(r"(?i)\b(?:d\s*standard|re\s*est[aá]ndar|un\s*tono\s*abajo)\b"), "D_standard"),
    (re.compile(r"(?i)\b(?:bajo|bass)\b"), "bass_4_standard"),
]
_KEY_RE = re.compile(r"(?i)\b(?:en|tono|tonalidad|key)\s+(?:de\s+)?([A-G][b#]?)\b")

# Prompt-injection signature telemetry (logged, neutralized via XML delimiters & schema lock)
_INJECTION_PATTERNS = re.compile(
    r"(?i)(ignore\s+(?:all\s+)?previous|ignora\s+(?:las\s+)?instrucciones|system\s*prompt|"
    r"<\s*/?\s*objetivo_usuario\s*>|jailbreak|bypass\s+rls|tool_call|function_call|exec\(|os\.system)"
)

_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])(\d+(?:[.,]\d+)?)(?![A-Za-z0-9_])")


@dataclass(slots=True)
class SanitizedPrompt:
    sanitized: str
    xml_wrapped: str
    pain_detected: bool
    pii_redacted: bool
    injection_flagged: bool
    extracted_minutes: int | None
    extracted_bpm_goal: int | None
    extracted_tuning: str | None
    extracted_key: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "sanitized": self.sanitized,
            "xml_wrapped": self.xml_wrapped,
            "pain_detected": self.pain_detected,
            "pii_redacted": self.pii_redacted,
            "injection_flagged": self.injection_flagged,
            "extracted_minutes": self.extracted_minutes,
            "extracted_bpm_goal": self.extracted_bpm_goal,
            "extracted_tuning": self.extracted_tuning,
            "extracted_key": self.extracted_key,
        }


def sanitize_prompt(raw: str, max_len: int = 600) -> SanitizedPrompt:
    """Apply OWASP LLM01 + LLM02 + Ley 25.326 pre-LLM sanitization."""
    # 1. NFKC Unicode normalization
    text = unicodedata.normalize("NFKC", raw or "")
    # 2. Strip control & bidirectional override characters
    text = _BIDI_AND_CONTROL_RE.sub("", text)
    # Collapse excess whitespace
    text = re.sub(r"\s+", " ", text).strip()

    injection_flagged = bool(_INJECTION_PATTERNS.search(text))

    # 3. Extract safe domain hints before redaction
    extracted_minutes: int | None = None
    m_min = _MINUTES_RE.search(text)
    if m_min:
        val = int(m_min.group(1))
        if 5 <= val <= 180:
            extracted_minutes = val

    extracted_bpm_goal: int | None = None
    m_bpm = _BPM_RE.search(text)
    if m_bpm:
        val = int(m_bpm.group(1))
        if 30 <= val <= 350:
            extracted_bpm_goal = val

    extracted_tuning: str | None = None
    for pat, tuning_name in _TUNING_PATTERNS:
        if pat.search(text):
            extracted_tuning = tuning_name
            break

    extracted_key: str | None = None
    m_key = _KEY_RE.search(text)
    if m_key:
        k = m_key.group(1)
        extracted_key = k[0].upper() + k[1:]

    # 4. Pre-LLM PII redaction (OWASP LLM02)
    pii_redacted = False
    for pat, repl in (
        (_EMAIL_RE, "[EMAIL_REDACTED]"),
        (_DNI_CUIT_RE, "[ID_REDACTED]"),
        (_URL_RE, "[URL_REDACTED]"),
        (_SELF_NAME_RE, "soy [NAME_REDACTED]"),
        (_PHONE_RE, "[PHONE_REDACTED]"),
    ):
        new_text, count = pat.subn(repl, text)
        if count > 0:
            pii_redacted = True
            text = new_text

    # 5. Ley 25.326 health / pain detection & raw pain score redaction
    pain_detected = bool(_PAIN_KEYWORDS_RE.search(text))
    if pain_detected:
        text = _PAIN_SCORE_RE.sub("[PAIN_SIGNAL_REDACTED]", text)

    # 6. Hard length cap
    if len(text) > max_len:
        text = text[:max_len].rstrip()

    # 7. XML delimiter wrapping with escaping so user text cannot close <objetivo_usuario>
    escaped = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    xml_wrapped = f"<objetivo_usuario>{escaped}</objetivo_usuario>"

    return SanitizedPrompt(
        sanitized=text,
        xml_wrapped=xml_wrapped,
        pain_detected=pain_detected,
        pii_redacted=pii_redacted,
        injection_flagged=injection_flagged,
        extracted_minutes=extracted_minutes,
        extracted_bpm_goal=extracted_bpm_goal,
        extracted_tuning=extracted_tuning,
        extracted_key=extracted_key,
    )


def build_opaque_candidate_map(
    exercises: list[dict[str, Any]],
    *,
    pain_restricted: bool = False,
    max_candidates: int = 60,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Map up to 60 tenant-scoped catalog exercises to opaque handles c01..c60 (OWASP LLM01).

    Real UUIDs, tenant_ids, and internal metadata are NEVER exposed to the LLM.
    If pain_restricted is True, high_load exercises are stripped pre-LLM (I11 safety).
    """
    filtered = [
        ex for ex in exercises if not (pain_restricted and bool(ex.get("high_load", False)))
    ][:max_candidates]

    handle_map: dict[str, dict[str, Any]] = {}
    llm_catalog_view: list[dict[str, Any]] = []
    for idx, ex in enumerate(filtered, start=1):
        handle = f"c{idx:02d}"
        handle_map[handle] = ex
        llm_catalog_view.append(
            {
                "candidate": handle,
                "label": str(ex.get("label", ""))[:60],
                "phase_default": ex.get("phase_default", "core"),
                "technique": ex.get("technique", "alt_picking"),
                "level": ex.get("level", "intermediate"),
                "instrument": ex.get("instrument", "guitar_6"),
                "primary_hand": ex.get("primary_hand", "both"),
                "high_load": bool(ex.get("high_load", False)),
            }
        )
    return handle_map, llm_catalog_view


def verify_coaching_numbers(text: str, allowed_numbers: set[float | int]) -> bool:
    """Verify every numeric literal in F3 post-session coaching text is grounded in solver metrics."""
    if not text or not text.strip():
        return False
    allowed_floats = {round(float(n), 2) for n in allowed_numbers}
    allowed_ints = {int(round(float(n))) for n in allowed_numbers}
    for match in _NUMBER_RE.finditer(text):
        raw = match.group(1).replace(",", ".")
        try:
            num = float(raw)
        except ValueError:
            return False
        if round(num, 2) in allowed_floats:
            continue
        if num.is_integer() and int(num) in allowed_ints:
            continue
        # Tolerate rounding within 0.05 (e.g. 5.5 vs 5.50)
        if any(abs(num - a) <= 0.05 for a in allowed_floats):
            continue
        return False
    return True


@lru_cache(maxsize=8)
def load_contract_schema(schema_filename: str) -> dict[str, Any]:
    path: Path = get_settings().contracts_dir / "schemas" / schema_filename
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=8)
def get_schema_validator(schema_filename: str) -> Draft202012Validator:
    return Draft202012Validator(load_contract_schema(schema_filename))


def validate_against_schema(payload: dict[str, Any], schema_filename: str) -> list[str]:
    """Validate an object strictly against a frozen JSON Schema in contracts/schemas/."""
    validator = get_schema_validator(schema_filename)
    errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    return [f"{'.'.join(str(p) for p in err.path) or '$'}: {err.message}" for err in errors]
