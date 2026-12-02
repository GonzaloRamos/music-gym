"""OWASP LLM01/LLM02 pre-LLM input sanitizer, Ley 25.326 pain detector, and F3 numeric grounding check."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

# Strip control chars (except normal space) and Unicode bidi/zero-width spoofing chars
_BIDI_AND_CONTROL_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f"
    r"\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]"
)

# PII patterns (email, phone, DNI/CUIT/CUIL, long card-like numbers)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_CUIT_RE = re.compile(r"\b(?:20|23|24|27|30|33|34)-?\d{8}-?\d\b")
_DNI_RE = re.compile(r"\b(?:dni|doc(?:umento)?)\s*[:#]?\s*\d{1,2}\.?\d{3}\.?\d{3}\b", re.IGNORECASE)
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?)\d{3,4}[\s.-]?\d{4}(?!\d)")

# Pain / paresthesia / injury signals (es-AR + pt-BR + en)
_PAIN_RE = re.compile(
    r"\b("
    r"dolor(?:es)?|duele|doliendo|molestia(?:s)?|molesta(?:ndo)?|hormigueo|adormecimiento|"
    r"tendinitis|tenosinovitis|calambre(?:s)?|lesi[oó]n|lastimad[oa]|pinchazo|inflamaci[oó]n|"
    r"pain|hurts?|aching|ache|tingling|numbness|cramps?|injury|tendonitis|sore\s+wrist"
    r")\b",
    re.IGNORECASE,
)

# Duration / BPM / tuning extraction
_HOURS_RE = re.compile(r"\b(\d+(?:[.,]5)?)\s*(?:hs?|horas?|hours?)\b", re.IGNORECASE)
_MINUTES_RE = re.compile(r"\b(\d{1,3})\s*(?:min(?:utos?|s)?|m\b|minutes?)\b", re.IGNORECASE)
_BPM_RE = re.compile(r"\b(\d{2,3})\s*(?:bpm|ppm|negra)\b", re.IGNORECASE)
_BPM_ALT_RE = re.compile(r"\b(?:llegar\s+a|meta\s+de|objetivo\s+de|a)\s+(\d{2,3})\s+(?:en\s+)?(?:semicorcheas|tresillos|corcheas|bpm)\b", re.IGNORECASE)

# Numeric token extractor for F3 grounding check
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])(\d+(?:[.,]\d+)?)")


def sanitize_user_prompt(raw: str, max_len: int = 600) -> dict[str, Any]:
    """Sanitize untrusted user text prior to LLM wrapping (OWASP LLM01 + LLM02 + Ley 25.326).

    Returns:
        {
            "sanitized": str,
            "pain_detected": bool,
            "extracted_minutes": int | None,
            "extracted_bpm_goal": int | None,
            "extracted_tuning": str | None,
            "pii_redacted": bool,
        }
    """
    text = unicodedata.normalize("NFKC", raw or "")
    text = _BIDI_AND_CONTROL_RE.sub("", text)
    # Neutralize XML tags so user text cannot break out of <objetivo_usuario> delimiters
    text = text.replace("<", " ").replace(">", " ")
    text = re.sub(r"\s+", " ", text).strip()

    # Extract domain parameters before redaction (safe numeric/tuning hints)
    pain_detected = bool(_PAIN_RE.search(text))

    extracted_minutes: int | None = None
    m_min = _MINUTES_RE.search(text)
    if m_min:
        val = int(m_min.group(1))
        if 5 <= val <= 240:
            extracted_minutes = val
    else:
        m_hr = _HOURS_RE.search(text)
        if m_hr:
            val_h = float(m_hr.group(1).replace(",", "."))
            extracted_minutes = int(round(val_h * 60))

    extracted_bpm_goal: int | None = None
    m_bpm = _BPM_RE.search(text) or _BPM_ALT_RE.search(text)
    if m_bpm:
        bpm_val = int(m_bpm.group(1))
        if 30 <= bpm_val <= 300:
            extracted_bpm_goal = bpm_val

    extracted_tuning: str | None = None
    low = text.lower()
    if re.search(r"\bdrop\s*d\b", low):
        extracted_tuning = "drop_D"
    elif re.search(r"\b(bajo|bass|4\s*cuerdas)\b", low):
        extracted_tuning = "bass_4_standard"
    elif re.search(r"\b(eb|mi\s*bemol|medio\s*tono\s*abajo|half\s*step\s*down)\b", low):
        extracted_tuning = "Eb_standard"
    elif re.search(r"\b(d\s*standard|d\s*est[aá]ndar|re\s*est[aá]ndar|un\s*tono\s*abajo)\b", low):
        extracted_tuning = "D_standard"
    elif re.search(r"\b(e\s*standard|afinaci[oó]n\s*est[aá]ndar|mi\s*est[aá]ndar)\b", low):
        extracted_tuning = "E_standard"

    # Redact PII (emails, CUIT, DNI, phones) before any LLM prompt
    pii_redacted = False
    for pattern in (_EMAIL_RE, _CUIT_RE, _DNI_RE, _PHONE_RE):
        new_text, count = pattern.subn("[REDACTADO]", text)
        if count > 0:
            pii_redacted = True
            text = new_text

    # Redact sensitive health/pain mentions from outbound LLM prompt text (Ley 25.326)
    if pain_detected:
        text = _PAIN_RE.sub("[restriccion_confort]", text)

    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        text = text[:max_len].rstrip()

    return {
        "sanitized": text,
        "pain_detected": pain_detected,
        "extracted_minutes": extracted_minutes,
        "extracted_bpm_goal": extracted_bpm_goal,
        "extracted_tuning": extracted_tuning,
        "pii_redacted": pii_redacted,
    }


def verify_numeric_grounding(text: str, allowed_numbers: set[float | int]) -> bool:
    """Verify F3 coaching guardrail: every numeric value in text must appear in allowed_numbers."""
    if not text:
        return True
    allowed_floats = [float(x) for x in allowed_numbers]
    for m in _NUMBER_RE.finditer(text):
        raw_num = m.group(1).replace(",", ".")
        try:
            val = float(raw_num)
        except ValueError:
            return False
        if not any(abs(val - ref) <= 1e-2 for ref in allowed_floats):
            return False
    return True
