"""ADR-16 Runtime AI Configuration Store & Active Fallback Chain Derivation."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.core.config import Settings, get_settings


def compute_fallback_chain_and_level(
    cfg_row: dict[str, Any],
    *,
    gemini_configured: bool,
    ollama_reachable: bool,
) -> tuple[list[str], str]:
    """Compute exact ADR-16 active fallback chain and effective degradation level (L0|L1|L2)."""
    kill_switch = bool(cfg_row.get("kill_switch_active", False))
    override = str(cfg_row.get("degradation_override", "auto"))
    mode = str(cfg_row.get("execution_mode", "hybrid_gemini"))
    active_ollama = str(cfg_row.get("active_ollama_model", "qwen2.5:1.5b"))
    gem_primary = str(cfg_row.get("gemini_primary_model", "gemini-2.5-flash"))
    gem_fallback = str(cfg_row.get("gemini_fallback_model", "gemini-2.5-flash-lite"))

    if kill_switch or override == "L2":
        return ["deterministic:l2-template"], "L2"

    if mode == "full_local":
        chain = [f"ollama:{active_ollama}", "deterministic:l2-template"]
        if override in ("L0", "L1"):
            return chain, override
        level = "L0" if ollama_reachable else "L2"
        return chain, level

    # hybrid_gemini
    if override == "L1":
        chain = [
            f"gemini:{gem_fallback}",
            f"ollama:{active_ollama}",
            "deterministic:l2-template",
        ]
        return chain, "L1"

    chain = [
        f"gemini:{gem_primary}",
        f"gemini:{gem_fallback}",
        f"ollama:{active_ollama}",
        "deterministic:l2-template",
    ]
    if override == "L0":
        return chain, "L0"
    if gemini_configured:
        return chain, "L0"
    if ollama_reachable:
        return chain, "L1"
    return chain, "L2"


def format_ai_config_response(
    cfg_row: dict[str, Any],
    *,
    settings: Settings | None = None,
    ollama_reachable: bool = False,
    gemini_configured: bool | None = None,
    gemini_key_source: str | None = None,
    gemini_key_hint: str | None = None,
    gemini_key_updated_at: str | None = None,
) -> dict[str, Any]:
    """Serialize runtime AI config with dynamic H12 Gemini vault status."""
    st = settings or get_settings()
    is_gemini_configured = (
        gemini_configured if gemini_configured is not None else st.gemini_api_key_configured
    )
    key_source = gemini_key_source or ("env" if is_gemini_configured else "none")
    chain, effective_level = compute_fallback_chain_and_level(
        cfg_row,
        gemini_configured=is_gemini_configured,
        ollama_reachable=ollama_reachable,
    )
    updated_at = cfg_row.get("updated_at")
    if isinstance(updated_at, datetime):
        updated_iso = updated_at.astimezone(timezone.utc).isoformat()
    elif isinstance(updated_at, str):
        updated_iso = updated_at
    else:
        updated_iso = datetime.now(timezone.utc).isoformat()

    return {
        "schema_version": "ai_config.v1",
        "execution_mode": str(cfg_row.get("execution_mode", st.ai_execution_mode)),
        "active_ollama_model": str(cfg_row.get("active_ollama_model", st.ollama_default_model)),
        "gemini_primary_model": str(cfg_row.get("gemini_primary_model", st.gemini_primary_model)),
        "gemini_fallback_model": str(cfg_row.get("gemini_fallback_model", st.gemini_fallback_model)),
        "kill_switch_active": bool(cfg_row.get("kill_switch_active", False)),
        "kill_switch_reason": cfg_row.get("kill_switch_reason"),
        "degradation_override": str(cfg_row.get("degradation_override", "auto")),
        "monthly_budget_usd": float(cfg_row.get("monthly_budget_usd", st.monthly_ai_budget_usd)),
        "daily_budget_usd": float(cfg_row.get("daily_budget_usd", st.daily_ai_budget_usd)),
        "effective_level": effective_level,
        "gemini_api_key_configured": is_gemini_configured,
        "gemini_key_source": key_source,
        "gemini_key_hint": gemini_key_hint,
        "gemini_key_updated_at": gemini_key_updated_at,
        "ollama_reachable": bool(ollama_reachable),
        "active_fallback_chain": chain,
        "updated_at": updated_iso,
        "updated_by": str(cfg_row.get("updated_by", "system-init"))[:120],
    }
